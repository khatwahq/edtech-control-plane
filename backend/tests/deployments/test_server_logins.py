"""Whose SSH key may log in to one server (deployments.server_logins). SSH is faked; the keys are made of fixed bytes:
nobody holds a private half."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from types import SimpleNamespace

import pytest
from django.core import mail
from django.db import connection
from django.utils import timezone

from deployments import server_logins
from deployments.models import ServerLoginJob, ServerLogins
from fleet import access_keys
from fleet.models import AccessKey, AccessKeyPlacement, Client, Server
from notifications.models import Alert
from remote import actions, server_login_jobs, transport
from tests.accounts.conftest import make_user
from tests.fleet.conftest import make_client
from tests.fleet.test_access_keys import ed, rsa
from tests.rbac.conftest import as_request, sign_in
from tests.remote.conftest import add_key, make_server, ready_server

from .conftest import events

pytestmark = pytest.mark.django_db
J = ServerLoginJob.State
SARA, OMAR, HAND = ed(b"s"), ed(b"o"), ed(b"h")
ON_SERVER = {SARA: "sara-1a2b3c4d", OMAR: "omar-1a2b3c4d"}


def print_of(key: str) -> str:
    return access_keys.parse(key).fingerprint


def row(key: str, managed=True, **more) -> dict:
    label = {"label": ON_SERVER.get(key, "x-1"), "added_by": "boss", "added_on": "2027-01-01"}
    return {
        "fingerprint": print_of(key), "type": "ssh-ed25519", "managed": managed,
        **(label if managed else dict.fromkeys(label)), **more,
    }  # fmt: skip


class Shell:
    """A server as Platform's access.sh answers."""

    def __init__(self, *rows):
        self.rows, self.says, self.calls = list(rows), None, []
        self.client = ""  # the slug in the server's own config

    def run(self, **kwargs):
        action, sent = kwargs["command"].split()[1], json.loads(kwargs["stdin"])
        assert kwargs["command"] in ("access show", "access add", "access remove")
        assert kwargs["username"] == "edtech-ops" and sent["schema"] == "edtech-access/1"
        self.calls.append((action, sent))
        if self.client and sent["client"] != self.client:
            line = {"step": "access", "action": action, "request_id": sent["request_id"], "status": "refused",
                    "keys": None, "reason": "wrong_client", "exit_code": 2}  # fmt: skip
            return transport.Outcome(2, [json.dumps(line)], False, 5)
        says, self.says = self.says, None
        if isinstance(says, BaseException):
            raise says
        if says == "lost before":
            return transport.Outcome(None, [], True, 5)
        if says == 126:
            return transport.Outcome(126, [], False, 5)
        status, reason, code = "ok", None, 0
        if isinstance(says, tuple):
            status, reason, code = says
        elif action == "add":
            new = access_keys.parse(sent["key"]).fingerprint
            status = "unchanged" if new in self.prints() else "added"
            if status == "added":
                self.rows.append(
                    {"fingerprint": new, "type": sent["key"].split()[0], "label": sent["label"],
                     "added_by": sent["added_by"], "added_on": "2027-01-01", "managed": True}
                )  # fmt: skip
        elif action == "remove":
            status = "removed" if sent["fingerprint"] in self.prints() else "unchanged"
            self.rows = [one for one in self.rows if one["fingerprint"] != sent["fingerprint"]]
        if says == "lost after":
            return transport.Outcome(None, [], True, 5)
        line = {"step": "access", "action": action, "request_id": sent["request_id"], "status": status,
                "keys": self.rows, "reason": reason, "exit_code": code}  # fmt: skip
        return transport.Outcome(code, ["access: a word", json.dumps(line)], False, 5)

    def prints(self):
        return [one["fingerprint"] for one in self.rows]


@pytest.fixture
def queue(monkeypatch, django_capture_on_commit_callbacks):
    waiting = []
    monkeypatch.setattr(server_logins, "_send", lambda pk: waiting.append(str(pk)))

    def work():
        """The ssh-worker, until nothing waits."""
        while waiting:
            with django_capture_on_commit_callbacks(execute=True):
                server_login_jobs.run(waiting.pop(0))

    return SimpleNamespace(waiting=waiting, work=work)


@pytest.fixture
def box(db, request, monkeypatch, queue):
    request.getfixturevalue("ssh_kek")
    server = ready_server(label="box-one")
    add_key(server)
    shell = Shell(row(HAND, managed=False))
    monkeypatch.setattr(transport, "run", shell.run)
    shell.server = server
    return shell


@pytest.fixture
def boss(db, clock):
    return sign_in(clock, "boss@example.test", owner=True)


@pytest.fixture
def go(boss, clock, queue, django_capture_on_commit_callbacks):
    def go(url, body=None, *, status=202, step_up=True, work=True):
        if step_up:
            boss.step_up(clock, access_keys.PURPOSE)
        with django_capture_on_commit_callbacks(execute=True):
            response = boss.send("post", url, body or {})
        assert response.status_code == status, response.content
        if work:
            queue.work()
        return response.json()

    return go


def url(server, *rest):
    return "/".join([f"/api/servers/{server.pk}/access", *rest]) + "/"


def listed(name, key) -> AccessKey:
    parsed = access_keys.parse(key)
    user, _ = make_user(f"lister{AccessKey.objects.count()}@example.test")
    return AccessKey.objects.create(name=name, public_line=parsed.line, fingerprint=parsed.fingerprint, added_by=user)


def page(boss, server) -> dict:
    return boss.get(url(server)).json()


def states(data) -> dict:
    return {person["name"]: person["state"] for person in data["people"]}


def last(data) -> tuple:
    change = data["last_change"]
    return change["action"], change["state"], change["reason"]


def test_the_last_change_is_the_one_that_was_asked_for(boss, box, go):
    sara = listed("sara", SARA)
    job = go(url(box.server, "add"), {"key_id": str(sara.pk)}, work=False)["job"]
    first = page(boss, box.server)["last_change"]["id"]
    assert first == job["id"] == str(ServerLoginJob.objects.get().pk)
    go(url(box.server, "remove"), {"fingerprint": sara.fingerprint})
    assert page(boss, box.server)["last_change"]["id"] != first


def test_reading_shows_the_people_and_what_else_stands_there(boss, box, go, queue):
    listed("sara", SARA), listed("omar", OMAR)
    box.rows.append(row(SARA))
    data = page(boss, box.server)
    assert (data["state"], data["read_at"], data["other_keys"]) == ("never_read", None, [])
    assert states(data) == {"sara": "unknown", "omar": "unknown"}
    data = go(url(box.server, "refresh"), step_up=False, work=False)
    assert data["job"]["action"] == "show" and data["job"]["state"] == "queued"
    go(url(box.server, "refresh"), step_up=False)
    assert len(box.calls) == 1  # one read at a time
    data = page(boss, box.server)
    assert data["state"] == "known" and data["read_at"] and data["job"] is None and data["last_change"] is None
    assert states(data) == {"sara": "on", "omar": "off"}
    sara = next(person for person in data["people"] if person["name"] == "sara")
    assert (sara["on_list"], sara["can_add"], sara["can_remove"], sara["added_on"]) == (True, True, True, "2027-01-01")
    assert data["other_keys"] == [
        {"fingerprint": print_of(HAND), "type": "ssh-ed25519", "label": None, "can_remove": False}
    ]


def test_a_listed_person_gets_a_login(boss, box, go):
    sara = listed("Sära Ali", SARA)
    data = go(url(box.server, "add"), {"key_id": str(sara.pk)}, work=False)
    assert states(data) == {"Sära Ali": "adding"}
    (told,) = [one for one in mail.outbox if "gets a login on" in one.subject]
    assert "box-one" in told.subject and "Sära Ali" in told.body
    go(url(box.server, "refresh"), step_up=False)
    (action, sent), *_ = box.calls
    assert action == "add" and sent["key"] == SARA and sent["label"] == f"Sara-Ali-{sara.pk.hex[:8]}"
    assert "@" not in sent["added_by"]  # no email address goes to a client's server
    data = page(boss, box.server)
    assert states(data) == {"Sära Ali": "on"} and last(data) == ("add", "done", None)
    assert AccessKeyPlacement.objects.get().server == box.server
    (asked,) = events("server_access.change_requested")
    assert asked.details["change"] == "add" and asked.details["server_ids"] == [str(box.server.pk)]
    server_logins.tick()
    server_logins.tick()
    (ended,) = events("server_access.change_finished")
    assert ended.details["state"] == "done" and ended.actor == asked.actor


def test_a_new_person_joins_the_list_with_one_code(boss, box, go):
    go(url(box.server, "add"), {"name": "سارة", "public_key": SARA + " sara@laptop"})
    assert AccessKey.objects.get().name == "سارة"
    assert box.calls[0][1]["label"].startswith("person-") and box.calls[0][1]["key"] == SARA
    assert go(url(box.server, "add"), {"name": "again", "public_key": SARA}, status=409)["code"] == "already_listed"


@pytest.mark.parametrize(
    ("body", "status", "word"),
    [
        ({"name": "a", "public_key": rsa(4096)}, 400, "key_type"),
        ({"name": "a", "public_key": "-----BEGIN OPENSSH PRIVATE KEY-----"}, 400, "private_key"),
        ({"name": "a", "public_key": 'command="id" ' + ed()}, 400, "not_a_public_key"),
        ({"key_id": "00000000-0000-0000-0000-000000000001"}, 409, "not_listed"),
    ],
)
def test_what_is_refused_starts_nothing(box, go, body, status, word):
    assert go(url(box.server, "add"), body, status=status)["code"] == word
    assert not box.calls and not AccessKey.objects.exists() and not ServerLoginJob.objects.exists()


def test_the_body_says_one_of_two_things(box, go):
    for body in ({}, {"name": "a"}, {"key_id": "00000000-0000-0000-0000-000000000001", "name": "a"}):
        go(url(box.server, "add"), body, status=400)
    assert go(url(box.server, "remove"), {"fingerprint": "nonsense"}, status=400)["code"] == "bad_fingerprint"
    assert not ServerLoginJob.objects.exists()


def test_who_may(clock, boss, box):
    sara = listed("sara", SARA)
    other = sign_in(clock, "other@example.test", {"servers.view": "all", "clients.view": "all"})
    assert other.get(url(box.server)).status_code == 403
    for rest, body in (("refresh", {}), ("add", {"key_id": str(sara.pk)}), ("remove", {"fingerprint": print_of(SARA)})):
        assert other.send("post", url(box.server, rest), body).status_code == 403
    assert other.send("post", f"/api/server-access/{sara.pk}/remove-everywhere/", {}).status_code == 403
    # an Owner without a fresh code
    assert boss.send("post", url(box.server, "add"), {"key_id": str(sara.pk)}).status_code == 403
    assert boss.send("post", url(box.server, "remove"), {"fingerprint": print_of(SARA)}).status_code == 403
    assert boss.send("post", f"/api/server-access/{sara.pk}/remove-everywhere/", {}).status_code == 403
    sara.refresh_from_db()
    assert sara.removed_at is None and not ServerLoginJob.objects.exists()


def test_a_key_the_panel_lost_still_comes_off(boss, box, go):
    box.rows.append(row(OMAR))
    go(url(box.server, "refresh"), step_up=False)
    lost = [one for one in page(boss, box.server)["other_keys"] if one["can_remove"]]
    assert [one["label"] for one in lost] == [ON_SERVER[OMAR]]
    go(url(box.server, "remove"), {"fingerprint": lost[0]["fingerprint"]})
    data = page(boss, box.server)
    assert last(data) == ("remove", "done", None) and box.prints() == [print_of(HAND)]


@pytest.mark.parametrize(
    ("says", "reason", "offered"),
    [
        (("refused", "last_key", 6), "last_key", "known"), (("refused", "not_managed", 6), "not_managed", "known"),
        (("busy", "busy", 3), "busy", "known"), (("failed", "not_root", 4), "config", "known"),
        (("failed", "new_word", 4), "internal", "known"), (126, "not_offered", "not_offered"),
        (transport.ConnectFailed("timeout"), "unreachable", "known"),
    ],
)  # fmt: skip
def test_a_removal_that_failed_is_an_alert_until_it_is_done(boss, box, go, says, reason, offered):
    sara = listed("sara", SARA)
    box.rows.append(row(SARA))
    go(url(box.server, "refresh"), step_up=False)
    box.says = says
    go(url(box.server, "remove"), {"fingerprint": sara.fingerprint})
    data = page(boss, box.server)
    assert last(data) == ("remove", "failed", reason) and states(data) == {"sara": "on"} and data["state"] == offered
    server_logins.tick()
    alert = Alert.objects.get(kind="server.access_not_removed")
    assert (
        alert.audience == "owners" and alert.severity == "critical" and "sara" in alert.text and "box-one" in alert.text
    )
    go(url(box.server, "remove"), {"fingerprint": sara.fingerprint})
    server_logins.tick()
    alert.refresh_from_db()
    assert alert.resolved_at is not None and states(page(boss, box.server)) == {"sara": "off"}


@pytest.mark.parametrize("arrived", [True, False])
def test_after_a_lost_answer_the_next_read_decides(boss, box, go, queue, arrived, django_capture_on_commit_callbacks):
    sara = listed("sara", SARA)
    box.says = "lost after"
    go(url(box.server, "add"), {"key_id": str(sara.pk)}, work=False)
    with django_capture_on_commit_callbacks(execute=True):
        server_login_jobs.run(queue.waiting.pop(0))
    data = page(boss, box.server)
    assert states(data) == {"sara": "unclear"} and last(data)[1] == "unclear" and len(queue.waiting) == 1
    assert AccessKeyPlacement.objects.exists()  # it may be there
    if not arrived:
        box.rows = box.rows[:1]
    queue.work()
    if arrived:
        assert last(page(boss, box.server)) == ("add", "done", None)
        return
    assert last(page(boss, box.server))[1] == "unclear"  # too early to say no
    later = timezone.now() - timedelta(minutes=30)
    ServerLoginJob.objects.update(finished_at=later)
    ServerLoginJob.objects.filter(action="show").update(created_at=later)
    with django_capture_on_commit_callbacks(execute=True):
        server_logins.tick()
    queue.work()
    assert last(page(boss, box.server)) == ("add", "failed", "not_applied")
    assert not AccessKeyPlacement.objects.exists()


def test_a_removal_that_stays_unclear_is_an_alert_and_the_server_is_asked_more_slowly(boss, box, go, queue):
    sara = listed("sara", SARA)
    go(url(box.server, "remove"), {"fingerprint": sara.fingerprint}, work=False)
    queue.waiting.clear()
    job = ServerLoginJob.objects.get()
    job.state, job.deadline = J.RUNNING, timezone.now() - timedelta(minutes=1)  # the worker died in it
    job.save()
    server_logins.tick()
    job.refresh_from_db()
    assert job.state == J.UNCLEAR and ServerLoginJob.objects.filter(action="show").count() == 1
    assert not Alert.objects.exists()
    ServerLoginJob.objects.filter(action="show").delete()
    job.finished_at = timezone.now() - timedelta(hours=8)
    job.save()
    for _ in range(3):
        server_logins.tick()
    assert ServerLoginJob.objects.filter(action="show").count() == 1
    assert Alert.objects.get().kind == "server.access_not_removed"


def test_somebody_leaves(boss, box, go, queue):
    second = make_server(label="box-two", client=box.server.client, address="192.0.2.77", status="ready")  # no way in
    third = make_server(label="box-three", client=box.server.client, address="192.0.2.78", status="ready")
    sara = listed("sara", SARA)
    box.rows.append(row(SARA))
    go(url(box.server, "refresh"), step_up=False)
    access_keys.record_placements(second.pk, [sara.pk])
    mail.outbox.clear()
    answer = go(f"/api/server-access/{sara.pk}/remove-everywhere/")
    assert {one["label"] for one in answer["servers"]} == {"box-one", "box-two"}
    assert box.prints() == [print_of(HAND)]
    sara.refresh_from_db()
    assert sara.removed_at is not None
    jobs = {job.server.label: (job.state, job.reason) for job in ServerLoginJob.objects.filter(action="remove")}
    assert jobs == {"box-one": ("done", ""), "box-two": ("failed", "unreachable")} and third.label not in jobs
    server_logins.tick()
    assert Alert.objects.get().subject_id == second.pk  # not in silence
    (asked,) = events("server_access.change_requested")
    assert len(asked.details["server_ids"]) == 2 and len(events("server_access.removed")) == 1
    assert any("box-one, box-two" in one.body or "box-two, box-one" in one.body for one in mail.outbox)
    # once more, for the one that is left
    assert [one["label"] for one in go(f"/api/server-access/{sara.pk}/remove-everywhere/")["servers"]] == ["box-two"]


def test_a_key_on_its_way_to_a_server_when_somebody_leaves_never_stays_there(box, go, queue):
    sara = listed("sara", SARA)
    go(url(box.server, "add"), {"key_id": str(sara.pk)}, work=False)
    go(f"/api/server-access/{sara.pk}/remove-everywhere/", work=False)
    queue.waiting.reverse()  # whatever the order
    queue.work()
    assert print_of(SARA) not in box.prints() and [action for action, _ in box.calls] == ["remove"]
    server_logins.tick()
    assert not Alert.objects.filter(kind="server.access_not_removed").exists()


def test_off_the_list_while_the_change_waits(box, go, queue):
    sara = listed("sara", SARA)
    go(url(box.server, "add"), {"key_id": str(sara.pk)}, work=False)
    AccessKey.objects.update(removed_at=timezone.now(), removed_by=sara.added_by)
    queue.work()
    assert not box.calls


def test_the_same_change_twice_is_one_job(box, go):
    sara = listed("sara", SARA)
    for _ in range(2):
        go(url(box.server, "add"), {"key_id": str(sara.pk)}, work=False)
    assert ServerLoginJob.objects.count() == 1


def test_an_archived_client_gets_nobody_new_but_loses_people(box, go):
    sara = listed("sara", SARA)
    box.rows.append(row(SARA))
    Client.objects.filter(pk=box.server.client_id).update(status="archived")
    assert go(url(box.server, "add"), {"key_id": str(sara.pk)}, status=409)["code"] == "client_archived"
    go(url(box.server, "remove"), {"fingerprint": sara.fingerprint})
    assert print_of(SARA) not in box.prints()


def test_an_rsa_key_of_the_list_can_come_off_but_not_go_on(boss, box, go):
    old = listed("old", rsa(4096))
    box.rows.append({**row(OMAR), "fingerprint": old.fingerprint, "type": "ssh-rsa", "label": f"panel-access-{old.pk}",
                     "added_by": None, "added_on": None})  # fmt: skip
    go(url(box.server, "refresh"), step_up=False)
    (person,) = page(boss, box.server)["people"]
    assert (person["state"], person["can_add"], person["can_remove"]) == ("on", False, True)
    assert go(url(box.server, "add"), {"key_id": str(old.pk)}, status=400)["code"] == "key_type"
    go(url(box.server, "remove"), {"fingerprint": old.fingerprint})
    assert old.fingerprint not in box.prints()


def test_a_server_that_went_out_of_service_is_not_found_or_refused(box, go, boss):
    Server.objects.filter(pk=box.server.pk).update(status="planned")
    sara = listed("sara", SARA)
    assert go(url(box.server, "add"), {"key_id": str(sara.pk)}, status=409)["code"] == "server_state"
    Server.objects.filter(pk=box.server.pk).update(archived_at=timezone.now())
    assert boss.get(url(box.server)).status_code == 404


@pytest.mark.parametrize(
    "change",
    [
        {"action": "add"}, {"request_id": "x"}, {"step": "other"}, {"exit_code": True}, {"keys": None}, {"keys": {}},
        {"keys": [{"fingerprint": "x"}]}, {"keys": [row(SARA, label="a\nb")]}, {"keys": [row(SARA, managed=1)]},
        {"keys": [row(SARA, fingerprint=None)]}, {"keys": [{**row(SARA), "more": 1}]}, {"status": "<b>"},
    ],
)  # fmt: skip
def test_an_answer_of_another_shape_is_no_answer(change):
    line = {"step": "access", "action": "show", "request_id": "r", "status": "ok", "keys": [row(SARA)],
            "reason": None, "exit_code": 0}  # fmt: skip
    assert server_logins.parse_answer([json.dumps(line)], "show", "r").found == [row(SARA)]
    assert server_logins.parse_answer([json.dumps({**line, **change})], "show", "r") is None
    assert server_logins.parse_answer([], "show", "r") is None


def test_a_read_that_failed_keeps_the_old_list(boss, box, go):
    go(url(box.server, "refresh"), step_up=False)
    first = ServerLogins.objects.get().read_at
    box.says = transport.ConnectFailed("timeout")
    go(url(box.server, "refresh"), step_up=False)
    data = page(boss, box.server)
    assert (
        data["state"] == "unreachable" and len(data["other_keys"]) == 1 and ServerLogins.objects.get().read_at == first
    )


def test_every_added_key_is_an_alert_for_owners_until_one_has_seen_it(boss, box, go, clock):
    sara = listed("sara", SARA)
    go(url(box.server, "add"), {"key_id": str(sara.pk)})
    server_logins.tick()
    alert = Alert.objects.get(kind="server.access_added")
    assert alert.resolved_at is None and alert.audience == "owners" and "sara" in alert.text
    user, _ = make_user("seen@example.test")
    Alert.objects.filter(pk=alert.pk).update(acknowledged_by=user, acknowledged_at=timezone.now())
    server_logins.tick()
    alert.refresh_from_db()
    assert alert.resolved_at is not None


def test_no_key_is_sent_without_an_approval(box, go):
    sara = listed("sara", SARA)
    go(url(box.server, "add"), {"key_id": str(sara.pk)}, work=False)
    assert ServerLoginJob.objects.get().approved_by == ServerLoginJob.objects.get().requested_by
    ServerLoginJob.objects.update(approved_at=None)
    server_login_jobs.run(str(ServerLoginJob.objects.get().pk))
    assert not box.calls and ServerLoginJob.objects.get().state == J.FAILED


def servers_of(boss, name) -> list[str]:
    data = boss.get("/api/server-access/").json()
    (person,) = [one for one in [*data["keys"], *data["removed"]] if one["name"] == name]
    return [server["label"] for server in person["servers"]]


def test_the_list_never_says_on_no_server_while_the_key_may_be_there(boss, box, go, queue):
    sara = listed("sara", SARA)
    assert servers_of(boss, "sara") == []
    box.rows.append(row(SARA))  # put there from the panel, which knows nothing of it
    go(url(box.server, "refresh"), step_up=False)
    assert servers_of(boss, "sara") == ["box-one"]
    box.says = transport.ConnectFailed("timeout")
    go(url(box.server, "remove"), {"fingerprint": sara.fingerprint})
    assert servers_of(boss, "sara") == ["box-one"]  # not confirmed
    go("/api/server-access/" + str(sara.pk) + "/remove/", status=200)
    assert servers_of(boss, "sara") == ["box-one"]
    listed("sara again", SARA)
    assert servers_of(boss, "sara again") == ["box-one"]
    go(url(box.server, "remove"), {"fingerprint": sara.fingerprint})
    assert servers_of(boss, "sara again") == []


def test_a_key_on_its_way_counts_also_after_a_read_that_does_not_show_it(boss, box, go, queue):
    sara = listed("sara", SARA)
    go(url(box.server, "refresh"), step_up=False, work=False)
    go(url(box.server, "add"), {"key_id": str(sara.pk)}, work=False)
    assert servers_of(boss, "sara") == ["box-one"]
    server_login_jobs.run(queue.waiting.pop(0))  # the read, before the key
    assert servers_of(boss, "sara") == ["box-one"] and states(page(boss, box.server)) == {"sara": "adding"}


def test_a_removal_is_taken_while_the_key_is_unclear_or_the_server_was_silent(boss, box, go, queue):
    sara = listed("sara", SARA)
    box.says = "lost after"
    go(url(box.server, "add"), {"key_id": str(sara.pk)}, work=False)
    server_login_jobs.run(queue.waiting.pop(0))
    assert states(page(boss, box.server)) == {"sara": "unclear"}
    ServerLogins.objects.update_or_create(server=box.server, defaults={"last_read": "unreachable"})
    assert page(boss, box.server)["state"] == "unreachable"
    go(url(box.server, "remove"), {"fingerprint": sara.fingerprint})
    assert print_of(SARA) not in box.prints() and last(page(boss, box.server)) == ("remove", "done", None)


def leaves(go, entry) -> list[dict]:
    answer = go(f"/api/server-access/{entry.pk}/remove-everywhere/")
    server_logins.tick()
    return answer["servers"]


@pytest.mark.parametrize("moved", ["to nobody", "to another client"])
@pytest.mark.parametrize("read_before", [True, False])
def test_a_key_comes_off_a_server_that_left_its_client(boss, box, go, moved, read_before):
    sara = listed("sara", SARA)
    client, box.client = box.server.client, box.server.client.slug
    go(url(box.server, "add"), {"key_id": str(sara.pk)})
    if not read_before:
        ServerLogins.objects.update(client=None)
    other = make_client() if moved == "to another client" else None
    Server.objects.filter(pk=box.server.pk).update(client=other)
    assert servers_of(boss, "sara") == ["box-one"]
    assert page(boss, box.server)["people"][0]["state"] == "on"
    assert leaves(go, sara)[0]["archived"] is False
    assert print_of(SARA) not in box.prints() and box.calls[-1][1]["client"] == client.slug
    assert ServerLoginJob.objects.get(action="remove").state == J.DONE
    assert not Alert.objects.filter(kind="server.access_not_removed").exists()
    assert boss.get("/api/server-access/").json() == {"keys": [], "removed": []}


def test_a_server_prepared_for_its_new_client_is_asked_by_the_new_name(boss, box, go):
    sara = listed("sara", SARA)
    go(url(box.server, "add"), {"key_id": str(sara.pk)})
    other = make_client()
    Server.objects.filter(pk=box.server.pk).update(client=other)
    box.client = other.slug  # the old name is refused, then the new one is asked
    leaves(go, sara)
    assert print_of(SARA) not in box.prints() and ServerLogins.objects.get(server=box.server).client == other


def test_nobody_is_added_to_a_server_without_a_client(boss, box, go):
    sara = listed("sara", SARA)
    Server.objects.filter(pk=box.server.pk).update(client=None)
    assert go(url(box.server, "add"), {"key_id": str(sara.pk)}, status=409)["code"] == "server_state"
    go(url(box.server, "refresh"), step_up=False)  # no name is known: it ends, and says so
    assert page(boss, box.server)["state"] == "unreachable" and not box.calls


@pytest.mark.parametrize("gone", [{"archived_at": timezone.now()}, {"status": "decommissioned"}])
def test_an_archived_server_that_keeps_the_key_is_an_alert_and_never_no_server(boss, box, go, gone):
    sara = listed("sara", SARA)
    go(url(box.server, "add"), {"key_id": str(sara.pk)})
    Server.objects.filter(pk=box.server.pk).update(**gone)
    assert servers_of(boss, "sara") == ["box-one"]
    assert [one["archived"] for one in leaves(go, sara)] == [True]
    assert servers_of(boss, "sara") == ["box-one"] and print_of(SARA) in box.prints()
    alert = Alert.objects.get(kind="server.access_not_removed")
    assert alert.resolved_at is None and "archived server" in alert.text and len(box.calls) == 1
    user, _ = make_user("seen@example.test")
    Alert.objects.filter(pk=alert.pk).update(acknowledged_by=user, acknowledged_at=timezone.now())
    server_logins.tick(), server_logins.tick()
    alert.refresh_from_db()
    assert alert.resolved_at and Alert.objects.filter(kind=alert.kind).count() == 1
    Server.objects.filter(pk=box.server.pk).update(archived_at=None, status="ready")
    leaves(go, sara)  # restored: now it works
    assert print_of(SARA) not in box.prints()


def test_an_unclear_removal_on_a_server_archived_meanwhile_ends_as_one_alert(boss, box, go, queue):
    sara = listed("sara", SARA)
    go(url(box.server, "add"), {"key_id": str(sara.pk)})
    box.says = "lost after"
    go(url(box.server, "remove"), {"fingerprint": sara.fingerprint}, work=False)
    server_login_jobs.run(queue.waiting.pop(0))
    Server.objects.filter(pk=box.server.pk).update(archived_at=timezone.now())
    server_logins.tick(), server_logins.tick()
    assert ServerLoginJob.objects.get(action="remove").state == J.FAILED
    assert Alert.objects.filter(kind="server.access_not_removed").count() == 1


def test_an_alert_on_a_server_in_service_stays_when_seen(boss, box, go):
    sara = listed("sara", SARA)
    box.rows.append(row(SARA))
    box.says = ("refused", "last_key", 6)
    go(url(box.server, "remove"), {"fingerprint": sara.fingerprint})
    server_logins.tick()
    user, _ = make_user("seen@example.test")
    Alert.objects.filter(kind="server.access_not_removed").update(acknowledged_by=user, acknowledged_at=timezone.now())
    server_logins.tick()
    assert Alert.objects.get(kind="server.access_not_removed").resolved_at is None


def test_a_key_taken_off_one_server_does_not_come_back_when_it_is_prepared_again(boss, box, go):
    sara, omar = listed("sara", SARA), listed("omar", OMAR)
    other = make_server(label="box-two")

    def gets(server) -> set:
        return {pk for pk, _line in server_logins.lines_for(server.pk)}

    go(url(box.server, "add"), {"key_id": str(sara.pk)})
    assert gets(box.server) == {sara.pk, omar.pk}
    go(url(box.server, "remove"), {"fingerprint": sara.fingerprint}, work=False)
    assert gets(box.server) == {omar.pk} and gets(other) == {sara.pk, omar.pk}  # from the moment it is asked for
    box.says = transport.ConnectFailed("timeout")
    go(url(box.server, "refresh"), step_up=False)
    assert ServerLoginJob.objects.get(action="remove").state == J.FAILED and gets(box.server) == {omar.pk}
    go(url(box.server, "add"), {"key_id": str(sara.pk)})
    assert gets(box.server) == {sara.pk, omar.pk}
    leaves(go, sara)
    assert gets(box.server) == {omar.pk}
    again = listed("sara", SARA)  # listed anew: she is meant to be there
    assert gets(box.server) == {omar.pk, again.pk}


def test_somebody_who_left_stays_on_the_page_while_the_key_may_be_there(boss, box, go, queue):
    sara = listed("sara", SARA)
    go(url(box.server, "add"), {"key_id": str(sara.pk)}, work=False)
    assert server_logins.claim(queue.waiting.pop(0))  # the add runs, and the answer is lost for good
    leaves_now = f"/api/server-access/{sara.pk}/remove-everywhere/"
    box.says = transport.ConnectFailed("timeout")
    go(leaves_now)
    assert ServerLoginJob.objects.get(action="remove").state == J.FAILED
    (person,) = page(boss, box.server)["people"]  # never read, and off the list
    assert (person["name"], person["on_list"], person["state"]) == ("sara", False, "unknown") and person["can_remove"]
    box.rows.append(row(SARA))
    go(url(box.server, "remove"), {"fingerprint": sara.fingerprint})
    assert page(boss, box.server)["people"] == [] and servers_of_all(boss) == []


def servers_of_all(boss) -> list:
    data = boss.get("/api/server-access/").json()
    return [server for person in [*data["keys"], *data["removed"]] for server in person["servers"]]


def test_trying_an_unclear_removal_again_never_closes_its_alert(boss, box, go, queue):
    sara = listed("sara", SARA)
    go(url(box.server, "add"), {"key_id": str(sara.pk)})
    box.says = "lost after"
    go(url(box.server, "remove"), {"fingerprint": sara.fingerprint}, work=False)
    server_login_jobs.run(queue.waiting.pop(0))
    queue.waiting.clear()
    ServerLoginJob.objects.filter(action="remove").update(finished_at=timezone.now() - timedelta(hours=2))
    server_logins.tick()
    alert = Alert.objects.get(kind="server.access_not_removed")
    queue.waiting.clear()
    go(url(box.server, "remove"), {"fingerprint": sara.fingerprint}, work=False)
    server_logins.tick()
    alert.refresh_from_db()
    assert alert.resolved_at is None  # the first one is replaced; the key may still be there
    queue.work()
    server_logins.tick()
    alert.refresh_from_db()
    assert alert.resolved_at is not None


def test_lines_written_by_hand_hide_nobody(boss, box, go):
    listed("sara", SARA)
    junk = {**row(HAND, managed=False), "type": "ssh-Ed25519", "label": "a b"}
    box.rows = [junk, *({**junk, "fingerprint": None, "type": None} for _ in range(600)), row(SARA)]
    go(url(box.server, "refresh"), step_up=False)
    data = page(boss, box.server)
    assert data["state"] == "known" and states(data) == {"sara": "on"}
    assert (len(data["other_keys"]), data["other_keys_more"], data["other_keys"][0]["type"]) == (500, 101, None)


def test_add_and_leave_take_their_locks_in_one_order(box, go):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    held = []

    def locks(call) -> list[str]:
        with CaptureQueriesContext(connection) as seen:
            call()
        held[:] = [one["sql"] for one in seen if "FOR " in one["sql"] and "UPDATE" in one["sql"]]
        names = [name for sql in held for name in ("fleet_accesskey", "fleet_server") if f'FROM "{name}"' in sql]
        return list(dict.fromkeys(names))

    sara = listed("sara", SARA)
    order = ["fleet_accesskey", "fleet_server"]
    assert locks(lambda: go(url(box.server, "add"), {"key_id": str(sara.pk)}, work=False)) == order
    assert locks(lambda: go(f"/api/server-access/{sara.pk}/remove-everywhere/", work=False)) == order
    # A job's foreign key takes a key-share lock on the person: it must not wait for those who change the list, or two
    # Owners who remove and leave at once wait for each other.
    assert held and all("FOR NO KEY UPDATE" in sql for sql in held if 'FROM "fleet_accesskey"' in sql)


@pytest.mark.parametrize("asked", ["leaves", "removed"])
def test_a_key_behind_hundreds_of_lines_by_hand_is_seen_and_its_removal_never_silent(boss, box, go, asked):
    sara = listed("sara", SARA)
    go(url(box.server, "add"), {"key_id": str(sara.pk)})
    junk = {**row(HAND, managed=False), "fingerprint": None, "type": None}
    box.rows = [row(HAND, managed=False), *(junk for _ in range(700)), row(SARA, managed=False)]
    go(url(box.server, "refresh"), step_up=False)
    data = page(boss, box.server)
    assert states(data) == {"sara": "on"} and data["people"][0]["can_remove"] is False
    assert data["other_keys_more"] == 201 and servers_of(boss, "sara") == ["box-one"]
    box.says = ("refused", "not_managed", 6)
    if asked == "leaves":
        leaves(go, sara)
    else:
        go(url(box.server, "remove"), {"fingerprint": sara.fingerprint})
        server_logins.tick()
    assert last(page(boss, box.server)) == ("remove", "failed", "not_managed")
    assert servers_of(boss, "sara") == ["box-one"]
    assert Alert.objects.get(kind="server.access_not_removed").resolved_at is None


def test_an_unclear_removal_is_not_done_while_the_key_stands_behind_many_lines(boss, box, go, queue):
    sara = listed("sara", SARA)
    go(url(box.server, "add"), {"key_id": str(sara.pk)})
    box.says = "lost before"
    go(url(box.server, "remove"), {"fingerprint": sara.fingerprint}, work=False)
    server_login_jobs.run(queue.waiting.pop(0))
    junk = {**row(HAND, managed=False), "fingerprint": None, "type": None}
    box.rows = [*(junk for _ in range(700)), row(SARA, managed=False)]
    queue.work()
    assert ServerLoginJob.objects.get(action="remove").state == J.UNCLEAR and servers_of(boss, "sara") == ["box-one"]


def test_removed_is_not_believed_while_the_answer_still_shows_the_key(boss, box, go):
    sara = listed("sara", SARA)
    box.rows = [row(SARA), row(SARA, managed=False)]  # twice: by the panel and by hand
    go(url(box.server, "refresh"), step_up=False)
    box.says = ("removed", None, 0)
    leaves(go, sara)
    assert last(page(boss, box.server)) == ("remove", "failed", "not_managed")
    assert Alert.objects.filter(kind="server.access_not_removed", resolved_at=None).exists()


def test_seen_on_a_server_in_service_does_not_count_once_it_is_archived(boss, box, go):
    sara = listed("sara", SARA)
    go(url(box.server, "add"), {"key_id": str(sara.pk)})
    box.says = transport.ConnectFailed("timeout")
    leaves(go, sara)
    user, _ = make_user("seen@example.test")
    seen = {"acknowledged_by": user, "acknowledged_at": timezone.now()}
    alerts = Alert.objects.filter(kind="server.access_not_removed", resolved_at=None)
    assert alerts.update(**seen) == 1
    Server.objects.filter(pk=box.server.pk).update(archived_at=timezone.now())
    server_logins.tick()
    assert alerts.count() == 1
    leaves(go, sara)  # again: now it says what an archived server needs, and seen means handled
    server_logins.tick()
    assert alerts.count() == 2 and alerts.filter(acknowledged_at=None).update(**seen) == 1
    server_logins.tick()
    assert alerts.count() == 0


def test_the_fullest_file_the_platform_reads_is_understood(boss, box, go):
    listed("sara", SARA)
    junk = {**row(HAND, managed=False), "fingerprint": None, "type": None}
    box.rows = [*(junk for _ in range(32_000)), row(SARA)]
    assert len(json.dumps(box.rows)) < actions.ACCESS_LINE_MAX
    go(url(box.server, "refresh"), step_up=False)
    data = page(boss, box.server)
    assert states(data) == {"sara": "on"} and data["other_keys_more"] == 31_500
    assert len(ServerLogins.objects.get().found) == 501


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
@pytest.mark.parametrize("pair", ["remove and leave", "add and leave", "an answer and leave"])
def test_two_at_once_never_wait_for_each_other(ssh_kek, monkeypatch, pair):
    """Two real connections, several times: a deadlock would end one of them with an error."""
    monkeypatch.setattr(server_logins, "_send", lambda pk: None)
    monkeypatch.setattr("accounts.services.require_step_up", lambda *args, **kwargs: None)
    owners = [make_user(f"owner{n}@example.test", owner=True)[0] for n in range(2)]
    requests = [as_request(user) for user in owners]
    server = ready_server(label="box-one")
    add_key(server)
    junk = [row(HAND, managed=False), row(SARA)]

    def first(entry, job):
        if pair == "remove and leave":
            server_logins.remove(owners[0], server, fingerprint=entry.fingerprint, request=requests[0])
        elif pair == "add and leave":
            try:
                server_logins.add(owners[0], server, entry_id=entry.pk, request=requests[0])
            except Exception as exc:
                if getattr(exc, "code", "") != "not_listed":  # the leave was first
                    raise
        else:
            line = {"step": "access", "action": "remove", "request_id": str(job.pk), "status": "unchanged",
                    "keys": junk, "reason": None, "exit_code": 0}  # fmt: skip
            server_logins.record(job.pk, transport.Outcome(0, [json.dumps(line)], False, 5))

    def leave(entry, job):
        server_logins.remove_everywhere(owners[1], entry.pk, request=requests[1])

    for _ in range(8):
        entry = listed("sara", SARA)
        access_keys.record_placements(server.pk, [entry.pk])
        job = None
        if pair == "an answer and leave":
            common = {"server": server, "client": server.client, "fingerprint": entry.fingerprint, "entry": entry}
            ServerLoginJob.objects.create(**common, action="remove", state="unclear", finished_at=timezone.now())
            job = ServerLoginJob.objects.create(**common, action="remove", state="running", requested_by=owners[0])
        barrier = Barrier(2)

        def run(call, entry=entry, job=job, barrier=barrier):
            try:
                barrier.wait(timeout=10)
                call(entry, job)
            finally:
                connection.close()

        with ThreadPoolExecutor(2) as pool:
            for done in [pool.submit(run, first), pool.submit(run, leave)]:
                done.result(timeout=30)
        entry.refresh_from_db()
        assert entry.removed_at is not None
        newest = ServerLoginJob.objects.order_by("-created_at").first()
        assert newest.action == "remove"
