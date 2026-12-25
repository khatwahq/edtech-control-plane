"""News in the inbox (``services.tell``): a piece of work finished well. An item to read, never a problem: nothing that
reads open alerts sees it, nothing is sent, it is written once, and failing to write it harms nothing."""

from __future__ import annotations

import threading
import uuid
from datetime import timedelta

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from audit.models import AuditEvent
from monitoring import status
from notifications import inbox, services
from notifications.models import Alert, Notification
from tests.fleet.conftest import make_client, make_server

from .conftest import sign_in

pytestmark = pytest.mark.django_db
INBOX, COUNT = "/api/inbox/", "/api/inbox/count/"


def news(name="one", **more):
    subject = more or {"subject_type": "panel"}
    return services.tell("deploy.succeeded", text="Example work is done.", dedupe=f"deploy.succeeded:{name}", **subject)


@pytest.fixture
def reader(db, clock):
    return sign_in(clock, "reader@example.test", {"alerts.view": "all", "alerts.ack": "all"})


def ids(actor, query="") -> list[str]:
    return [row["id"] for row in actor.get(f"{INBOX}{query}").json()["results"]]


def test_it_is_an_unread_item_until_the_person_reads_it_and_puts_it_away(reader):
    row = news()
    item = reader.get(f"{INBOX}{row.pk}/").json()
    assert (item["source"], item["category"], item["severity"]) == ("message", "platform", "info")
    assert (item["state"], item["cleared_at"], item["text"]) == ("unread", None, "Example work is done.")
    assert ids(reader) == ids(reader, "?state=unread") == [str(row.pk)] and ids(reader, "?state=cleared") == []
    counts = reader.get(COUNT).json()
    assert counts["unread"] == 1 and counts["tabs"]["needs_action"] == {"total": 0, "unread": 0}
    for mark, state in (("read", "read"), ("done", "done"), ("restore", "read")):
        answer = reader.send("post", f"{INBOX}{row.pk}/{mark}/", {"revision": 1})
        assert answer.status_code == 200 and answer.json()["state"] == state
    assert ids(reader, "?state=read") == [str(row.pk)] and reader.get(COUNT).json()["unread"] == 0


def test_an_alert_still_says_it_is_one(reader):
    alert = services.open_alert("health.down", "critical", subject_type="panel", text="An example condition.")
    assert reader.get(f"{INBOX}{alert.pk}/").json()["source"] == "alert"


def test_read_all_takes_it_too(reader):
    row = news()
    answer = reader.send("post", f"{INBOX}read-all/", {"items": [{"id": str(row.pk), "revision": 1}]})
    assert answer.json()["marked"] == 1 and answer.json()["unread"] == 0


def test_it_leaves_the_list_by_itself_after_a_while(reader):
    row = news()
    old = timezone.now() - inbox.NEWS_KEPT - timedelta(minutes=1)
    Alert.objects.filter(pk=row.pk).update(opened_at=old, resolved_at=old)  # guard: unscoped-ok: test
    assert ids(reader) == ids(reader, "?state=unread") == [] and reader.get(COUNT).json()["unread"] == 0
    assert ids(reader, "?state=cleared") == [str(row.pk)]
    assert reader.get(f"{INBOX}{row.pk}/").json()["cleared_at"] is not None


def test_no_reader_of_problems_sees_it_and_nothing_is_sent(reader):
    client = make_client()
    server = make_server(client=client)
    row = news(subject_type="server", subject_id=server.pk)
    today = services.today_alerts(reader.user, {"alerts.view": "all"}, 10)
    assert today["count"] == 0 and today["results"] == []
    assert status.open_alerts([server.pk]) == []
    for query in ("", "?state=active", "?state=open", "?state=resolved"):
        assert reader.get(f"/api/alerts/{query}").json()["count"] == 0
    assert reader.get(f"/api/alerts/{row.pk}/").status_code == 404
    assert reader.send("post", f"/api/alerts/{row.pk}/acknowledge/", {"version": 1}).status_code == 404
    assert Notification.objects.count() == 0


def test_only_those_who_may_read_alerts_see_it(clock):
    row = news()
    outsider = sign_in(clock, "outsider@example.test", {"servers.view": "all", "deploy.uat": "all"})
    assert ids(outsider) == [] and outsider.get(f"{INBOX}{row.pk}/").status_code == 404


def test_once_for_good_and_audited_once():
    assert news() is not None
    assert news() is None
    assert news("two") is not None
    assert services.told(["deploy.succeeded:one", "deploy.succeeded:three"]) == {"deploy.succeeded:one"}
    events = AuditEvent.objects.filter(action="notification.told").order_by("seq")
    assert [event.details for event in events] == [{"kind": "deploy.succeeded", "subject_type": "panel"}] * 2


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_two_at_the_same_moment_write_one():
    start, answers = threading.Barrier(2), []

    def work():
        try:
            start.wait()
            answers.append(news())
        finally:
            connection.close()

    threads = [threading.Thread(target=work) for _ in range(2)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert sorted(answer is None for answer in answers) == [False, True]
    assert Alert.objects.filter(message=True).count() == 1  # guard: unscoped-ok: test


@pytest.mark.parametrize("breakage", ["bad_kind", "database"])
def test_a_message_that_cannot_be_written_leaves_the_work_standing(monkeypatch, breakage):
    if breakage == "database":  # a statement the database refuses, inside the caller's transaction

        def refuse(*args, **kwargs):
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1/0")

        monkeypatch.setattr(services.audit, "record", refuse)
    with transaction.atomic():
        client = make_client()
        kind = "no-kind" if breakage == "bad_kind" else "deploy.succeeded"
        assert services.tell(kind, subject_type="panel", text="Example.", dedupe="x") is None
    assert type(client).objects.filter(pk=client.pk).exists()  # guard: unscoped-ok: test
    assert not Alert.objects.exists()  # guard: unscoped-ok: test


@pytest.mark.parametrize("change", [{"severity": "warning"}, {"resolved_at": None}])
def test_the_database_refuses_a_message_that_looks_like_a_problem(change):
    row = news()
    with pytest.raises(IntegrityError), transaction.atomic():
        Alert.objects.filter(pk=row.pk).update(**change)  # guard: unscoped-ok: test


def test_the_release_before_can_still_open_an_alert():
    """After a rollback the old code inserts without the new column."""
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO notifications_alert (id, created_at, updated_at, kind, severity, subject_type, dedupe, text,"
            " audience, link, opened_at, last_seen_at, times_seen, version, revision)"
            " VALUES (%s, now(), now(), 'health.down', 'info', 'panel', 'raw', 'Example.', '', '', now(), now(), 1,"
            " 1, 1)",
            [uuid.uuid4()],
        )
    assert Alert.objects.get(dedupe="raw").message is False  # guard: unscoped-ok: test
