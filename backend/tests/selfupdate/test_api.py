"""The panel side of panel self-update (decision 53): Owners only, off unless switched on, a preview, the request, the
second Owner (or an Owner alone with a written reason), and what the worker writes to and reads from the host's folders.
The last test runs the real dispatcher between two worker ticks."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import UserSession
from audit.models import AuditEvent
from notifications.models import Alert
from selfupdate import worker
from selfupdate.models import Preview, UpdateRequest
from tests.rbac.conftest import Actor, clock, sign_in
from tests.test_deploy_cp_update import BASH, Host

__all__ = ["clock"]

pytestmark = pytest.mark.django_db

FROM, TO = "a" * 40, "b" * 40
URL = "/api/panel-update/"
S = UpdateRequest.State


@pytest.fixture(autouse=True)
def folders(settings, tmp_path):
    for name in ("inbox", "outbox"):
        (tmp_path / name).mkdir()
    settings.PANEL_SELF_UPDATE = True
    settings.PANEL_SELF_UPDATE_DIR = str(tmp_path)
    return tmp_path


@pytest.fixture(autouse=True)
def unthrottled(monkeypatch):
    original = Actor.step_up

    def step_up(self, clock, purpose):
        cache.clear()
        original(self, clock, purpose)

    monkeypatch.setattr(Actor, "step_up", step_up)


@pytest.fixture
def first(db, clock):
    return sign_in(clock, "first@example.test", owner=True)


@pytest.fixture
def second(db, clock, first):
    return sign_in(clock, "second@example.test", owner=True)


def inbox(folders) -> dict[str, str]:
    return {path.name: path.read_text() for path in (folders / "inbox").iterdir()}


def answer(folders, row, mode, *, state="finished", code="ok", running=FROM, log="", **extra):
    name = row.pk.hex
    data = {"version": 1, "id": name, "mode": mode, "state": state, "code": code, "from": running,
            "to": row.to_commit, **extra}  # fmt: skip
    (folders / "outbox" / f"{name}.result").write_text(json.dumps(data))
    if log:
        (folders / "outbox" / f"{name}.log").write_text(log)
    (folders / "inbox" / name).unlink(missing_ok=True)


def checked(actor, folders, **extra) -> Preview:
    """A preview asked through the API, handed to the host and answered."""
    response = actor.send("post", f"{URL}previews/", {"to": TO})
    assert response.status_code == 202, response.content
    row = Preview.objects.get(pk=response.json()["id"])
    worker.tick()
    assert inbox(folders) == {row.pk.hex: f"v1 {row.pk.hex} preview {TO}\n"}
    answer(folders, row, "preview", **extra)
    worker.tick()
    row.refresh_from_db()
    return row


def ask(actor, clock, preview, *, step_up=True, **body):
    if step_up:
        actor.step_up(clock, "panel.update_request")
    return actor.send("post", f"{URL}requests/", {"preview": str(preview.pk), **body})


def requested(actor, clock, folders, **body) -> UpdateRequest:
    response = ask(actor, clock, checked(actor, folders), **body)
    assert response.status_code == 201, response.content
    return UpdateRequest.objects.get(pk=response.json()["id"])


def approve(actor, clock, row, *, to=TO, step_up=True):
    if step_up:
        actor.step_up(clock, "panel.update_approve")
    return actor.send("post", f"{URL}requests/{row.pk}/approve/", {"to": to})


def cancel(actor, clock, row):
    actor.step_up(clock, "panel.update_cancel")
    return actor.send("post", f"{URL}requests/{row.pk}/cancel/")


def age(row, **fields):
    type(row).objects.filter(pk=row.pk).update(**{name: timezone.now() - value for name, value in fields.items()})


def reload(row):
    row.refresh_from_db()
    return row


def refused(response, status, code):
    assert response.status_code == status and response.json()["code"] in (code,), response.content


def actions(prefix="panel."):
    return [e.action for e in AuditEvent.objects.filter(action__startswith=prefix).order_by("seq")]


# --- the switch and who may ---------------------------------------------------------------------------------------


def test_it_is_off_by_default_and_then_touches_nothing(settings, clock, first, second, folders):
    preview = checked(first, folders)
    row = ask(first, clock, preview, alone_reason="urgent fix")
    assert row.status_code == 201
    settings.PANEL_SELF_UPDATE = False
    age(UpdateRequest.objects.get(), approved_at=worker.CANCEL_WINDOW)

    worker.tick()

    assert inbox(folders) == {} and UpdateRequest.objects.get().state == S.APPROVED
    refused(first.send("post", f"{URL}previews/", {"to": TO}), 409, "self_update_off")
    refused(ask(first, clock, preview), 409, "self_update_off")
    refused(approve(second, clock, UpdateRequest.objects.get()), 409, "self_update_off")
    assert first.get(URL).json()["enabled"] is False
    assert cancel(first, clock, UpdateRequest.objects.get()).status_code == 200


def test_the_shipped_default_is_off():
    from config.settings import base

    assert base.PANEL_SELF_UPDATE is False


def test_only_an_owner_sees_or_does_anything(clock, first, second, folders):
    row = requested(first, clock, folders)
    staff = sign_in(clock, "ops@example.test", {"deploy.approve": "all", "users.view": "all"})

    for path in (URL, f"{URL}previews/{row.preview_id}/", f"{URL}requests/{row.pk}/"):
        assert staff.get(path).status_code == 403, path
    assert staff.send("post", f"{URL}previews/", {"to": TO}).status_code == 403
    assert staff.send("post", f"{URL}requests/", {"preview": str(row.preview_id)}).status_code == 403
    assert staff.send("post", f"{URL}requests/{row.pk}/approve/", {"to": TO}).status_code == 403
    assert staff.send("post", f"{URL}requests/{row.pk}/cancel/").status_code == 403
    assert reload(row).state == S.WAITING


# --- the preview --------------------------------------------------------------------------------------------------


def test_a_preview_is_handed_over_and_its_answer_stored_bounded(first, folders):
    row = checked(
        first,
        folders,
        log="== 1/8 backup\nupdate: DRY RUN OK\x1b[31m\n",
        merges=[{"commit": TO, "subject": "Merge pull request #1", "title": "x" * 999}],
        migrations={"finance": 2},
        host_files=["deploy/nginx/a.conf"],
        dispatcher_sha256="f" * 64,
        unknown_member="dropped",
    )

    assert (row.state, row.result, row.from_commit) == (Preview.State.DONE, "ok", FROM)
    body = first.get(f"{URL}previews/{row.pk}/").json()
    assert body["detail"]["migrations"] == {"finance": 2} and len(body["detail"]["merges"][0]["title"]) == 200
    assert "unknown_member" not in body["detail"] and "\x1b" not in body["log"] and "DRY RUN OK" in body["log"]
    assert actions() == ["panel.update_preview_requested", "panel.update_preview_finished"]


@pytest.mark.parametrize("to", ["", "abc", "A" * 40, "main"])
def test_a_preview_takes_only_a_full_commit_hash(first, to):
    assert first.send("post", f"{URL}previews/", {"to": to}).status_code == 400
    assert not Preview.objects.exists()


def test_one_preview_at_a_time(first, folders):
    assert first.send("post", f"{URL}previews/", {"to": TO}).status_code == 202
    refused(first.send("post", f"{URL}previews/", {"to": TO}), 409, "preview_running")


@pytest.mark.parametrize(
    "content",
    ["not json", "[]", json.dumps({"version": 1}), "x" * (300 * 1024)],
)
def test_an_answer_the_dispatcher_would_not_write_is_refused(first, folders, content):
    first.send("post", f"{URL}previews/", {"to": TO})
    row = Preview.objects.get()
    worker.tick()
    (folders / "outbox" / f"{row.pk.hex}.result").write_text(content)

    worker.tick()

    assert (reload(row).state, row.result) == (Preview.State.DONE, "bad_answer")


def test_a_request_the_host_never_takes_is_withdrawn(first, folders):
    first.send("post", f"{URL}previews/", {"to": TO})
    worker.tick()
    age(Preview.objects.get(), dispatched_at=worker.ANSWER_WINDOW)

    worker.tick()

    assert Preview.objects.get().result == "no_answer" and inbox(folders) == {}


def test_a_missing_folder_fails_closed(first, folders):
    (folders / "inbox").rmdir()
    first.send("post", f"{URL}previews/", {"to": TO})

    worker.tick()

    assert Preview.objects.get().result == "spool_failed"


# --- asking -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("extra", "code"),
    [
        ({"state": "refused", "code": "not_on_main"}, "preview_not_ok"),
        ({"code": "dry_run_failed"}, "preview_not_ok"),
        ({"running": TO}, "nothing_to_update"),
        ({"new_env_keys": ["NEW_SETTING"]}, "host_step_needed"),
    ],
)
def test_a_preview_that_does_not_allow_an_update(clock, first, second, folders, extra, code):
    refused(ask(first, clock, checked(first, folders, **extra)), 409, code)
    assert not UpdateRequest.objects.exists()


def test_an_old_preview_is_not_enough(clock, first, second, folders):
    preview = checked(first, folders)
    age(preview, finished_at=timedelta(hours=2))
    refused(ask(first, clock, preview), 409, "preview_stale")


def test_asking_needs_a_step_up_of_its_own_purpose(clock, first, second, folders):
    preview = checked(first, folders)
    refused(ask(first, clock, preview, step_up=False), 403, "step_up_required")
    first.step_up(clock, "panel.update_cancel")
    refused(ask(first, clock, preview, step_up=False), 403, "step_up_required")
    assert not UpdateRequest.objects.exists()
    assert AuditEvent.objects.filter(action="panel.update_requested", outcome="refused").count() == 2


def test_one_update_at_a_time(clock, first, second, folders):
    row = requested(first, clock, folders)
    refused(ask(second, clock, row.preview), 409, "update_open")
    with pytest.raises(IntegrityError), transaction.atomic():
        UpdateRequest.objects.create(
            preview=row.preview, from_commit=FROM, to_commit=TO, requested_by=first.user, rule="second_person",
            state=S.APPROVED,
        )  # fmt: skip


# --- the second Owner ---------------------------------------------------------------------------------------------


def test_the_second_owner_approves_and_the_worker_hands_it_over_after_the_cancel_window(clock, first, second, folders):
    row = requested(first, clock, folders)
    assert (row.state, row.rule) == (S.WAITING, "second_person")
    refused(approve(first, clock, row), 403, "self_approval")
    refused(approve(second, clock, row, step_up=False), 403, "step_up_required")
    refused(approve(second, clock, row, to="c" * 40), 409, "commit_mismatch")
    worker.tick()
    assert inbox(folders) == {}

    assert approve(second, clock, row).status_code == 200

    assert reload(row).state == S.APPROVED and row.approved_by == second.user
    worker.tick()
    assert inbox(folders) == {}  # any Owner can still cancel
    age(row, approved_at=worker.CANCEL_WINDOW)
    worker.tick()
    assert inbox(folders) == {row.pk.hex: f"v1 {row.pk.hex} run {FROM} {TO}\n"}
    refused(cancel(first, clock, row), 409, "not_cancellable")
    worker.tick()  # handed over once only
    assert reload(row).state == S.DISPATCHED

    answer(folders, row, "run", state="refused", code="not_supported", dispatcher_sha256="f" * 64)
    worker.tick()

    assert (reload(row).state, row.result) == (S.REFUSED, "not_supported")
    assert Alert.objects.get(kind=worker.FAILED).severity == "warning"
    assert actions()[-3:] == ["panel.update_approved", "panel.update_dispatched", "panel.update_refused"]
    last = AuditEvent.objects.filter(action="panel.update_refused", outcome="success").get()
    assert last.details["host_result"] == "not_supported" and last.details["dispatcher_sha256"] == "f" * 64
    assert not Alert.objects.filter(kind="panel.update_without_second_person").exists()


def test_a_finished_run_is_recorded(clock, first, second, folders):
    row = requested(first, clock, folders)
    approve(second, clock, row)
    age(row, approved_at=worker.CANCEL_WINDOW)
    worker.tick()
    answer(folders, row, "run", log="update: DONE\n")

    worker.tick()

    assert (reload(row).state, row.result, row.log) == (S.FINISHED, "ok", "update: DONE\n")
    assert not Alert.objects.filter(kind=worker.FAILED).exists()
    assert actions()[-1] == "panel.update_finished"
    assert first.get(f"{URL}requests/{row.pk}/").json()["log"] == "update: DONE\n"


def test_a_run_the_host_never_answers_needs_a_person(clock, first, second, folders):
    row = requested(first, clock, folders)
    approve(second, clock, row)
    age(row, approved_at=worker.CANCEL_WINDOW)
    worker.tick()
    age(row, dispatched_at=worker.ANSWER_WINDOW)

    worker.tick()

    assert (reload(row).state, row.result) == (S.NO_ANSWER, "no_answer")
    assert inbox(folders) == {} and Alert.objects.get(kind=worker.FAILED).severity == "critical"


@pytest.mark.parametrize("who", ["approver", "requester", "requester_session"])
def test_the_hand_over_reads_the_people_and_their_sessions_again(clock, first, second, folders, who):
    row = requested(first, clock, folders)
    approve(second, clock, row)
    gone = second if who == "approver" else first
    if who != "requester":
        UserSession.objects.filter(user=gone.user).update(revoked_at=timezone.now())
    else:
        type(gone.user).objects.filter(pk=gone.user.pk).update(is_active=False)
    age(row, approved_at=worker.CANCEL_WINDOW)

    worker.tick()

    assert (reload(row).state, row.result) == (S.REFUSED, "approver_not_eligible")
    assert inbox(folders) == {}


def test_nobody_approves_after_a_day(clock, first, second, folders):
    row = requested(first, clock, folders)
    age(row, created_at=timedelta(hours=25))

    refused(approve(second, clock, row), 409, "not_approvable")

    assert reload(row).state == S.EXPIRED and actions()[-1] == "panel.update_expired"


def test_an_approval_the_worker_did_not_take_in_time_expires(clock, first, second, folders):
    row = requested(first, clock, folders)
    approve(second, clock, row)
    age(row, approved_at=worker.DISPATCH_WINDOW + timedelta(minutes=1))

    worker.tick()

    assert reload(row).state == S.EXPIRED and inbox(folders) == {}


def test_any_owner_cancels_before_the_hand_over(clock, first, second, folders):
    row = requested(first, clock, folders)
    approve(second, clock, row)

    assert cancel(first, clock, row).status_code == 200

    age(row, approved_at=worker.CANCEL_WINDOW)
    worker.tick()
    assert reload(row).state == S.CANCELLED and row.cancelled_by == first.user and inbox(folders) == {}


# --- an Owner alone -----------------------------------------------------------------------------------------------


def test_the_only_owner_needs_a_written_reason(clock, first, folders):
    preview = checked(first, folders)
    assert ask(first, clock, preview).status_code == 400

    response = ask(first, clock, preview, alone_reason="only me today")

    assert response.status_code == 201, response.content
    row = UpdateRequest.objects.get()
    assert (row.state, row.rule) == (S.APPROVED, "single_holder")
    assert Alert.objects.get(kind="panel.update_without_second_person").severity == "critical"
    event = AuditEvent.objects.get(action="panel.update_requested", outcome="success")
    assert event.details["reason_given"] is True and "only me today" not in str(event.details)
    age(row, approved_at=worker.CANCEL_WINDOW)
    worker.tick()
    assert inbox(folders) == {row.pk.hex: f"v1 {row.pk.hex} run {FROM} {TO}\n"}


def test_an_owner_goes_past_another_with_a_reason(clock, first, second, folders):
    row = requested(first, clock, folders, alone_reason="the other is away")
    assert (row.state, row.rule) == (S.APPROVED, "owner_bypass")
    assert Alert.objects.filter(kind="panel.update_without_second_person").exists()
    refused(approve(second, clock, row), 409, "not_approvable")


def test_alone_because_nobody_else_could_stops_when_somebody_can(clock, first, folders):
    row = requested(first, clock, folders, alone_reason="only me today")
    sign_in(clock, "new@example.test", owner=True)
    age(row, approved_at=worker.CANCEL_WINDOW)

    worker.tick()

    assert (reload(row).state, row.result) == (S.REFUSED, "approver_not_eligible")


# --- with the real dispatcher -------------------------------------------------------------------------------------


@pytest.mark.skipif(BASH is None, reason="bash is needed to run the dispatcher")
def test_the_worker_and_the_real_dispatcher_understand_each_other(settings, clock, first, second, tmp_path):
    root = tmp_path / "host"
    root.mkdir(mode=0o755)
    host = Host(root)
    settings.PANEL_SELF_UPDATE_DIR = str(host.base)
    target = host.commit("third", {"b.txt": "b"})

    first.send("post", f"{URL}previews/", {"to": target})
    worker.tick()
    assert host.run().returncode == 0
    worker.tick()
    preview = Preview.objects.get()
    assert (preview.result, preview.from_commit) == ("ok", host.current), preview.log

    assert ask(first, clock, preview).status_code == 201
    row = UpdateRequest.objects.get()
    assert approve(second, clock, row, to=target).status_code == 200
    age(row, approved_at=worker.CANCEL_WINDOW)
    worker.tick()
    assert host.run().returncode == 0
    worker.tick()

    assert (reload(row).state, row.result) == (S.REFUSED, "not_supported")  # this dispatcher only previews
