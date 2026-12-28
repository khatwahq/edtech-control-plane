"""The inbox (``notifications.inbox``): one person's unread, read and done over the alerts they may see now. What
their permissions change, what an escalation, a clearing and a new raise do, new colleagues, marks made twice, late or
at once, the counts, the paging and the number of queries. Neutral names only."""

from __future__ import annotations

import threading
import uuid
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from accounts.models import StaffUser
from audit import services as audit
from audit.models import AuditEvent
from notifications import inbox, services
from notifications.models import OWNERS, Alert, InboxState
from tests.fleet.conftest import make_client, make_server
from tests.rbac.conftest import give, make_role

from .conftest import sign_in

pytestmark = pytest.mark.django_db
INBOX, COUNT = "/api/inbox/", "/api/inbox/count/"
RACE = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _open(kind="health.down", severity="warning", dedupe=None, audience="", **subject):
    subject = subject or {"subject_type": "panel"}
    return services.open_alert(
        kind, severity, text="An example condition.", dedupe=dedupe or f"{kind}:x", audience=audience, **subject
    )


@pytest.fixture
def reader(db, clock):
    return sign_in(clock, "reader@example.test", {"alerts.view": "all"})


@pytest.fixture
def other(db, clock):
    return sign_in(clock, "other@example.test", {"alerts.view": "all"})


def item(actor, alert) -> dict:
    response = actor.get(f"{INBOX}{alert.pk}/")
    assert response.status_code == 200, response.content
    return response.json()


def ids(actor, query: str = "") -> list[str]:
    return [row["id"] for row in actor.get(f"{INBOX}{query}").json()["results"]]


def unread(actor) -> int:
    return actor.get(COUNT).json()["unread"]


def mark(actor, alert, what: str, revision: int = 1):
    return actor.send("post", f"{INBOX}{alert.pk}/{what}/", {"revision": revision})


def shown(actor, query: str = "") -> list[dict]:
    """What a screen sends back for "mark all": the items its list showed."""
    return [{"id": row["id"], "revision": row["revision"]} for row in actor.get(f"{INBOX}{query}").json()["results"]]


def read_all(actor, items: list[dict]) -> dict:
    response = actor.send("post", f"{INBOX}read-all/", {"items": items})
    assert response.status_code == 200, response.content
    return response.json()


# --- the state of an item -------------------------------------------------------------------------------------------


def test_read_done_and_restore_are_one_persons_and_never_touch_the_alert(reader, other):
    alert = _open()
    before = Alert.objects.values().get()
    events = AuditEvent.objects.count()
    assert item(reader, alert)["state"] == "unread" and unread(reader) == 1

    answer = mark(reader, alert, "read")
    assert answer.status_code == 200 and answer.json()["state"] == "read" and answer.json()["read_at"]
    assert unread(reader) == 0 and ids(reader) == [str(alert.pk)] and ids(reader, "?state=read") == [str(alert.pk)]

    done = mark(reader, alert, "done").json()
    assert done["state"] == "done" and done["done_at"]
    assert ids(reader) == [] and ids(reader, "?state=done") == [str(alert.pk)]

    back = mark(reader, alert, "restore").json()
    assert back["state"] == "read" and back["done_at"] is None and ids(reader) == [str(alert.pk)]

    assert item(other, alert)["state"] == "unread" and unread(other) == 1
    assert Alert.objects.values().get() == before
    assert AuditEvent.objects.count() == events


def test_done_reads_the_item_too_and_a_mark_repeated_changes_nothing(reader):
    alert = _open()
    assert mark(reader, alert, "done").json()["read_at"]
    first = InboxState.objects.values().get()
    assert mark(reader, alert, "done").status_code == 200
    assert mark(reader, alert, "read").json()["state"] == "done"  # reading what was put away does not bring it back
    assert InboxState.objects.values().get() == first


def test_restoring_an_item_never_put_away_writes_nothing(reader):
    alert = _open()
    assert mark(reader, alert, "restore").json()["state"] == "unread"
    assert InboxState.objects.count() == 0


def test_an_acknowledgement_changes_nobodys_inbox(reader, clock):
    acker = sign_in(clock, "acker@example.test", {"alerts.ack": "all"})
    alert = _open()
    mark(reader, alert, "read")
    path = f"/api/alerts/{alert.pk}/acknowledge/"
    assert acker.send("post", path, {"version": alert.version}).status_code == 200
    assert item(reader, alert)["state"] == "read" and item(reader, alert)["acknowledged_at"]
    assert item(acker, alert)["state"] == "unread"  # not even the one who acknowledged


# --- when the alert changes -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("what", ["read", "done"])
def test_an_escalated_alert_is_unread_again_and_the_same_condition_seen_again_is_not(reader, what):
    alert = _open()
    mark(reader, alert, what)
    _open()  # the same condition, seen again
    assert item(reader, alert)["state"] == what and unread(reader) == 0
    _open(severity="critical")
    again = item(reader, alert)
    assert (again["state"], again["revision"], again["read_at"], again["done_at"]) == ("unread", 2, None, None)
    assert unread(reader) == 1 and ids(reader) == [str(alert.pk)]
    assert mark(reader, alert, "read", 2).json()["state"] == "read"  # over the old mark, whatever it was
    assert InboxState.objects.get().done_at is None


def test_a_cleared_alert_leaves_the_list_and_the_count_and_comes_back_as_a_new_item(reader):
    first = _open()
    services.resolve_alert(first.dedupe)
    assert unread(reader) == 0 and ids(reader) == [] and ids(reader, "?state=unread") == []
    assert ids(reader, "?state=cleared") == [str(first.pk)]
    gone = item(reader, first)
    assert gone["state"] == "read" and gone["cleared_at"] and gone["read_at"] is None
    second = _open()
    assert second.pk != first.pk and unread(reader) == 1 and ids(reader) == [str(second.pk)]


def test_the_newest_raise_comes_first(reader):
    old, new = _open("tls.expiry"), _open("health.down")
    assert ids(reader) == [str(new.pk), str(old.pk)]
    _open("tls.expiry", "critical")
    assert ids(reader) == [str(old.pk), str(new.pk)]


# --- permissions ----------------------------------------------------------------------------------------------------


def test_a_permission_taken_away_hides_the_items_at_once_and_given_back_they_return_as_they_were(clock):
    actor = sign_in(clock, "both@example.test", {"alerts.view": "all", "finance.view": "all"})
    plain, money = _open(), _open("finance.report_missing", audience="finance.view")
    mark(actor, money, "read")
    assert set(ids(actor)) == {str(plain.pk), str(money.pk)}

    actor.role.grants.filter(permission="alerts.view").delete()
    assert ids(actor) == [str(money.pk)] and unread(actor) == 0
    assert actor.get(COUNT).json()["tabs"]["all"] == {"total": 1, "unread": 0}
    assert actor.get(f"{INBOX}{plain.pk}/").status_code == 404
    assert mark(actor, plain, "read").status_code == 404
    assert read_all(actor, [{"id": str(plain.pk), "revision": 1}])["marked"] == 0  # not theirs to see now

    actor.role.grants.filter(permission="finance.view").delete()
    assert ids(actor) == [] and unread(actor) == 0

    give(actor.user, make_role({"alerts.view": "all", "finance.view": "all"}))
    assert item(actor, money)["state"] == "read" and item(actor, plain)["state"] == "unread"  # never marked unseen


def test_the_list_is_exactly_the_alerts_page_for_every_kind_of_reader(clock):
    _open(), _open("finance.report_missing", audience="finance.view")
    _open("finance.vendor_due", audience="finance.expenses.view")
    _open("finance.suspension_proposal", audience=OWNERS)
    _open("finance.invoice_corrected", audience="finance.manage")
    held = (None, "alerts.view", "alerts.ack", "finance.view", "finance.manage", "finance.expenses.view")
    held += ("finance.expenses.manage",)
    for n, key in enumerate(held):
        cache.clear()  # the sign-in throttle: several people from one address
        actor = sign_in(clock, f"p{n}@example.test", {key: "all"} if key else None, owner=key is None)
        seen = 1 if key else 5
        shown = {row["id"] for row in actor.get("/api/alerts/?state=active").json()["results"]}
        assert set(ids(actor)) == shown and len(shown) == seen
        assert actor.get(COUNT).json()["tabs"]["all"]["total"] == seen


def test_without_any_permission_the_inbox_is_empty_and_without_a_session_closed(clock, client):
    _open()
    nobody = sign_in(clock, "nobody@example.test", {"clients.view": "all"})
    assert ids(nobody) == [] and unread(nobody) == 0
    for path in (INBOX, COUNT):
        assert client.get(path).status_code == 401


# --- new colleagues -------------------------------------------------------------------------------------------------


def test_a_new_colleague_starts_at_zero_still_finds_what_is_open_and_hears_of_what_comes_next(clock):
    for n in range(3):
        _open(dedupe=f"old-{n}")
    services.resolve_alert("old-0")
    new = sign_in(clock, "new@example.test", {"alerts.view": "all"})  # activated now
    assert unread(new) == 0
    assert len(ids(new)) == 2 and {row["state"] for row in new.get(INBOX).json()["results"]} == {"read"}
    assert InboxState.objects.count() == 0
    fresh = _open(dedupe="fresh")
    assert unread(new) == 1 and ids(new, "?state=unread") == [str(fresh.pk)]
    _open(dedupe="old-1", severity="critical")  # an old one that gets worse is news
    assert unread(new) == 2


# --- marks made late or at once -------------------------------------------------------------------------------------


@pytest.mark.parametrize("what", ["read", "done", "restore"])
def test_a_mark_names_the_revision_it_was_made_on(reader, what):
    alert = _open()
    _open(severity="critical")  # after the person's list was read
    stale = mark(reader, alert, what, 1)
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"
    assert stale.json()["revision"] == 2 and stale.json()["current"]["severity"] == "critical"
    missing = reader.send("post", f"{INBOX}{alert.pk}/{what}/", {})
    assert missing.status_code == 428 and missing.json()["code"] == "version_required"
    assert unread(reader) == 1 and InboxState.objects.count() == 0


def test_mark_all_reads_what_the_list_showed_of_one_tab_or_all(reader, other):
    site, money = _open(), _open("renewal.due")
    put_away = _open("tls.names")
    mark(reader, put_away, "done")
    tab, everything = shown(reader, "?category=money"), shown(reader)
    late = _open("clock.skew")  # came after the list was read
    body = read_all(reader, tab)
    assert body["marked"] == 1 and body["unread"] == 2 and item(reader, money)["state"] == "read"
    body = read_all(reader, everything)
    assert body["marked"] == 1 and body["unread"] == 1
    assert [item(reader, alert)["state"] for alert in (site, late, put_away)] == ["read", "unread", "done"]
    assert read_all(reader, everything)["marked"] == 0 == read_all(reader, [])["marked"]
    assert unread(other) == 4


def test_mark_all_leaves_an_item_that_escalated_after_the_list_was_read(reader):
    alert = _open()
    seen = shown(reader)
    _open(severity="critical")
    assert read_all(reader, seen)["marked"] == 0 and item(reader, alert)["state"] == "unread"


@RACE
def test_mark_all_never_marks_an_alert_whose_transaction_commits_after_the_list_was_read(clock):
    """Both are stamped before the list is read, a new alert and an escalation, and neither is in it."""
    reader = sign_in(clock, "late@example.test", {"alerts.view": "all"})
    known = _open(dedupe="known")
    wrote, go, failures = threading.Event(), threading.Event(), []

    def sweep():
        try:
            with transaction.atomic(), audit.batch():
                _open("deploy.failed", dedupe="late", severity="critical")
                _open(dedupe="known", severity="critical")
                wrote.set()
                go.wait(20)
        except Exception as exc:
            failures.append(exc)
        finally:
            connection.close()

    worker = threading.Thread(target=sweep)
    worker.start()
    try:
        assert wrote.wait(20), failures
        seen = shown(reader)
    finally:
        go.set()
        worker.join(timeout=30)
    assert failures == [] and not worker.is_alive()
    assert seen == [{"id": str(known.pk), "revision": 1}]
    assert read_all(reader, seen)["marked"] == 0 and unread(reader) == 2


def test_mark_all_marks_an_escalated_item_again(reader):
    alert = _open()
    mark(reader, alert, "done")
    _open(severity="critical")
    assert read_all(reader, shown(reader))["marked"] == 1
    row = InboxState.objects.get()
    assert (row.revision, row.done_at) == (2, None) and item(reader, alert)["state"] == "read"


def test_a_mark_that_arrives_behind_a_later_one_never_takes_it_back(reader):
    alert = _open()
    _open(severity="critical")
    mark(reader, alert, "done", 2)
    inbox._mark(reader.user, {alert.pk: 1}, timezone.now())  # a request that read revision 1 and was slow
    row = InboxState.objects.get()
    assert row.revision == 2 and row.done_at is not None


def test_bad_input_is_refused(reader):
    alert = _open()
    for query in ("?state=gone", "?category=other"):
        assert reader.get(f"{INBOX}{query}").status_code == 400
    one = {"id": str(alert.pk), "revision": 1}
    for body in (
        {},
        {"items": [{"id": "x", "revision": 1}]},
        {"items": [{"id": str(alert.pk)}]},
        {"items": [one] * 201},
    ):
        assert reader.send("post", f"{INBOX}read-all/", body).status_code == 400
    assert reader.send("post", f"{INBOX}{alert.pk}/read/", {"revision": 1, "user": "x"}).status_code == 400
    assert reader.send("delete", f"{INBOX}{alert.pk}/").status_code == 405
    assert mark(reader, Alert(pk=uuid.uuid4()), "read").status_code == 404


@RACE
def test_marks_made_at_once_leave_one_row_and_lose_nothing(clock):
    alerts = [_open(dedupe=f"a-{n}") for n in range(6)]
    user = StaffUser.objects.create(
        email="twice@example.test", name="Twice", activated_at=timezone.now() - timedelta(days=1)
    )
    give(user, make_role({"alerts.view": "all"}))
    barrier, failures = threading.Barrier(8, timeout=20), []

    def run(call):
        try:
            barrier.wait()
            call()
        except Exception as exc:
            failures.append(exc)
        finally:
            connection.close()

    def all_read():
        inbox.mark_all_read(user, [(alert.pk, 1) for alert in alerts])

    def put_away(alert):
        inbox.mark_done(user, alert.pk, revision=1)

    calls = [all_read] * 4 + [lambda: put_away(alerts[0])] * 2 + [lambda: put_away(alerts[5])] * 2
    workers = [threading.Thread(target=run, args=(call,)) for call in calls]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=30)
    assert failures == [] and not any(worker.is_alive() for worker in workers)
    done = set(InboxState.objects.filter(done_at__isnull=False).values_list("alert_id", flat=True))
    assert InboxState.objects.count() == 6 and done == {alerts[0].pk, alerts[5].pk}
    assert inbox.counts(user)["unread"] == 0


# --- counts, tabs, paging, queries ----------------------------------------------------------------------------------


def test_the_tabs_count_the_list_they_open(reader):
    for kind in ("health.down", "tls.expiry", "renewal.due", "clock.skew", "example.removed_kind"):
        _open(kind)
    mark(reader, Alert.objects.get(kind="tls.expiry"), "read")
    mark(reader, Alert.objects.get(kind="clock.skew"), "done")
    body = reader.get(COUNT).json()
    assert body == {
        "unread": 3,
        "tabs": {
            "all": {"total": 4, "unread": 3},
            "needs_action": {"total": 2, "unread": 1},
            "money": {"total": 1, "unread": 1},
            "platform": {"total": 1, "unread": 1},  # a kind the table does not know
        },
    }
    for name in ("needs_action", "money", "platform"):
        page = reader.get(f"{INBOX}?category={name}").json()
        assert page["count"] == body["tabs"][name]["total"]
        assert {row["category"] for row in page["results"]} == {name}


def test_the_list_is_paged(reader):
    for n in range(5):
        _open(dedupe=f"a-{n}")
    first, last = (reader.get(f"{INBOX}?page_size=2&page={n}").json() for n in (1, 3))
    assert (first["count"], len(first["results"]), len(last["results"])) == (5, 2, 1) and first["next"]


def _queries(actor, path: str) -> int:
    with CaptureQueriesContext(connection) as captured:
        assert actor.get(path).status_code == 200
    return len(captured)


def test_the_number_of_queries_does_not_grow_with_the_items(clock):
    actor = sign_in(clock, "many@example.test", {"alerts.view": "all", "servers.view": "all"})

    def add(n):
        server, client = make_server(client=make_client()), make_client()
        _open("clock.skew", dedupe=f"s-{n}", subject_type="server", subject_id=server.pk)
        _open("features.hold", dedupe=f"c-{n}", subject_type="client", subject_id=client.pk)

    paths = (INBOX, COUNT, "/api/alerts/")
    add(0)
    for path in paths:
        actor.get(path)  # the session's own bookkeeping
    few = [_queries(actor, path) for path in paths]
    for n in range(1, 8):
        add(n)
    assert [_queries(actor, path) for path in paths] == few
    with CaptureQueriesContext(connection) as captured:
        inbox.counts(actor.user)
    assert sum("notifications_" in query["sql"] for query in captured) == 1 and len(captured) <= 6
