"""A client's library at the video service: the requests, the ssh-worker's job against a fake HTTP connection, what is
kept, and where the account credential may be. Nothing here reaches the service."""

from __future__ import annotations

import http.client
import inspect
import json
import logging
import uuid
from datetime import timedelta

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from django.utils import timezone

from audit.models import AuditEvent
from config.celery import app
from notifications.models import Alert
from onboarding.models import BrandEdit, Onboarding
from remote import video_jobs, vstream
from tests.accounts.conftest import new_client
from tests.fleet.conftest import make_client
from tests.video.conftest import CLIENT, answer, link, path, sign_in, unlink
from video import library_jobs
from video.models import VideoLibrary, VideoLibraryJob

pytestmark = pytest.mark.django_db

CREDENTIAL = "made-up-account-credential"
LIST, NEXT = ("GET", "/api/v1/libraries?page=1"), ("GET", "/api/v1/libraries?page=2")
CREATE = ("POST", "/api/v1/libraries")
DOMAINS = ["school.example.test", "www.school.example.test", "dashboard.school.example.test"]
PROTECTED = {
    "require_signed_urls": True,
    "allowed_domains_enabled": True,
    "allowed_domains": DOMAINS,
    "drm_policy": "aes128_signed",
    "basic_drm_enabled": True,
}
PLAYER = library_jobs.player("#64748B")  # what a client without a finished brand gets
HOOK = {
    "webhook_url": "https://api.school.example.test/api/vstream/webhook/",
    "webhook_enabled": True,
    "webhook_events": ["video.uploaded", "video.ready", "video.failed", "video.deleted"],
}
GOOD = {**PROTECTED, **PLAYER}
SENT = {name: value for name, value in GOOD.items() if name not in library_jobs.DRM}


class Connection:
    """Answers in order: a (status, body) pair, or an exception raised once the request is out."""

    calls: list = []
    answers: list = []
    refuse = False

    def __init__(self, host, port, **kwargs):
        assert (host, port, kwargs["timeout"]) == ("api.v-stream.net", 443, 8) and kwargs["context"].check_hostname

    def connect(self):
        if self.refuse:
            raise ConnectionRefusedError(CREDENTIAL)

    def request(self, method, path, body=None, headers=None):
        assert headers["Authorization"] == f"Bearer {CREDENTIAL}"  # guard: not-a-secret: a made-up value
        self.calls.append((method, path, json.loads(body) if body else None))

    def getresponse(self):
        found = self.answers.pop(0)
        if isinstance(found, BaseException):
            raise found
        self.status, self.body = found
        return self

    def read(self, limit):
        return (self.body if isinstance(self.body, bytes) else json.dumps(self.body).encode())[:limit]

    def close(self):
        pass


@pytest.fixture(autouse=True)
def service(monkeypatch, settings):
    settings.VIDEO_LIBRARY_ENABLED = True
    monkeypatch.setenv("VSTREAM_ADMIN_KEY", CREDENTIAL)
    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    Connection.calls, Connection.answers, Connection.refuse = [], [], False
    return Connection


@pytest.fixture(autouse=True)
def queued(monkeypatch, django_capture_on_commit_callbacks):
    sent = []
    monkeypatch.setattr(app, "send_task", lambda name, args: sent.append((name, args)))
    return sent


@pytest.fixture
def school(db):
    return make_client(slug="school-one", domain=DOMAINS[0])


def ask(actor, clock, client, action, version=0, step_up=True):
    if step_up:
        actor.step_up(clock, CLIENT)
    return actor.send("post", path(client, f"library/{action}/"), {"version": version})


def row(library_id=None, name="school-one", **found):
    return {"uuid": str(library_id or uuid.uuid4()), "name": name, **found}


def job(client) -> VideoLibraryJob:
    return VideoLibraryJob.objects.filter(client=client).first()  # guard: unscoped-ok: test


def linked(client) -> VideoLibrary | None:
    return VideoLibrary.objects.filter(client=client, unlinked_at=None).first()  # guard: unscoped-ok: test


def events(action: str) -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action=action, outcome="success").order_by("seq"))  # guard: unscoped-ok: test


def alerts(kind="video.library_unsure"):
    # guard: unscoped-ok: test
    return Alert.objects.filter(kind=kind, resolved_at=None)


def unprotected():
    return alerts("video.settings_not_applied")


def work(client, *answers) -> VideoLibraryJob:
    """The ssh-worker runs the client's waiting job against these answers, then the default worker's tick."""
    Connection.calls, Connection.answers = [], list(answers)
    video_jobs.run(str(job(client).pk))
    library_jobs.tick()
    assert Connection.answers == []  # every answer was asked for
    return job(client)


def sent() -> list[tuple]:
    return [call[:2] for call in Connection.calls]


def ended(row) -> tuple[str, str]:
    return row.state, row.failure_code


def states(rows) -> dict:
    return {item["name"]: item["state"] for item in rows}


EMPTY = (200, {"data": [], "meta": {}})


# --- who may ask ----------------------------------------------------------------------------------------------------


def test_both_switches_are_needed_and_the_new_one_is_off_by_default(owner, school, settings):
    from config.settings import base

    assert base.VIDEO_LIBRARY_ENABLED is False
    routes = [("get", "job"), *(("post", name) for name in ("create", "check", "apply", "connect"))]
    for billing, library in ((True, False), (False, True)):
        settings.VIDEO_BILLING_ENABLED, settings.VIDEO_LIBRARY_ENABLED = billing, library
        for method, tail in routes:
            assert answer(owner.send(method, path(school, f"library/{tail}/"))) == (404, "not_found")
            assert new_client().get(path(school, f"library/{tail}/")).status_code == 401
    settings.VIDEO_BILLING_ENABLED, settings.VIDEO_LIBRARY_ENABLED = True, False
    assert owner.get(path(school)).status_code == 200  # the billing pages do not need it


def test_who_may_ask_and_who_may_read(viewer, manager, clock, school):
    nobody = sign_in(clock, "video.nobody@example.test", {"clients.view": "all"})
    for action in ("create", "check", "apply", "connect"):  # refused before the body is read, and audited
        assert answer(viewer.send("post", path(school, f"library/{action}/"), {"x": 1})) == (403, "permission_denied")
    refused = AuditEvent.objects.filter(action="video.library_job_requested")  # guard: unscoped-ok: test
    assert {event.outcome for event in refused} == {"refused"} and refused.count() == 4
    assert viewer.get(path(school, "library/job/")).json() == {
        "library_version": 0, "library_id": None, "connected_at": None, "server": None, "job": None, "connection": None,
        "old_key": None,
    }  # fmt: skip
    assert nobody.get(path(school, "library/job/")).status_code == 403

    response = ask(manager, clock, school, "create", step_up=False)
    assert (*answer(response), response.json()["purpose"]) == (403, "step_up_required", CLIENT)
    assert job(school) is None
    link(manager, clock, school)
    assert ask(manager, clock, make_client(domain="b.example.test"), "create").status_code == 202
    fresh = sign_in(clock, "video.second@example.test", {"video.view": "all", "video.manage": "all"})
    for action in ("apply", "connect"):
        assert answer(ask(fresh, clock, school, action, 1, step_up=False)) == (403, "step_up_required")
    assert ask(fresh, clock, school, "check", 1, step_up=False).status_code == 202  # changes nothing


def test_a_request_that_cannot_be_right_is_refused(manager, clock, school):
    assert answer(manager.send("post", path(school, "library/create/"), {})) == (428, "version_required")
    assert manager.send("post", path(school, "library/create/"), {"version": 0, "name": "x"}).status_code == 400
    assert answer(ask(manager, clock, school, "create", 3)) == (409, "stale_version")
    assert answer(ask(manager, clock, school, "apply")) == (404, "not_linked")
    assert answer(ask(manager, clock, school, "connect")) == (404, "not_linked")
    assert answer(ask(manager, clock, make_client(), "create")) == (400, "no_domain")
    assert answer(ask(manager, clock, make_client(domain="www.a.example.test"), "create")) == (400, "domain_not_apex")
    archived = make_client(domain="c.example.test", status="archived")
    assert answer(ask(manager, clock, archived, "create")) == (409, "client_archived")
    link(manager, clock, school)
    assert answer(ask(manager, clock, school, "create", 1)) == (409, "already_linked")
    assert VideoLibraryJob.objects.count() == 0  # guard: unscoped-ok: test


def test_one_active_job_and_no_link_by_hand_meanwhile(
    manager, clock, school, queued, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        response = ask(manager, clock, school, "create")
    assert response.status_code == 202 and response.json()["job"]["state"] == "queued"
    assert queued == [("remote.video_jobs.run", [str(job(school).pk)])]  # the id only
    assert app.amqp.router.route({}, queued[0][0])["queue"].name == "ssh"
    assert "remote.video_jobs" in app.conf.include
    assert Connection.calls == []  # web calls nobody
    assert answer(ask(manager, clock, school, "create")) == (409, "job_active")
    assert answer(link(manager, clock, school)) == (409, "job_active")

    other = make_client(domain="d.example.test")
    link(manager, clock, other)
    ask(manager, clock, other, "check", 1)
    assert answer(unlink(manager, clock, other, 1)) == (409, "job_active")


# --- create ---------------------------------------------------------------------------------------------------------


def test_a_library_is_created_protected_and_linked(manager, viewer, clock, school):
    ask(manager, clock, school, "create")
    made = uuid.uuid4()
    others = (200, {"data": [row(name="school-one-old"), row(name="School-One")]})
    changed = (200, {"data": row(made, require_signed_urls=True, watermark_enabled=True, drm_policy="aes128_signed")})
    done = work(school, others, EMPTY, (201, {"data": row(made)}), changed)
    assert ended(done) == ("done", "")
    where = f"/api/v1/libraries/{made}"
    assert sent() == [LIST, NEXT, CREATE, ("PUT", where)]
    assert Connection.calls[2][2] == {"name": "school-one", **PROTECTED}
    assert Connection.calls[3][2] == SENT  # a create has no field for the player; no webhook before a connect

    now = linked(school)
    assert (now.library_uuid, now.version, now.linked_by) == (made, 1, manager.user)
    (event,) = events("video.library_linked")
    assert event.actor_id == manager.user.pk and event.details == {"library_ref": str(made), "version": 1}
    (event,) = events("video.library_job_finished")
    assert event.actor_label == "system" and event.details["state"] == "done"

    body = viewer.get(path(school, "library/job/")).json()
    assert body["library_version"] == 1 and body["job"]["library_id"] == str(made)
    assert states(body["job"]["settings"]) == {
        "require_signed_urls": "same",
        "allowed_domains_enabled": "not_reported",  # not in the answer: never guessed
        "allowed_domains": "not_reported",
        "drm_policy": "same",
        "basic_drm_enabled": "not_reported",
        "player_settings_source": "not_reported",
        "player_settings": "not_reported",
        "watermark_enabled": "same",
        "watermark_settings": "not_reported",
    }
    assert body["connected_at"] is None
    assert body["server"]["command"] == (
        f"sudo bash /usr/local/lib/edtech/video-install.sh --library {made} "
        "--site school.example.test,www.school.example.test --staff dashboard.school.example.test"
    )
    library_jobs.tick()  # recorded once
    assert len(events("video.library_job_finished")) == 1 and not alerts().exists()


def test_a_library_of_that_name_stops_the_job_for_a_person(manager, clock, school):
    ask(manager, clock, school, "create")
    found = uuid.uuid4()
    done = work(school, (200, {"data": [row(name="another")]}), (200, {"data": [row(found)]}), EMPTY)
    assert (*ended(done), done.library_uuid) == ("failed", "library_exists", found)
    assert CREATE not in sent() and linked(school) is None
    ask(manager, clock, school, "create")
    done = work(school, (200, {"data": [row(), row()]}), EMPTY)
    assert (*ended(done), done.library_uuid) == ("failed", "library_exists", None)  # two: neither is suggested
    assert not alerts().exists()


def test_another_clients_library_number_is_not_given(manager, clock, school):
    taken = uuid.uuid4()
    link(manager, clock, make_client(), taken)
    ask(manager, clock, school, "create")
    done = work(school, (200, {"data": [row(taken)]}), EMPTY)
    assert (*ended(done), done.library_uuid) == ("failed", "library_of_another", None) and not alerts().exists()
    assert str(taken) not in manager.get(path(school, "library/job/")).content.decode()
    assert events("video.library_job_finished")[-1].details["library_ref"] == ""


@pytest.mark.parametrize(
    "answers",
    [
        [(200, b"<html>")],
        [(200, [])],
        [(200, {"data": {}})],
        [(200, {"data": [{"name": "another"}]})],
        [(200, {"data": [{"uuid": str(uuid.uuid4())}]})],
        [(200, {"data": [row(uuid.UUID(int=7), "a")]}), (200, {"data": [row(uuid.UUID(int=7), "a")]})],
        [(302, b"")],
        [(500, b"")],
    ],
    ids=["html", "no-object", "no-list", "no-id", "no-name", "same-page-again", "redirect", "server-error"],
)
def test_a_list_that_cannot_be_read_to_its_end_creates_nothing(manager, clock, school, answers):
    ask(manager, clock, school, "create")
    done = work(school, *answers)
    assert ended(done) == ("failed", "bad_response")
    assert CREATE not in sent()


@pytest.mark.parametrize(
    ("last", "reason"),
    [
        (TimeoutError(CREDENTIAL), "network"),
        (http.client.RemoteDisconnected(CREDENTIAL), "network"),
        ((500, CREDENTIAL.encode()), "bad_response"),
        ((302, b""), "bad_response"),
        ((201, b"x" * (vstream.MAX_BODY + 1)), "bad_response"),
        ((201, {"data": {"name": "school-one"}}), "bad_response"),
        ((201, {"data": row(name="another")}), "bad_response"),
        ((201, {"data": row(require_signed_urls="yes")}), "bad_response"),
        (SoftTimeLimitExceeded(), "worker_error"),
    ],
)
def test_a_lost_or_unreadable_answer_is_unknown_and_never_sent_again(manager, clock, school, caplog, last, reason):
    caplog.set_level(logging.DEBUG)
    ask(manager, clock, school, "create")
    done = work(school, EMPTY, last)
    assert (*ended(done), linked(school)) == ("unknown", reason, None)
    alert = alerts().get()
    assert alert.subject_id == school.pk and CREDENTIAL not in alert.text + caplog.text

    video_jobs.run(str(done.pk))  # the same message again
    assert sent() == [LIST, CREATE]

    # the next try looks first, finds it, and stops; the person links it by hand
    ask(manager, clock, school, "create")
    made = uuid.uuid4()
    again = work(school, (200, {"data": [row(made)]}), EMPTY)
    assert (*ended(again), sent()) == ("failed", "library_exists", [LIST, NEXT])
    assert alerts().exists()
    assert link(manager, clock, school, made).status_code == 201
    assert not alerts().exists()


@pytest.mark.parametrize(
    ("status", "reason"),
    [(401, "unauthorized"), (403, "unauthorized"), (402, "rejected"), (422, "rejected"), (429, "too_soon")],
)
def test_a_refused_create_is_a_plain_failure(manager, clock, school, status, reason):
    ask(manager, clock, school, "create")
    done = work(school, EMPTY, (status, {"message": CREDENTIAL}))
    assert ended(done) == ("failed", reason) and not alerts().exists()
    assert CREDENTIAL not in json.dumps(manager.get(path(school, "library/job/")).json())


def test_a_created_library_that_is_another_clients_is_not_linked(manager, clock, school):
    taken = uuid.uuid4()
    link(manager, clock, make_client(), taken)
    ask(manager, clock, school, "create")
    done = work(school, EMPTY, (201, {"data": row(taken)}), (200, {"data": row(taken)}))
    assert (*ended(done), linked(school)) == ("failed", "created_not_linked", None)
    assert done.library_uuid is None and events("video.library_job_finished")[-1].details["library_ref"] == ""
    assert alerts().count() == 1


@pytest.mark.parametrize("value", [None, "", "short", "made-up-credential\nInjected: 1"])
def test_without_a_usable_credential_nothing_is_sent(manager, clock, school, monkeypatch, value):
    monkeypatch.delenv("VSTREAM_ADMIN_KEY") if value is None else monkeypatch.setenv("VSTREAM_ADMIN_KEY", value)
    ask(manager, clock, school, "create")
    done = work(school)
    assert (*ended(done), sent()) == ("failed", "not_configured", [])


def test_a_service_that_cannot_be_reached_got_nothing(manager, clock, school, service):
    link(manager, clock, school)
    ask(manager, clock, school, "apply", 1)
    service.refuse = True
    assert ended(work(school)) == ("failed", "network")


def test_a_change_that_never_left_is_not_unsure(service):
    service.refuse = True
    with pytest.raises(vstream.ServiceError) as raised:
        vstream.create_library("school-one", GOOD)
    assert raised.value.unsure is False and str(raised.value) == "network"


# --- the claim, and a worker that is lost ---------------------------------------------------------------------------


@pytest.mark.parametrize("change", ["off", "permission", "archived", "domain", "slug"])
def test_everything_is_checked_again_before_the_service_is_called(manager, clock, school, settings, change):
    ask(manager, clock, school, "create")
    clients = type(school).objects.filter(pk=school.pk)  # guard: unscoped-ok: test
    if change == "off":
        settings.VIDEO_LIBRARY_ENABLED = False
    elif change == "permission":
        type(manager.user).objects.filter(pk=manager.user.pk).update(is_active=False)  # guard: unscoped-ok: test
    else:
        new = {"archived": {"status": "archived"}, "domain": {"domain": ""}, "slug": {"slug": "school-two"}}
        clients.update(**new[change])
    done = work(school)
    expected = {"off": "switched_off", "permission": "requester_not_allowed", "archived": "client_archived"}
    assert ended(done) == ("failed", expected.get(change, "client_changed"))
    assert sent() == []


def test_a_job_nobody_took_fails_and_a_lost_one_is_unknown(manager, clock, school):
    ask(manager, clock, school, "create")
    library_jobs.tick()
    assert job(school).state == "queued"
    library_jobs.tick(timezone.now() + timedelta(hours=2))
    assert ended(job(school)) == ("failed", "not_started")
    video_jobs.run(str(job(school).pk))  # the message comes late: the job is over
    assert sent() == [] and not alerts().exists()

    ask(manager, clock, school, "create")
    assert library_jobs.claim(job(school).pk) is not None
    assert library_jobs.claim(job(school).pk) is None  # once
    library_jobs.tick(timezone.now() + timedelta(hours=2))
    assert ended(job(school)) == ("unknown", "worker_lost")
    library_jobs.record(job(school).pk, library_jobs.Result(library_uuid=uuid.uuid4(), after={}))
    assert job(school).state == "unknown" and linked(school) is None and alerts().count() == 1

    link(manager, clock, school)
    ask(manager, clock, school, "check", 1)
    library_jobs.claim(job(school).pk)
    library_jobs.tick(timezone.now() + timedelta(hours=2))
    assert job(school).state == "failed" and not alerts().exists()  # a reading changes nothing


# --- check and apply ------------------------------------------------------------------------------------------------


@pytest.fixture
def library(manager, clock, school):
    library_id = uuid.uuid4()
    link(manager, clock, school, library_id)
    return library_id


def test_a_check_shows_what_differs_and_changes_nothing(manager, clock, school, library):
    ask(manager, clock, school, "check", 1)
    found = {"require_signed_urls": False, "allowed_domains": ["OTHER.example.test"], "drm_policy": "widevine_fairplay"}
    done = work(school, (200, {"data": row(library, **found, basic_drm_enabled=None)}))
    assert sent() == [("GET", f"/api/v1/libraries/{library}")]
    assert done.state == "done" and states(done.settings_found) == {
        "require_signed_urls": "differs",
        "allowed_domains_enabled": "not_reported",
        "allowed_domains": "differs",
        "drm_policy": "differs",
        "basic_drm_enabled": "not_reported",
        "player_settings_source": "not_reported",
        "player_settings": "not_reported",
        "watermark_enabled": "not_reported",
        "watermark_settings": "not_reported",
    }
    assert [item["name"] for item in done.settings_found if item["applied"]] == list(SENT)
    assert [item["group"] for item in done.settings_found] == ["protection"] * 3 + ["drm"] * 2 + ["player"] * 4
    (event,) = events("video.library_job_finished")
    assert event.details["differs"] == ["require_signed_urls", "allowed_domains", "drm_policy"]


def test_an_apply_sends_the_protection_and_domains_and_never_drm(manager, clock, school, library):
    ask(manager, clock, school, "apply", 1)
    drm = {"drm_policy": "widevine_fairplay", "basic_drm_enabled": False}
    before, after = (
        row(library, require_signed_urls=False, **drm),
        row(library, require_signed_urls=True, watermark_enabled=True, **drm),
    )
    done = work(school, (200, {"data": before}), (200, {"data": after}))
    assert ended(done) == ("done", "")
    where = f"/api/v1/libraries/{library}"
    assert not set(SENT) & {"drm_policy", "basic_drm_enabled"}
    assert Connection.calls == [("GET", where, None), ("PUT", where, SENT)]
    assert states(done.settings_before)["require_signed_urls"] == "differs"
    assert states(done.settings_found)["require_signed_urls"] == "same"
    assert states(done.settings_found)["drm_policy"] == "differs"  # shown, not fixed


def test_a_library_set_up_with_the_longer_bar_is_put_right_by_an_apply(manager, clock, school, library):
    features = PLAYER["player_settings"]["features"] | {"featuresModal": True}
    older = {**GOOD, "player_settings": PLAYER["player_settings"] | {"features": features}}
    ask(manager, clock, school, "check", 1)
    done = work(school, (200, {"data": row(library, **older)}))
    assert {name for name, state in states(done.settings_found).items() if state == "differs"} == {"player_settings"}
    ask(manager, clock, school, "apply", 1)
    done = work(school, (200, {"data": row(library, **older)}), (200, {"data": row(library, **GOOD)}))
    assert ended(done) == ("done", "") and set(states(done.settings_found).values()) == {"same"}
    changed = Connection.calls[-1][2]["player_settings"]["features"]
    assert (changed["featuresModal"], changed["shortcuts"]) == (False, True)


def test_an_apply_with_nothing_to_put_right_sends_no_change(manager, clock, school, library):
    ask(manager, clock, school, "apply", 1)
    found = {**GOOD, "allowed_domains": [name.upper() for name in reversed(DOMAINS)]}
    assert work(school, (200, {"data": row(library, **found)})).state == "done"
    assert [method for method, _ in sent()] == ["GET"]


@pytest.mark.parametrize(
    ("after", "reason"),
    [
        ({**GOOD, "drm_policy": "none"}, "drm_changed"),  # what a PUT does to a field it does not name: undocumented
        ({**GOOD, "require_signed_urls": False}, "not_applied"),
        ({**GOOD, "player_settings_source": "default"}, "not_applied"),
    ],
)
def test_an_apply_the_answer_does_not_confirm_fails(manager, clock, school, library, after, reason):
    ask(manager, clock, school, "apply", 1)
    before = {**GOOD, "allowed_domains": []}
    done = work(school, (200, {"data": row(library, **before)}), (200, {"data": row(library, **after)}))
    assert ended(done) == ("failed", reason)
    # guard: not-a-secret: one of the fixed failure codes
    drm = reason == "drm_changed"
    assert (alerts().count(), unprotected().count()) == ((1, 0) if drm else (0, 1))


@pytest.mark.parametrize("ending", ["apply", "check", "unlink"])
def test_settings_that_were_not_confirmed_stay_an_alert_until_they_are_right(manager, clock, school, library, ending):
    def do(action, answer):
        ask(manager, clock, school, action, 1)
        got = (200, {"data": row(library, **answer)})
        return work(school, *([got] if action == "check" else [(200, {"data": row(library, allowed_domains=[])}), got]))

    bad = {**GOOD, "require_signed_urls": False}
    do("apply", bad)
    alert = unprotected().get()
    assert (alert.subject_id, alert.severity, alert.link) == (school.pk, "warning", f"/clients/{school.pk}")
    do("check", bad)
    do("apply", bad)
    assert unprotected().get().pk == alert.pk  # still the one alert
    if ending == "unlink":
        assert unlink(manager, clock, school, 1).status_code == 200
    else:
        assert do(ending, GOOD).state == "done"
    assert not unprotected().exists()


def test_an_answer_that_leaves_the_settings_out_confirms_nothing_and_closes_nothing(manager, clock, school, library):
    told = {"require_signed_urls": True, "watermark_enabled": True}  # what the service is known to answer

    def apply(**after):
        ask(manager, clock, school, "apply", 1)
        return work(school, (200, {"data": row(library)}), (200, {"data": row(library, **after)}))

    assert ended(apply()) == ("failed", "not_applied")
    assert ended(apply(require_signed_urls=True)) == ("failed", "not_applied")  # nothing of the watermark
    alert = unprotected().get()
    # what the service's document promises, and nothing else was ever found wrong
    assert apply(**told).state == "done" and not unprotected().exists()

    assert ended(apply(**{**GOOD, "player_settings_source": "default"})) == ("failed", "not_applied")
    again = unprotected().get()
    assert again.pk != alert.pk
    assert apply(**told).state == "done"  # it says nothing of what was wrong
    assert unprotected().get().pk == again.pk
    assert apply(**told, player_settings_source="custom").state == "done"
    assert not unprotected().exists()


@pytest.mark.parametrize("last", [(429, b""), (401, b""), TimeoutError(), (200, b"")])
def test_a_connect_with_the_settings_right_closes_the_alert_whatever_became_of_its_test_message(
    manager, clock, school, library, last
):
    ask(manager, clock, school, "apply", 1)
    off = (200, {"data": row(library, **{**GOOD, "require_signed_urls": False})})
    assert ended(work(school, off, off)) == ("failed", "not_applied") and unprotected().exists()
    connect(manager, clock, school, library, off, (200, {"data": row(library, **GOOD, **HOOK)}), last)
    assert not unprotected().exists()


@pytest.mark.parametrize("linked_again", [False, True])
def test_a_library_unlinked_before_the_tick_opens_no_alert_and_closes_no_other(
    manager, clock, school, library, linked_again
):
    ask(manager, clock, school, "apply", 1)
    off = (200, {"data": row(library, **{**GOOD, "require_signed_urls": False})})
    Connection.calls, Connection.answers = [], [off, off]
    video_jobs.run(str(job(school).pk))
    assert unlink(manager, clock, school, 1).status_code == 200
    if linked_again:
        assert link(manager, clock, school, uuid.uuid4(), 1).status_code == 201
    library_jobs.tick()
    assert not unprotected().exists() and events("video.library_job_finished")


def test_a_lost_apply_is_unknown_and_the_next_good_one_closes_the_alert(manager, clock, school, library):
    ask(manager, clock, school, "apply", 1)
    done = work(school, (200, {"data": row(library)}), TimeoutError())
    assert ended(done) == ("unknown", "network") and alerts().count() == 1
    ask(manager, clock, school, "apply", 1)
    assert work(school, (200, {"data": row(library, **GOOD)})).state == "done"
    assert not alerts().exists()


@pytest.mark.parametrize("found", [{"name": "x", "uuid": str(uuid.uuid4())}, {"allowed_domains": "a.example.test"}])
def test_an_answer_about_another_library_or_of_another_shape_is_refused(manager, clock, school, library, found):
    ask(manager, clock, school, "check", 1)
    done = work(school, (200, {"data": {**row(library), **found}}))
    assert ended(done) == ("failed", "bad_response") and done.settings_found == []


# --- the player -----------------------------------------------------------------------------------------------------


def test_the_player_never_lets_a_lecture_out_and_shows_a_short_bar():
    options = PLAYER["player_settings"]["features"]
    off = {name for name, on in options.items() if not on}
    out = {"download", "screenshot", "screenshotEditor", "pip", "airplay", "fullscreen"}
    assert off == out | {"featuresModal", "watermark", "notes", "repeat"} and options["shortcuts"] is True
    assert len(options) == 27  # all of them are named
    assert not off & set(PLAYER["player_settings"]["controls"]) and PLAYER["player_settings"]["logo_enabled"] is False


def test_the_watermark_is_on_and_small_and_sent_whole(manager, clock, school, library):
    """The set the platform tested on a real library. A part of it is never sent: it could reset the rest."""
    whole = {
        "opacity": 0.38, "font_size": "sm", "color": "#FFFFFF", "move_interval_seconds": 5, "show_ip": False,
        "show_session_code": False,
    }  # fmt: skip
    assert (PLAYER["watermark_enabled"], PLAYER["watermark_settings"]) == (True, whole)
    cut = {**GOOD, "watermark_settings": {**whole, "font_size": "md", "color": "#ffffff", "of_theirs": "x"}}
    ask(manager, clock, school, "apply", 1)
    done = work(school, (200, {"data": row(library, **cut)}), (200, {"data": row(library, **GOOD)}))
    before = next(item for item in done.settings_before if item["name"] == "watermark_settings")
    assert before["state"] == "differs" and before["found"] == {**whole, "font_size": "md", "color": "#ffffff"}
    assert ended(done) == ("done", "") and Connection.calls[1][2]["watermark_settings"] == whole
    ask(manager, clock, school, "check", 1)
    off = work(school, (200, {"data": row(library, **{**GOOD, "watermark_enabled": False})}))
    assert states(off.settings_found)["watermark_enabled"] == "differs"


@pytest.mark.parametrize("last", [(422, b"{}"), (500, b""), TimeoutError(), (200, {"data": []}), "answer"])
def test_a_library_whose_player_was_not_set_is_linked_and_says_so(manager, clock, school, last):
    ask(manager, clock, school, "create")
    made = uuid.uuid4()
    if last == "answer":  # the service says that it did something else
        last = (200, {"data": row(made, player_settings={"features": {"download": True}})})
    done = work(school, EMPTY, (201, {"data": row(made)}), last)
    assert ended(done) == ("failed", "created_not_set_up")
    assert linked(school).library_uuid == made and len(events("video.library_linked")) == 1
    assert not alerts().exists() and unprotected().count() == 1  # an apply repairs it
    ask(manager, clock, school, "apply", 1)
    assert ended(work(school, (200, {"data": row(made)}), (200, {"data": row(made, **GOOD)}))) == ("done", "")


def brand(client, colour, **fields):
    return Onboarding.objects.create(client=client, brand={"color_primary": colour}, **fields)


def colour_sent(call) -> str:
    return call[2]["player_settings"]["primary_color"]


def test_a_new_library_has_the_clients_own_colour(manager, clock, school):
    brand(school, "#194e6b", brand_done_at=timezone.now())
    ask(manager, clock, school, "create")
    made = uuid.uuid4()
    good = {**GOOD, **library_jobs.player("#30607a")}
    done = work(school, EMPTY, (201, {"data": row(made)}), (200, {"data": row(made, **good)}))
    assert ended(done) == ("done", "") and colour_sent(Connection.calls[-1]) == "#30607a"


def test_the_last_merged_brand_edit_wins_and_an_unfinished_brand_does_not_count(school):
    assert library_jobs.colour_of(school) == library_jobs.PLAYER_COLOUR
    wizard = brand(school, "#aa0000")
    assert library_jobs.colour_of(school) == library_jobs.PLAYER_COLOUR
    wizard.brand_done_at = timezone.now()
    wizard.save()
    assert library_jobs.colour_of(school) == "#b31a1a"  # lighter: seen on the dark bar
    for days, state, colour in ((2, "merged", "#0a7d32"), (1, "merged", "#7a3db8"), (0, "refused", "#ff0000")):
        at = timezone.now() - timedelta(days=days)
        BrandEdit.objects.create(client=school, state=state, brand={"color_primary": colour}, finished_at=at)
    assert library_jobs.colour_of(school) == "#7a3db8"


def test_after_a_new_brand_a_check_shows_the_old_colour_and_an_apply_changes_it(manager, clock, school, library):
    wizard = brand(school, "#aa0000", brand_done_at=timezone.now())
    old = {**GOOD, **library_jobs.player("#b31a1a")}
    ask(manager, clock, school, "check", 1)
    wizard.brand = {"color_primary": "#0a7d32"}  # meanwhile: the job keeps the colour it was asked with
    wizard.save()
    assert states(work(school, (200, {"data": row(library, **old)})).settings_found)["player_settings"] == "same"
    ask(manager, clock, school, "check", 1)
    done = work(school, (200, {"data": row(library, **old)}))
    assert states(done.settings_found)["player_settings"] == "differs"
    ask(manager, clock, school, "apply", 1)
    new = {**GOOD, **library_jobs.player("#0a7d32")}
    done = work(school, (200, {"data": row(library, **old)}), (200, {"data": row(library, **new)}))
    assert done.state == "done" and colour_sent(Connection.calls[-1]) == "#0a7d32"


def test_a_player_is_compared_by_the_options_the_panel_sets(manager, clock, school, library):
    ask(manager, clock, school, "check", 1)
    more = {**PLAYER["player_settings"], "primary_color": "#64748b", "logo_url": "https://x.example.test/a.png"}
    done = work(school, (200, {"data": row(library, player_settings=more)}))
    assert states(done.settings_found)["player_settings"] == "same"
    assert "logo_url" not in str(done.settings_found)

    ask(manager, clock, school, "check", 1)
    less = {**PLAYER["player_settings"], "features": {"download": False}}
    assert states(work(school, (200, {"data": row(library, player_settings=less)})).settings_found)[
        "player_settings"
    ] == "differs"  # fmt: skip


@pytest.mark.parametrize(
    "found",
    [
        {"player_settings": "x"},
        {"player_settings": {"features": []}},
        {"player_settings": {"features": {"download": 0}}},
        {"player_settings": {"controls": [1]}},
        {"player_settings": {"primary_color": "x" * 65}},
        {"watermark_enabled": "yes"},
        {"watermark_settings": []},
        {"watermark_settings": {"opacity": True}},
        {"watermark_settings": {"opacity": "0.38"}},
        {"watermark_settings": {"move_interval_seconds": -1}},
        {"watermark_settings": {"move_interval_seconds": 1e9}},
        {"watermark_settings": {"font_size": 5}},
        {"webhook_events": "video.ready"},
        {"webhook_events": ["<b>"]},
        {"webhook_url": 5},
    ],
)
def test_a_player_or_a_webhook_that_cannot_be_read_is_not_reported(manager, clock, school, library, found):
    ask(manager, clock, school, "check", 1)
    done = work(school, (200, {"data": row(library, **found)}))
    assert done.state == "done" and set(states(done.settings_found).values()) == {"not_reported"}


# --- connect --------------------------------------------------------------------------------------------------------


def connect(manager, clock, school, library, *answers):
    ask(manager, clock, school, "connect", 1)
    return work(school, *answers)


def test_a_connect_sets_the_webhook_and_asks_for_a_test_message(manager, viewer, clock, school, library):
    good = (200, {"data": row(library, **GOOD, **HOOK)})
    done = connect(manager, clock, school, library, (200, {"data": row(library, **GOOD)}), good, (200, b"any body"))
    assert ended(done) == ("done", "")
    where = f"/api/v1/libraries/{library}"
    assert Connection.calls == [
        ("GET", where, None),
        ("PUT", where, {**SENT, **HOOK}),
        ("POST", f"{where}/webhooks/test", {}),
    ]
    assert states(done.settings_found)["webhook_url"] == "same"
    body = viewer.get(path(school, "library/job/")).json()
    assert body["connected_at"] == body["job"]["finished_at"] is not None

    # from now on a change sends the webhook too, and a check shows it
    ask(manager, clock, school, "apply", 1)
    work(school, (200, {"data": row(library, **GOOD)}), good)
    assert Connection.calls[1][2] == {**SENT, **HOOK}
    ask(manager, clock, school, "check", 1)
    off = work(school, (200, {"data": row(library, **{**HOOK, "webhook_enabled": False})}))
    assert states(off.settings_found)["webhook_enabled"] == "differs"


def test_connecting_again_sends_only_the_test_message(manager, clock, school, library):
    good = (200, {"data": row(library, **GOOD, **HOOK)})
    assert connect(manager, clock, school, library, good, (200, b"")).state == "done"
    assert [method for method, _ in sent()] == ["GET", "POST"]


@pytest.mark.parametrize(
    ("last", "reason", "was_sent"),
    [
        ((404, b""), "test_not_sent", False),
        ((429, b""), "test_not_sent", False),
        ((401, b""), "test_refused", False),  # asking again cannot help
        ((500, b""), "test_unsure", None),  # it may have been sent
        (TimeoutError(), "test_unsure", None),
    ],
)
def test_a_test_message_that_was_not_sent_leaves_it_not_connected(
    manager, clock, school, library, last, reason, was_sent
):
    done = connect(manager, clock, school, library, (200, {"data": row(library, **GOOD, **HOOK)}), last)
    assert ended(done) == ("failed", reason) and states(done.settings_found)["webhook_url"] == "same"
    assert done.test_sent is was_sent and reason in library_jobs.TEST_FAILURES
    body = manager.get(path(school, "library/job/")).json()
    assert body["connected_at"] is None and not alerts().exists()


@pytest.mark.parametrize(
    ("after", "reason"),
    [({"drm_policy": "none"}, "drm_changed"), ({"require_signed_urls": False}, "not_applied")],
)
def test_a_test_message_that_was_not_sent_never_hides_what_the_change_did(
    manager, clock, school, library, after, reason
):
    before = (200, {"data": row(library, **PROTECTED)})
    changed = (200, {"data": row(library, **{**GOOD, **HOOK, **after})})
    done = connect(manager, clock, school, library, before, changed, (429, b""))
    assert ended(done) == ("failed", reason) and done.test_sent is False  # both are kept
    # guard: not-a-secret: one of the fixed failure codes
    drm = reason == "drm_changed"
    assert (alerts().count(), unprotected().count()) == ((1, 0) if drm else (0, 1))
    assert manager.get(path(school, "library/job/")).json()["job"]["test_sent"] is False


def test_a_webhook_the_answer_does_not_confirm_is_not_connected(manager, clock, school, library):
    wrong = row(library, **GOOD, **{**HOOK, "webhook_url": "https://other.example.test/"})
    done = connect(manager, clock, school, library, (200, {"data": row(library)}), (200, {"data": wrong}), (200, b""))
    assert ended(done) == ("failed", "not_applied")


def test_after_a_connect_that_was_not_kept_nothing_says_that_all_is_right(manager, clock, school, library):
    off = (200, {"data": row(library, **GOOD, **{**HOOK, "webhook_enabled": False})})
    assert ended(connect(manager, clock, school, library, off, off, (200, b""))) == ("failed", "not_applied")
    ask(manager, clock, school, "check", 1)
    assert states(work(school, off).settings_found)["webhook_enabled"] == "differs"
    ask(manager, clock, school, "apply", 1)
    assert ended(work(school, off, off)) == ("failed", "not_applied")
    ask(manager, clock, school, "apply", 1)
    done = work(school, off, (200, {"data": row(library, **GOOD, **HOOK)}))
    assert done.state == "done" and Connection.calls[1][2] == {**SENT, **HOOK}
    assert manager.get(path(school, "library/job/")).json()["connected_at"] is None  # no test was asked for


@pytest.mark.parametrize("last", [(400, b""), (401, b""), (404, b""), (429, b""), (500, b""), TimeoutError()])
def test_after_a_connect_whose_change_was_refused_the_webhook_is_still_due(manager, clock, school, library, last):
    before = (200, {"data": row(library, **GOOD)})
    assert connect(manager, clock, school, library, before, last).state in ("failed", "unknown")
    ask(manager, clock, school, "check", 1)
    assert states(work(school, before).settings_found)["webhook_url"] == "not_reported"
    ask(manager, clock, school, "apply", 1)
    done = work(school, before, (200, {"data": row(library, **GOOD, **HOOK)}))
    assert done.state == "done" and Connection.calls[1][2] == {**SENT, **HOOK}


def test_a_worker_stopped_at_the_test_message_leaves_the_webhook_due(manager, clock, school, library, monkeypatch):
    def stopped(library_id):
        raise RuntimeError

    monkeypatch.setattr(video_jobs.vstream, "send_test_webhook", stopped)
    right = (200, {"data": row(library, **GOOD, **HOOK)})
    assert ended(connect(manager, clock, school, library, right)) == ("failed", "worker_error")
    ask(manager, clock, school, "check", 1)
    assert states(work(school, right).settings_found)["webhook_url"] == "same"


def test_a_connect_that_never_reached_the_settings_makes_no_webhook_due(manager, clock, school, library):
    assert ended(connect(manager, clock, school, library, (401, b""))) == ("failed", "unauthorized")
    ask(manager, clock, school, "check", 1)
    assert "webhook_url" not in states(work(school, (200, {"data": row(library, **GOOD)})).settings_found)


def test_a_lost_connect_is_unknown(manager, clock, school, library):
    done = connect(manager, clock, school, library, (200, {"data": row(library)}), TimeoutError())
    assert ended(done) == ("unknown", "network") and alerts().count() == 1
    assert sent()[-1][0] == "PUT"  # no test message after it


def test_another_library_is_not_connected_by_the_first_ones_connect(manager, clock, school, library):
    connect(manager, clock, school, library, (200, {"data": row(library, **GOOD, **HOOK)}), (200, b""))
    type(school).objects.filter(pk=school.pk).update(domain="")  # guard: unscoped-ok: test
    body = manager.get(path(school, "library/job/")).json()
    assert (body["library_id"], body["server"]) == (str(library), None)  # linked, and no line without a domain
    type(school).objects.filter(pk=school.pk).update(domain=DOMAINS[0])  # guard: unscoped-ok: test
    unlink(manager, clock, school, 1)
    body = manager.get(path(school, "library/job/")).json()
    assert (body["library_id"], body["server"]) == (None, None)
    link(manager, clock, school)
    assert manager.get(path(school, "library/job/")).json()["connected_at"] is None


# --- the credential -------------------------------------------------------------------------------------------------


def test_the_client_cannot_delete_and_follows_nothing():
    source = inspect.getsource(vstream)
    methods = {call.split('"')[0] for call in source.split('_request("')[1:]}
    assert methods == {"GET", "POST", "PUT"} and "DELETE" not in source and "PATCH" not in source
    assert "urlopen" not in source and "logg" not in source.split('"""', 2)[2]


def test_the_credential_is_kept_nowhere(manager, clock, school, caplog):
    caplog.set_level(logging.DEBUG)
    ask(manager, clock, school, "create")
    work(school, EMPTY, (500, CREDENTIAL.encode()))
    kept = [
        *VideoLibraryJob.objects.values(),  # guard: unscoped-ok: test
        *AuditEvent.objects.values(),  # guard: unscoped-ok: test
        *Alert.objects.values(),  # guard: unscoped-ok: test
    ]
    assert CREDENTIAL not in str(kept) + caplog.text


def test_the_job_ends_once_and_says_why(manager, clock, school):
    from django.db import IntegrityError, transaction

    ask(manager, clock, school, "create")
    rows = VideoLibraryJob.objects.filter(client=school)  # guard: unscoped-ok: test
    for change in ({"state": "done"}, {"state": "failed", "finished_at": timezone.now()}, {"failure_code": "network"}):
        with pytest.raises(IntegrityError), transaction.atomic():
            rows.update(**change)
