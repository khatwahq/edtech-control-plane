"""A client's video library set up by one job (video.library_setup, remote.video_setup_jobs): against a made-up video
service behind the real HTTP client, and made-up servers behind the real SSH surface. Every secret is invented."""

from __future__ import annotations

import http.client
import json
import logging
import uuid
from datetime import timedelta
from urllib.parse import urlsplit

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from django.db import connection
from django.utils import timezone

from audit.models import AuditEvent
from config.celery import app
from fleet import services as fleet
from fleet.models import SshEvent
from notifications.models import Alert
from remote import actions, transport, video_setup_jobs, vstream
from remote.services import TIMEOUTS, RemoteRefused, video_install_change, video_install_show
from tests.fleet.conftest import make_client, make_release, make_server
from tests.rbac.conftest import sign_in
from tests.remote.conftest import ADDRESS, PIN, add_key, fake, ssh_kek  # noqa: F401
from tests.video.conftest import CLIENT, answer, link, path, unlink
from vault import services as vault
from video import library_jobs, library_requests, library_setup, tasks
from video.models import VideoLibrary, VideoLibraryJob, VideoLibraryKey, VideoServerKey

pytestmark = pytest.mark.django_db

DOMAIN = "school.example.test"
ACCOUNT = "account-" + "x" * 24  # made up, as every value here
KEY, NEW_KEY = "vsk_" + "live_" + "Q7" * 14 + "aaaa", "vsk_" + "live_" + "W3" * 14 + "bbbb"
WIDE = "vsk_" + "wide_" + "E5" * 14
HOOK, SIGN_ID, SIGN = "whsec_" + "T5" * 16, "kid_" + "K1" * 8, "S9" * 24
SECRETS = (ACCOUNT, KEY, NEW_KEY, WIDE, HOOK, SIGN_ID, SIGN)
SITE, STAFF = f"{DOMAIN},www.{DOMAIN}", f"dashboard.{DOMAIN}"


class Service:
    """The video service: one account, libraries, and which key reaches which."""

    def __init__(self):
        self.libraries: dict[str, dict] = {}
        self.keys = {}  # key -> the libraries it reaches; None: all
        self.calls, self.fail = [], {}  # (method, the end of the path) -> a status or an exception, once
        self.credentials = {"signing_key_id": SIGN_ID, "signing_secret": SIGN, "webhook_secret": HOOK}

    def add(self, name, **settings) -> uuid.UUID:
        library_id = uuid.uuid4()
        self.libraries[str(library_id)] = {"uuid": str(library_id), "name": name, **settings}
        return library_id

    def handle(self, method, path, body, key):
        self.calls.append((method, path))
        for (verb, end), what in list(self.fail.items()):
            if verb == method and path.endswith(end):
                del self.fail[verb, end]
                if isinstance(what, BaseException):
                    raise what
                return what, {}
        parts = urlsplit(path).path.removeprefix("/api/v1/libraries").strip("/").split("/")
        if key != ACCOUNT:  # guard: not-a-secret: made-up values
            if parts[0] not in self.libraries:
                return 404, {}
            reached = self.keys.get(key, ())
            return (200, {}) if reached is None or parts[0] in reached else (403, {})
        if parts == [""]:
            if method == "POST":
                library_id = self.add(body["name"], **{k: v for k, v in body.items() if k != "name"})
                return 201, {"data": self.libraries[str(library_id)]}
            return 200, {"data": list(self.libraries.values()) if path.endswith("page=1") else []}
        row = self.libraries[parts[0]]
        if parts[1:] == ["signing-credentials"]:
            return 200, {"data": self.credentials}
        if parts[1:] == ["webhooks", "test"]:
            return 200, {}
        if method == "PUT":
            row.update(body)
        return 200, {"data": row}


class Box:
    """A client's server as the platform's video-install.sh answers: it keeps values and tells fingerprints."""

    def __init__(self, slug="school-one"):
        self.slug, self.values = slug, {}
        self.says = {}  # action -> (status, reason, exit code), "lost", an exit code, or an exception; once
        self.calls = []

    def line(self, action, request, status="ok", reason=None, code=0) -> transport.Outcome:
        library = self.values.get("library")
        names = ("api_key", "webhook_secret", "signing_key_id", "signing_secret")
        prints = {
            name: library_setup.fingerprint(library, name, self.values[name]) if self.values.get(name) else None
            for name in names
        }
        data = {
            "step": "video-install", "action": action, "request_id": request, "status": status, "set": {},
            "fingerprints": prints, "library": library, "site": self.values.get("site"),
            "staff": self.values.get("staff"), "ready": bool(self.values), "warning": None, "restarted": False,
            "webhook_check": "not_run", "reason": reason, "exit_code": code,
        }  # fmt: skip
        return transport.Outcome(code, [json.dumps(data)], False, 5)

    def run(self, command, stdin) -> transport.Outcome:
        action, sent = command.split()[1], json.loads(stdin)
        self.calls.append((action, sent))
        assert sent["client"] == self.slug and sent["schema"] == "edtech-video-install/1"
        says = self.says.pop(action, None)
        if isinstance(says, BaseException):
            raise says
        if says == "lost":
            return transport.Outcome(None, [], True, 5)
        if isinstance(says, int):
            return transport.Outcome(says, [], False, 5)
        if says is not None:
            return self.line(action, sent["request_id"], *says)
        if action == "show":
            return self.line(action, sent["request_id"])
        if self.values.get("library") not in (None, sent["library"]):
            return self.line(action, sent["request_id"], "refused", "library_differs", 6)
        new = {k: v for k, v in sent.items() if k not in ("schema", "request_id", "client", "replace_library")}
        status = "unchanged" if new == self.values else "updated"
        self.values = new
        return self.line(action, sent["request_id"], status)


@pytest.fixture(autouse=True)
def service(monkeypatch, settings):
    settings.VIDEO_LIBRARY_ENABLED = True
    monkeypatch.setenv("VSTREAM_ADMIN_KEY", ACCOUNT)
    made = Service()

    class Connection:
        def __init__(self, host, port, **kwargs):
            assert (host, port) == (vstream.HOST, 443)

        def connect(self):
            pass

        def close(self):
            pass

        def request(self, method, path, body=None, headers=None):
            key = headers.get("Authorization", "").removeprefix("Bearer ")
            self.status, self.body = made.handle(method, path, json.loads(body) if body else None, key)

        def getresponse(self):
            return self

        def read(self, limit):
            return json.dumps(self.body).encode()[:limit]

    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    return made


@pytest.fixture(autouse=True)
def queued(monkeypatch):
    sent = []
    monkeypatch.setattr(app, "send_task", lambda name, args, **options: sent.append((name, args)))
    return sent


@pytest.fixture
def boxes(monkeypatch, fake):  # noqa: F811
    """address -> its server."""
    found = {}
    monkeypatch.setattr(transport, "run", lambda *, address, command, stdin, **_: found[address].run(command, stdin))
    return found


@pytest.fixture
def school(db, ssh_kek):  # noqa: F811
    return make_client(slug="school-one", domain=DOMAIN)


def add_server(school, boxes, label="web-1", address=ADDRESS, deployed=True, **fields) -> Box:
    tag = f"v1.5.{address.rsplit('.', 1)[1]}"
    installed = {"installed_release": make_release(tag), "installed_recorded_at": timezone.now()}
    server = make_server(
        client=school, label=label, address=address, status="ready", ssh_host_key_fingerprint=PIN,
        **(installed if deployed else {}), **fields,
    )  # fmt: skip
    add_key(server)
    boxes[address] = Box(school.slug)
    boxes[address].server = server
    return boxes[address]


@pytest.fixture
def box(school, boxes):
    return add_server(school, boxes)


@pytest.fixture
def boss(db, clock):
    library_setup.write_lock()
    return sign_in(clock, "video.owner@example.test", owner=True)


@pytest.fixture(autouse=True)
def _kek_first(ssh_kek):  # noqa: F811
    """The lock can only be written where SSH_KEK is."""


def newest(client) -> VideoLibraryJob:
    return VideoLibraryJob.objects.filter(client=client).first()  # guard: unscoped-ok: test


def version(client) -> int:
    return VideoLibrary.objects.filter(client=client).count()  # guard: unscoped-ok: test


def ask(actor, clock, client, action="setup", **body):
    actor.step_up(clock, CLIENT)
    return actor.send("post", path(client, f"library/{action}/"), {"version": version(client), **body})


def work(client) -> dict:
    """The ssh-worker, then the default worker's tick."""
    video_setup_jobs.run(str(newest(client).pk))
    tasks.library_tick()
    fleet.chain_ssh_events()


def read(actor, client) -> dict:
    response = actor.send("get", path(client, "library/job/"))
    assert response.status_code == 200
    return response.json()


def setup(actor, clock, client, action="setup", **body) -> dict:
    response = ask(actor, clock, client, action, **body)
    assert response.status_code == 202, response.content
    work(client)
    return read(actor, client)


def steps(found) -> list[str]:
    return [row["state"] + (f":{row['failure_code']}" if row["failure_code"] else "") for row in found["job"]["steps"]]


def ending(found) -> tuple:
    return found["job"]["state"], found["job"]["failure_code"], found["job"]["needs"]


def give(service, client, *keys) -> None:
    """The Owner makes these keys at the service, for the client's library alone."""
    library = str(VideoLibrary.objects.get(client=client, unlinked_at=None).library_uuid)  # guard: unscoped-ok: test
    for key in keys:
        service.keys[key] = [library]
    if len(service.libraries) == 1:
        service.add("another of the account")  # linked to nobody here: a key is tried on it


@pytest.fixture
def connected(boss, clock, school, box, service):
    setup(boss, clock, school)
    give(service, school, KEY, NEW_KEY)
    return setup(boss, clock, school, library_key=KEY)


# --- the way through -------------------------------------------------------------------------------------------------


def test_one_press_then_the_key_once_and_everything_is_connected(boss, clock, school, box, service, queued):
    found = ask(boss, clock, school).json()
    assert steps(found) == ["queued", "waiting", "waiting", "waiting"] and found["connection"] is None
    library_requests._send(newest(school))
    assert queued[-1] == ("remote.video_setup_jobs.run", [found["job"]["id"]])
    work(school)
    found = read(boss, school)
    assert steps(found) == ["done", "done", "waiting", "waiting"] and ending(found) == ("done", "", "library_key")
    assert found["library_id"] in service.libraries and found["connection"] is None
    assert [action for action, _ in box.calls] == ["show"]  # nothing was changed on the server

    give(service, school, KEY)
    found = setup(boss, clock, school, library_key=KEY)
    assert steps(found) == ["done"] * 4 and ending(found) == ("done", "", None) and found["job"]["test_sent"] is True
    assert [(row["label"], row["state"]) for row in found["job"]["steps"][2]["servers"]] == [("web-1", "done")]
    assert found["connection"]["key_last4"] == "aaaa" and found["connection"]["connected_at"]
    assert [row["label"] for row in found["connection"]["servers"]] == ["web-1"] and found["old_key"] is None
    _, sent = box.calls[-1]
    assert list(sent) == [
        "schema", "request_id", "client", "library", "replace_library", "site", "staff", "api_key", "webhook_secret",
        "signing_key_id", "signing_secret",
    ]  # fmt: skip
    assert (sent["library"], sent["replace_library"], sent["site"], sent["staff"]) == (
        found["library_id"], False, SITE, STAFF,
    )  # fmt: skip
    assert (sent["api_key"], sent["webhook_secret"]) == (KEY, HOOK)  # guard: not-a-secret: made-up values
    library = service.libraries[found["library_id"]]
    assert library["webhook_url"] == f"https://api.{DOMAIN}/api/vstream/webhook/" and library["require_signed_urls"]
    # the webhook moved only after the server had its secret
    assert service.calls.index(("POST", f"/api/v1/libraries/{found['library_id']}/webhooks/test")) > 0


def test_a_second_setup_looks_and_changes_nothing(boss, clock, school, box, service, connected):
    box.calls, service.calls = [], []
    found = setup(boss, clock, school)
    assert steps(found) == ["done"] * 4 and [action for action, _ in box.calls] == ["show"]
    assert "PUT" not in {method for method, _ in service.calls}
    assert found["connection"]["key_set_at"] == connected["connection"]["key_set_at"]


def test_the_job_shows_its_steps_while_it_runs(boss, clock, school, box, service, connected, monkeypatch):
    seen = []
    original = video_setup_jobs.services.video_install_show

    def look(server_id, job_id):
        seen.append(read(boss, school)["job"])
        return original(server_id, job_id)

    monkeypatch.setattr(video_setup_jobs.services, "video_install_show", look)
    setup(boss, clock, school)
    assert seen[0]["state"] == "running" and [row["state"] for row in seen[0]["steps"]] == [
        "done", "done", "running", "waiting",
    ]  # fmt: skip
    assert seen[0]["steps"][2]["servers"][0]["state"] == "running"


# --- the key ---------------------------------------------------------------------------------------------------------


def test_only_an_owner_gives_the_key_and_a_refusal_never_repeats_it(boss, manager, clock, school, box, connected):
    assert answer(ask(manager, clock, school, library_key=KEY)) == (403, "owner_required")
    for bad in ("short", "with space " + "x" * 20, "q" * 600):
        response = ask(boss, clock, school, library_key=bad)
        assert response.status_code == 400 and bad not in response.content.decode()
    assert ask(manager, clock, school).status_code == 202  # without a key: whoever manages the library


def test_without_the_workers_lock_no_key_is_taken(boss, clock, school, box):
    connection.cursor().execute("DELETE FROM video_videosealinglock")
    assert answer(ask(boss, clock, school, library_key=KEY)) == (409, "worker_not_ready")
    assert newest(school) is None


def test_the_tick_asks_for_the_lock_when_there_is_none_or_it_is_old(boss, queued, settings):
    asked = ("remote.video_setup_jobs.write_lock", [])
    tasks.library_tick()
    assert asked not in queued
    library_setup.tick(timezone.now() + timedelta(days=1, minutes=1))
    assert queued.pop() == asked
    settings.VIDEO_LIBRARY_ENABLED = False
    library_setup.tick(timezone.now() + timedelta(days=2))
    assert asked not in queued


def test_the_key_waits_sealed_and_is_erased_when_it_is_taken(boss, clock, school, box, service, connected):
    ask(boss, clock, school, library_key=NEW_KEY)
    row = newest(school)
    assert row.sealed_key and NEW_KEY not in row.sealed_key
    assert library_setup.open_key(row.pk, school.pk, row.sealed_key) == NEW_KEY
    with pytest.raises(vault.DecryptionError):  # it belongs to this job alone
        library_setup.open_key(uuid.uuid4(), school.pk, row.sealed_key)
    work(school)
    row.refresh_from_db()
    assert (row.sealed_key, row.sealed_until) == ("", None)


def test_web_cannot_open_what_it_sealed(boss, clock, school, box, connected, settings):
    ask(boss, clock, school, library_key=NEW_KEY)
    row = newest(school)
    settings.SSH_KEK = ""
    with pytest.raises(vault.SshKekMissing):
        library_setup.open_key(row.pk, school.pk, row.sealed_key)


def test_a_key_that_waited_ten_minutes_is_erased_and_asked_for_again(boss, clock, school, box, service):
    setup(boss, clock, school)
    give(service, school, KEY)
    ask(boss, clock, school, library_key=KEY)
    library_setup.tick(timezone.now() + timedelta(minutes=9))
    assert newest(school).sealed_key
    library_setup.tick(timezone.now() + timedelta(minutes=10, seconds=1))
    assert newest(school).sealed_key == ""  # guard: not-a-secret: erased
    work(school)
    found = read(boss, school)
    assert ending(found) == ("done", "", "library_key") and found["job"]["key_expired"] and not box.values
    assert setup(boss, clock, school)["job"]["key_expired"] is False  # no key was given


def test_a_late_key_is_not_used_even_before_the_tick_erased_it(boss, clock, school, box, service):
    setup(boss, clock, school)
    give(service, school, KEY)
    ask(boss, clock, school, library_key=KEY)
    past = timezone.now() - timedelta(seconds=1)
    VideoLibraryJob.objects.filter(pk=newest(school).pk).update(sealed_until=past)  # guard: unscoped-ok: test
    work(school)
    found = read(boss, school)
    assert ending(found) == ("done", "", "library_key") and found["job"]["key_expired"] and not box.values


def test_a_job_nobody_took_loses_its_key(boss, clock, school, box, connected):
    ask(boss, clock, school, library_key=NEW_KEY)
    library_jobs.tick(timezone.now() + timedelta(hours=2))
    row = newest(school)
    # guard: not-a-secret: a failure code
    assert (row.state, row.failure_code, row.sealed_key) == ("failed", "not_started", "")


def test_a_library_deleted_while_the_key_is_tried_proves_nothing(service, monkeypatch):
    mine, other = service.add("mine"), service.add("other")
    real = vstream.reaches

    def reaches(library, key):
        service.libraries.pop(str(other), None)
        return real(library, key)

    monkeypatch.setattr(vstream, "reaches", reaches)
    service.keys[WIDE] = None
    assert vstream.narrow(uuid.UUID(str(mine)), WIDE) is None


def test_a_key_sealed_to_an_older_lock_is_asked_for_again(boss, clock, school, box, service, settings):
    import base64
    import secrets

    setup(boss, clock, school)
    give(service, school, KEY)
    ask(boss, clock, school, library_key=KEY)
    row = newest(school)
    first = library_setup.VideoSealingLock.objects.get().public
    library_setup.VideoSealingLock.objects.update(public=vault.sealing_public())
    other = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    settings.SSH_KEK, kept = other, settings.SSH_KEK
    video_setup_jobs.run(str(row.pk))
    settings.SSH_KEK = kept
    found = read(boss, school)
    assert ending(found) == ("failed", "key_unreadable", "library_key")
    assert library_setup.VideoSealingLock.objects.get().public != first  # the next one is sealed to the new lock


@pytest.mark.parametrize(
    ("key", "code", "wide"),
    [
        (NEW_KEY, "key_refused", True), (WIDE, "key_of_account", True), (WIDE, "key_of_account", False),
        (ACCOUNT, "key_of_account", True),
    ],
)  # fmt: skip
def test_a_key_of_another_or_of_more_libraries_never_reaches_a_server(
    boss, clock, school, box, service, key, code, wide
):
    setup(boss, clock, school)
    service.add("one")
    last = service.add("made by hand")  # no client here has it: what the account holds counts, not what the panel links
    service.keys[WIDE] = None if wide else [read(boss, school)["library_id"], str(last)]
    found = setup(boss, clock, school, library_key=key)
    # guard: not-a-secret: a failure code
    assert ending(found) == ("failed", code, "library_key") and steps(found)[2] == f"failed:{code}"
    assert not box.values and not VideoLibraryKey.objects.exists()


def test_a_key_that_cannot_be_tried_on_another_library_is_not_taken(boss, clock, school, box, service):
    """The very first client: with one library in the account, a key of the whole account looks like the right one."""
    setup(boss, clock, school)
    service.keys[WIDE] = None
    found = setup(boss, clock, school, library_key=WIDE)
    assert ending(found) == ("failed", "key_unproven", "library_key") and not box.values
    give(service, school, KEY)  # an empty library is enough
    assert steps(setup(boss, clock, school, library_key=KEY)) == ["done"] * 4


# --- a new key, and the old one --------------------------------------------------------------------------------------


def test_a_new_key_replaces_the_old_one_and_the_old_one_is_remembered(boss, manager, clock, school, box, connected):
    found = setup(boss, clock, school, "rotate")
    assert ending(found) == ("done", "", "library_key") and steps(found) == ["done", "done", "waiting", "waiting"]
    assert found["connection"]["key_last4"] == "aaaa" and found["old_key"] is None  # the old one is still in use
    found = setup(boss, clock, school, "rotate", library_key=NEW_KEY)
    assert steps(found) == ["done"] * 4 and box.values["api_key"] == NEW_KEY  # guard: not-a-secret: made-up values
    assert found["connection"]["key_last4"] == "bbbb" and found["old_key"]["last4"] == "aaaa"

    assert ask(manager, clock, school, "old-key-deleted", library_key="x").status_code == 400
    response = ask(manager, clock, school, "old-key-deleted")
    assert response.status_code == 200 and response.json()["old_key"] is None
    assert answer(ask(manager, clock, school, "old-key-deleted")) == (409, "no_old_key")
    event = AuditEvent.objects.get(action="video.old_key_deleted", outcome="success")
    assert set(event.details) == {"library_ref", "fingerprint"}


def test_who_may_say_that_the_old_key_is_deleted(boss, viewer, manager, clock, school, box, connected):
    setup(boss, clock, school, "rotate", library_key=NEW_KEY)
    body = {"version": version(school)}
    assert viewer.send("post", path(school, "library/old-key-deleted/"), body).status_code == 403
    assert answer(manager.send("post", path(school, "library/old-key-deleted/"), body)) == (403, "step_up_required")
    assert read(boss, school)["old_key"]["last4"] == "aaaa"


def test_the_old_key_is_not_to_be_deleted_while_a_server_has_it(boss, clock, school, box, boxes, service, connected):
    second = add_server(school, boxes, "web-2", "192.0.2.20")
    assert ending(setup(boss, clock, school)) == ("done", "", "library_key")  # the new server has nothing yet
    setup(boss, clock, school, library_key=KEY)
    assert second.values["api_key"] == KEY  # guard: not-a-secret: made-up values
    second.says["set"] = ("busy", "deploy_running", 3)
    found = setup(boss, clock, school, "rotate", library_key=NEW_KEY)
    assert ending(found) == ("failed", "deploy_running", None) and found["old_key"] is None
    assert answer(ask(boss, clock, school, "old-key-deleted")) == (409, "no_old_key")
    found = setup(boss, clock, school)  # the other server still has to get the new one
    assert ending(found) == ("done", "", "library_key")
    found = setup(boss, clock, school, library_key=NEW_KEY)
    assert steps(found) == ["done"] * 4 and found["old_key"]["last4"] == "aaaa"


def test_a_key_that_a_person_typed_on_the_server_is_taken_as_it_is(boss, clock, school, box, service):
    setup(boss, clock, school)
    library = read(boss, school)["library_id"]
    box.values = {"library": library, "site": SITE, "staff": STAFF, "api_key": KEY, "webhook_secret": HOOK,
                  "signing_key_id": SIGN_ID, "signing_secret": SIGN}  # fmt: skip
    found = setup(boss, clock, school)
    assert steps(found) == ["done"] * 4 and found["connection"]["key_last4"] is None
    assert [action for action, _ in box.calls] == ["show", "show"]


@pytest.mark.parametrize("name", ["site", "staff", "webhook_secret", "signing_secret"])
def test_a_server_with_one_wrong_value_is_not_right(boss, clock, school, box, connected, name):
    box.values[name] = "other." + DOMAIN if name in ("site", "staff") else "Z8" * 16
    assert ending(setup(boss, clock, school)) == ("done", "", "library_key")
    assert steps(setup(boss, clock, school, library_key=KEY)) == ["done"] * 4


# --- what goes wrong -------------------------------------------------------------------------------------------------


def test_what_the_setup_waits_for_is_no_failure(boss, clock, school, boxes):
    found = setup(boss, clock, school)
    assert steps(found)[2] == "waiting:no_server" and ending(found) == ("done", "", None)
    fresh = add_server(school, boxes, deployed=False)
    found = setup(boss, clock, school)
    assert steps(found)[2] == "waiting:not_deployed" and ending(found) == ("done", "", None) and not fresh.calls
    assert found["job"]["steps"][2]["servers"][0]["failure_code"] == "not_deployed"


def test_a_server_with_old_scripts_waits_for_its_update(boss, clock, school, box):
    box.says["show"] = 126
    found = setup(boss, clock, school)
    assert steps(found)[2] == "waiting:server_scripts_too_old" and ending(found) == ("done", "", None)


@pytest.mark.parametrize(
    ("says", "state", "code"),
    [
        (("busy", "deploy_running", 3), "failed", "deploy_running"),
        (("refused", "other_domain", 6), "failed", "other_domain"),
        (("failed", "not_healthy_before", 4), "failed", "not_healthy_before"),
        (("failed", "something_new", 4), "failed", "config"),
        (("rolled_back", "not_healthy", 20), "failed", "rolled_back"),
        ("lost", "unknown", "lost"),
        (transport.ConnectFailed("timeout"), "failed", "unreachable"),
    ],
)
def test_a_server_that_did_not_take_the_values(boss, clock, school, box, service, says, state, code):
    setup(boss, clock, school)
    give(service, school, KEY)
    box.says["set"] = says
    found = setup(boss, clock, school, library_key=KEY)
    # guard: not-a-secret: a failure code
    assert ending(found) == (state, code, None) and steps(found)[2:] == [f"{state}:{code}", "waiting"]
    assert found["connection"] is None and not Alert.objects.filter(kind="video.library_unsure").exists()
    alerts = Alert.objects.filter(kind="video.site_at_risk")
    assert [alert.severity for alert in alerts] == (["warning"] if says in ("lost",) else [])
    library = service.libraries[found["library_id"]]
    assert "webhook_url" not in library  # the service sends nothing to a server that could not check it
    assert ending(setup(boss, clock, school)) == ("done", "", "library_key")
    assert not alerts.filter(resolved_at=None).exists() or state in ("unknown",)  # asking alone settles nothing
    assert steps(setup(boss, clock, school, library_key=KEY)) == ["done"] * 4
    assert not alerts.filter(resolved_at=None).exists()


@pytest.mark.parametrize("says", [("rollback_failed", "not_healthy", 21), "lost"])
def test_after_a_server_in_danger_the_next_one_is_not_touched(boss, clock, school, box, boxes, connected, says):
    second = add_server(school, boxes, "web-2", "192.0.2.20")
    box.says["set"] = says
    found = setup(boss, clock, school, "rotate", library_key=NEW_KEY)
    assert not second.calls and [row["state"] for row in found["job"]["steps"][2]["servers"]][1] == "waiting"


def test_an_error_after_it_does_not_hide_a_site_in_danger(boss, clock, school, box, connected, monkeypatch):
    box.says["set"] = ("rollback_failed", "not_healthy", 21)

    def broken(self, rows):
        raise RuntimeError

    monkeypatch.setattr(video_setup_jobs._Setup, "_judge_servers", broken)
    found = setup(boss, clock, school, "rotate", library_key=NEW_KEY)
    assert found["job"]["failure_code"] == "worker_error"
    assert Alert.objects.get(kind="video.site_at_risk").severity == "critical"


def test_the_old_key_is_not_offered_while_a_server_that_nobody_reached_may_have_it(
    boss, clock, school, box, boxes, connected
):
    second = add_server(school, boxes, "web-2", "192.0.2.20")
    second.says["show"] = transport.ConnectFailed("timeout")
    found = setup(boss, clock, school, "rotate", library_key=NEW_KEY)
    assert found["connection"]["key_last4"] == "bbbb" and found["old_key"] is None
    found = setup(boss, clock, school, library_key=NEW_KEY)
    assert steps(found) == ["done"] * 4 and found["old_key"]["last4"] == "aaaa"


def test_each_server_says_whether_it_has_the_key_and_whether_anybody_knows(boss, clock, school, box, boxes, connected):
    def told(found) -> dict:
        return {row["label"]: (row["current"], row["unsure"]) for row in found["connection"]["servers"]}

    assert told(connected) == {"web-1": (True, False)}
    second = add_server(school, boxes, "web-2", "192.0.2.20")
    second.says["set"] = "lost"
    found = setup(boss, clock, school, "rotate", library_key=NEW_KEY)
    assert told(found) == {"web-1": (True, False), "web-2": (False, True)}
    VideoLibraryJob.objects.filter(pk=newest(school).pk).delete()  # guard: unscoped-ok: test
    assert told(read(boss, school)) == told(found)  # it hangs on no job: a later check does not hide it


def test_a_server_that_moved_meanwhile_is_told_so(boss, clock, school, box, connected, monkeypatch):
    def moved(*args):
        raise RemoteRefused("client_changed")

    monkeypatch.setattr(video_setup_jobs.services, "video_install_show", moved)
    assert ending(setup(boss, clock, school)) == ("failed", "client_changed", None)


def test_a_key_that_comes_back_is_the_one_that_counts(boss, clock, school, box, connected):
    setup(boss, clock, school, "rotate", library_key=NEW_KEY)
    ask(boss, clock, school, "old-key-deleted")
    found = setup(boss, clock, school, "rotate", library_key=KEY)  # the service still takes it: it was not deleted
    assert steps(found) == ["done"] * 4
    assert (found["connection"]["key_last4"], found["old_key"]["last4"]) == ("aaaa", "bbbb")
    assert steps(setup(boss, clock, school)) == ["done"] * 4  # the panel expects the one that is there


def test_after_a_lost_answer_the_servers_word_is_not_enough(boss, clock, school, box, service):
    """The file may hold the new values while the old ones still run: only another ``set`` settles that."""
    setup(boss, clock, school)
    give(service, school, KEY)
    real = box.run

    def took_it_and_got_lost(command, stdin):
        outcome = real(command, stdin)
        return transport.Outcome(None, [], True, 5) if command.endswith("set") else outcome

    box.run = took_it_and_got_lost
    setup(boss, clock, school, library_key=KEY)
    box.run = real
    assert box.values and VideoServerKey.objects.get().unsure
    assert ending(setup(boss, clock, school)) == ("done", "", "library_key")
    found = setup(boss, clock, school, library_key=KEY)
    assert steps(found) == ["done"] * 4 and not VideoServerKey.objects.get().unsure


def test_a_server_that_could_not_go_back_is_a_critical_alert_until_it_is_right(boss, clock, school, box, connected):
    box.says["set"] = ("rollback_failed", "not_healthy", 21)
    found = setup(boss, clock, school, "rotate", library_key=NEW_KEY)
    assert ending(found) == ("failed", "rollback_failed", None)
    alert = Alert.objects.get(kind="video.site_at_risk")
    assert alert.severity == "critical" and alert.resolved_at is None
    setup(boss, clock, school)  # it says the old values, but nobody knows what runs
    alert.refresh_from_db()
    assert alert.resolved_at is None and VideoServerKey.objects.get().unsure
    setup(boss, clock, school, library_key=NEW_KEY)
    alert.refresh_from_db()
    assert alert.resolved_at is not None


def test_the_alert_ends_although_another_server_has_no_release_yet(boss, clock, school, box, boxes, connected):
    add_server(school, boxes, "web-2", "192.0.2.20", deployed=False)
    box.says["set"] = "lost"
    setup(boss, clock, school, "rotate", library_key=NEW_KEY)
    alert = Alert.objects.get(kind="video.site_at_risk")
    assert alert.resolved_at is None
    setup(boss, clock, school, library_key=NEW_KEY)
    alert.refresh_from_db()
    assert alert.resolved_at is not None


def test_a_lost_answer_is_said_before_a_server_that_nobody_reached(boss, clock, school, box, boxes, connected):
    second = add_server(school, boxes, "web-2", "192.0.2.20")
    box.says["show"], second.says["set"] = transport.ConnectFailed("timeout"), "lost"
    found = setup(boss, clock, school, "rotate", library_key=NEW_KEY)
    assert ending(found)[:2] == ("unknown", "lost")


def test_a_server_of_another_library_is_left_alone_and_no_key_is_asked_for(boss, clock, school, box):
    box.values = {"library": str(uuid.uuid4())}
    found = setup(boss, clock, school)
    assert ending(found) == ("failed", "library_differs", None)


def test_a_wrong_servers_answer_is_no_answer(boss, clock, school, box):
    box.line = lambda action, request, *_: Box.line(box, action, str(uuid.uuid4()))
    found = setup(boss, clock, school)
    assert ending(found) == ("failed", "unreachable", None)


def test_a_library_of_that_name_is_for_a_person_to_judge(boss, clock, school, service, box):
    found_id = service.add("school-one")
    found = setup(boss, clock, school)
    assert ending(found) == ("failed", "library_exists", None) and steps(found)[0] == "failed:library_exists"
    assert found["job"]["library_id"] == str(found_id) and found["library_id"] is None
    link(boss, clock, make_client(slug="school-two", domain="two.example.test"), found_id)
    found = setup(boss, clock, school)
    assert ending(found)[1] == "library_of_another" and found["job"]["library_id"] is None


def test_a_create_without_an_answer_is_unknown_and_never_sent_again(boss, clock, school, service, box):
    service.fail["POST", "/libraries"] = ConnectionResetError()
    found = setup(boss, clock, school)
    assert ending(found) == ("unknown", "network", None) and steps(found)[0] == "unknown:network"
    assert Alert.objects.filter(kind="video.library_unsure", resolved_at=None).exists()


def test_a_made_library_is_linked_even_when_the_next_step_fails(boss, clock, school, service, box):
    service.fail["PUT", ""] = 500
    found = setup(boss, clock, school)
    assert steps(found)[:2] == ["done", "unknown:bad_response"] and found["library_id"] in service.libraries
    assert steps(setup(boss, clock, school))[:2] == ["done", "done"] and len(service.libraries) == 1


@pytest.mark.parametrize(
    ("fails", "code", "sent"),
    [(500, "test_unsure", None), (429, "test_not_sent", False), (401, "test_refused", False)],
)
def test_a_test_message_that_was_not_sent(boss, clock, school, box, service, connected, fails, code, sent):
    service.fail["POST", "/webhooks/test"] = fails
    found = setup(boss, clock, school)
    # guard: not-a-secret: a failure code
    assert ending(found) == ("failed", code, None) and found["job"]["test_sent"] is sent
    # guard: not-a-secret: a failure code
    assert steps(found) == ["done", "done", "done", f"failed:{code}"]


def test_credentials_without_a_webhook_secret_stop_it(boss, clock, school, box, service):
    service.credentials = {"signing_key_id": SIGN_ID}
    assert ending(setup(boss, clock, school)) == ("failed", "bad_response", None)


def test_without_a_signing_pair_the_server_gets_none(boss, clock, school, box, service):
    service.credentials = {"webhook_secret": HOOK}
    setup(boss, clock, school)
    give(service, school, KEY)
    assert steps(setup(boss, clock, school, library_key=KEY)) == ["done"] * 4
    assert box.values["signing_secret"] is None


def test_a_worker_that_stops_or_is_lost_leaves_no_step_running(
    boss, clock, school, box, service, connected, monkeypatch
):
    def stop(*args):
        raise SoftTimeLimitExceeded

    monkeypatch.setattr(video_setup_jobs.services, "video_install_change", stop)
    found = setup(boss, clock, school, "rotate", library_key=NEW_KEY)
    assert ending(found) == ("failed", "worker_error", None) and VideoServerKey.objects.get().unsure
    assert "running" not in json.dumps(found["job"])

    monkeypatch.setattr(video_setup_jobs.services, "video_install_show", lambda *_: (_ for _ in ()).throw(SystemExit))
    ask(boss, clock, school)
    with pytest.raises(SystemExit):
        video_setup_jobs.run(str(newest(school).pk))
    tasks.library_tick()
    assert newest(school).state == "running"
    library_jobs.tick(timezone.now() + timedelta(minutes=26))
    found = read(boss, school)
    assert ending(found) == ("unknown", "worker_lost", None) and "running" not in json.dumps(found["job"])


def test_a_job_past_its_deadline_does_nothing_more(boss, clock, school, box, service, connected, monkeypatch):
    original = video_setup_jobs.services.video_install_show

    def late(server_id, job_id):
        library_jobs.tick(timezone.now() + timedelta(hours=3))
        return original(server_id, job_id)

    monkeypatch.setattr(video_setup_jobs.services, "video_install_show", late)
    box.calls = []
    found = setup(boss, clock, school, "rotate", library_key=NEW_KEY)
    assert ending(found) == ("unknown", "worker_lost", None) and "set" not in [action for action, _ in box.calls]


def test_a_rotation_needs_a_library_and_every_request_a_code(boss, viewer, clock, school):
    assert answer(boss.send("post", path(school, "library/setup/"), {"version": 0})) == (403, "step_up_required")
    assert answer(ask(boss, clock, school, "rotate")) == (404, "not_linked")
    assert viewer.send("post", path(school, "library/setup/"), {"version": 0}).status_code == 403
    assert ask(boss, clock, school, pasted="x").status_code == 400


def test_another_library_shows_nothing_of_the_first_ones_key(boss, clock, school, box, service, connected):
    unlink(boss, clock, school, 1)
    assert read(boss, school)["connection"] is None
    boss.step_up(clock, CLIENT)
    body = {"version": 1, "library_id": str(service.add("other"))}
    assert boss.send("put", path(school, "library/"), body).status_code == 201
    found = read(boss, school)
    assert (found["connection"], found["old_key"], found["connected_at"]) == (None, None, None)


# --- the secrets -----------------------------------------------------------------------------------------------------


def _whole_database() -> str:
    """Every row of every table, as text."""
    found = []
    with connection.cursor() as cursor:
        for table in connection.introspection.table_names(cursor):
            cursor.execute(f'SELECT t::text FROM "{table}" t')  # noqa: S608  (the tables' own names)
            found += [row[0] for row in cursor.fetchall()]
    return "\n".join(found)


def test_no_secret_is_kept_logged_or_told(boss, clock, school, box, service, queued, caplog, connected):
    caplog.set_level(logging.DEBUG)
    ask(boss, clock, school, "rotate", library_key=NEW_KEY)
    waiting = _whole_database()
    work(school)
    service.fail["GET", "/signing-credentials"] = 500
    setup(boss, clock, school, library_key=NEW_KEY)
    box.says["set"] = RuntimeError(NEW_KEY)
    setup(boss, clock, school, "rotate", library_key=KEY)
    told = json.dumps(read(boss, school))
    everything = "\n".join([waiting, _whole_database(), told, caplog.text, repr(queued)])
    assert "web-1" in everything and "fingerprint" in everything  # it did look
    for secret in SECRETS:
        assert secret not in everything and secret[4:-4] not in everything
    values = actions.VideoValues(uuid.uuid4(), SITE, STAFF, KEY, HOOK, SIGN_ID, SIGN)
    assert not any(secret in repr(values) for secret in SECRETS)


def test_the_sessions_leave_one_event_each_without_values(boss, clock, school, box, connected):
    commands = [row.details["command"] for row in SshEvent.objects.filter(action="remote.command_run")]
    assert commands.count("video_install_change") == 1 and commands.count("video_install_show") == 2


# --- the surface -----------------------------------------------------------------------------------------------------


def test_the_sessions_need_a_running_setup_of_the_servers_client(boss, clock, school, box, connected):
    values = actions.VideoValues(uuid.uuid4(), SITE, STAFF, KEY, HOOK)
    done = newest(school).pk
    for session in (lambda: video_install_show(box.server.pk, done),
                    lambda: video_install_change(box.server.pk, done, values)):  # fmt: skip
        with pytest.raises(RemoteRefused) as refused:
            session()
        # guard: not-a-secret: a failure code
        assert refused.value.code == "job_not_found"
    ask(boss, clock, school)
    library_jobs.claim(newest(school).pk)
    other = add_server(make_client(slug="school-two", domain="two.example.test"), {}, "web-9", "192.0.2.90")
    with pytest.raises(RemoteRefused) as refused:
        video_install_change(other.server.pk, newest(school).pk, values)
    # guard: not-a-secret: a failure code
    assert refused.value.code == "client_changed"


@pytest.mark.parametrize(
    "bad",
    [
        {"api_key": "has space in the middle"}, {"api_key": 'quote"' + "x" * 20}, {"webhook_secret": "short"},
        {"webhook_secret": None}, {"signing_key_id": None}, {"api_key": "é" * 20}, {"api_key": "x" * 30 + "\n"},
        {"site": "https://x.example"}, {"staff": ""}, {"api_key": "x" * 513},
    ],
)  # fmt: skip
def test_a_value_the_server_would_refuse_is_never_sent(bad):
    good = {"library": uuid.uuid4(), "site": SITE, "staff": STAFF, "api_key": KEY, "webhook_secret": HOOK,
            "signing_key_id": SIGN_ID, "signing_secret": SIGN}  # fmt: skip
    request = str(uuid.uuid4())
    line = actions.video_install_change_stdin(request, "school-one", actions.VideoValues(**good))
    assert line.endswith(b"}\n") and len(line) <= actions.VIDEO_INSTALL_SET_MAX
    with pytest.raises(actions.InvalidArgument) as refused:
        actions.video_install_change_stdin(request, "school-one", actions.VideoValues(**{**good, **bad}))
    assert not any(str(value) in str(refused.value) for value in bad.values() if value)
    assert len(actions.video_install_show_stdin(request, "a" * 63)) <= actions.VIDEO_INSTALL_SHOW_MAX


def test_the_commands_and_the_limits():
    assert actions.video_install_command() == "video-install show"
    assert actions.video_install_command(change=True) == "video-install set"
    assert library_setup.STEP_LIMIT.total_seconds() > TIMEOUTS["video_install_change"] + TIMEOUTS["video_install_show"]
    # the platform's own example of a fingerprint is made the same way: HMAC-SHA256, 16 digits
    assert len(library_setup.fingerprint(uuid.uuid4(), "api_key", KEY)) == 16
