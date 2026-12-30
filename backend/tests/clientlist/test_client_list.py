"""``GET /api/clients/summary/`` and ``/api/clients/counts/``: the clients list's joined fields and its tab counts. Each
field follows its own permission, a filter never tells what a field hides, and rows, filters and counts agree."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from accounts.models import StaffUser
from features.models import ChosenPackage, Package
from finance.models import CommissionTerms, Contract, ContractVersion
from finance.server_costs import cairo_today
from fleet.eligibility import update_eligibility
from fleet.models import Client, Server
from monitoring.models import ServerHealth
from notifications.models import Alert, Subject
from tests.finance.noise import without_random_values

from .conftest import make_client, make_release, make_server, sign_in

pytestmark = pytest.mark.django_db

SUMMARY, COUNTS, LIST = "/api/clients/summary/", "/api/clients/counts/", "/api/clients/"
FIELDS = ("health", "version_running", "share", "package")
EVERYTHING = {
    "clients.view": "all",
    "servers.view": "all",
    "finance.view": "all",
    "clients.business_metrics": "all",
    "features.manage": "all",
}
HIDDEN = {"hidden": True}


@pytest.fixture
def reader(clock):
    return sign_in(clock, "list.reader@example.test", EVERYTHING)


def without(clock, *keys):
    held = {key: scope for key, scope in EVERYTHING.items() if key not in keys}
    return sign_in(clock, "list.narrow@example.test", held)


def watched(client, *, state="ok", version=None, **server) -> Server:
    now = timezone.now()
    row = make_server(client=client, **{"status": Server.Status.READY, **server})
    current = {"detail": {"release": {"version": version}}} if version else {}
    ServerHealth.objects.create(server=row, state=state, last_probe_at=now, last_report_at=now, current=current)
    return row


def staff() -> StaffUser:
    return StaffUser.objects.get_or_create(email="terms.writer@example.test", defaults={"name": "Writer"})[0]


def contract(client, *, starts_on=date(2026, 1, 1), ends_on=None, **terms) -> Contract:
    writer = staff()
    ended = {"ends_on": ends_on, "ended_at": timezone.now()} if ends_on else {}
    row = Contract.objects.create(client=client, number=f"C-{starts_on}", created_by=writer, **ended)
    add_terms(row, 1, starts_on, **terms)
    return row


def add_terms(row, number, starts_on, **terms):
    writer = staff()
    version = ContractVersion.objects.create(
        contract=row, version=number, starts_on=starts_on, plan="Standard", currency="XXX", billing_period="month",
        created_by=writer,
    )  # fmt: skip
    if terms:
        fields = {"base": "paid_orders", "currency": "XXX", "created_by": writer, **terms}
        CommissionTerms.objects.create(contract_version=version, **fields)


def choose(client, package=None, version=1, features=("core",)):
    ChosenPackage.objects.create(
        client=client, package=package, package_version=version if package else None, features=list(features),
        reason="A reason.", chosen_by=staff(), chosen_at=timezone.now(),
    )  # fmt: skip


def rows(actor, query="") -> list[dict]:
    response = actor.get(SUMMARY + query)
    assert response.status_code == 200, response.content
    return response.json()["results"]


def slugs(actor, query="", path=SUMMARY) -> list[str]:
    response = actor.get(path + query)
    assert response.status_code == 200, response.content
    return [row["slug"] for row in response.json()["results"]]


def full(client):
    """A client with something to show, or to hide, in every field."""
    watched(client, state="down", version="v1.3.1")
    contract(client, model="percent", rate_bp=777)
    choose(client, Package.objects.create(name=f"Package of {client.slug}", features=["core"]))


# --- the fields ------------------------------------------------------------------------------------------------------


def test_a_row_is_the_list_row_with_the_four_fields(reader):
    client = make_client()
    full(client)
    row = rows(reader)[0]
    assert row["health"] == {"hidden": False, "status": "down"}
    assert row["version_running"] == {
        "hidden": False, "running": "v1.3.1", "source": "reported", "versions": ["v1.3.1"],
    }  # fmt: skip
    assert row["share"] == {"hidden": False, "model": "percent", "rate_bp": 777, "rates_bp": [777]}
    package = row["package"]
    assert package.pop("package")["name"] == f"Package of {client.slug}"
    assert package == {"hidden": False, "custom": False, "outdated": False, "matches_package": True}
    assert {key: value for key, value in row.items() if key not in FIELDS} == reader.get(LIST).json()["results"][0]


def test_a_client_with_nothing_yet_is_empty_not_hidden(reader):
    make_client()
    row = rows(reader)[0]
    assert row["health"] == {"hidden": False, "status": None}
    assert row["version_running"] == {"hidden": False, "running": None, "source": None, "versions": []}
    assert row["share"] == {"hidden": False, "model": None, "rate_bp": None, "rates_bp": []}
    assert row["package"] == {
        "hidden": False, "package": None, "custom": False, "outdated": False, "matches_package": False,
    }  # fmt: skip


def test_the_health_is_the_client_pages_own_answer(reader):
    now = timezone.now()
    clients = {name: make_client(slug=name) for name in ("ok", "down", "alerted", "stale", "maintained", "two", "bare")}
    watched(clients["ok"])
    watched(clients["down"], state="down")
    alerted = watched(clients["alerted"])
    Alert.objects.create(
        kind="tls.expiry", severity="warning", subject_type=Subject.SERVER, subject_id=alerted.pk, dedupe="t", text="T"
    )
    stale = watched(clients["stale"])
    ServerHealth.objects.filter(server=stale).update(last_probe_at=now - timedelta(minutes=10))
    watched(clients["maintained"], status=Server.Status.MAINTENANCE)
    watched(clients["two"])
    watched(clients["two"], state="degraded")
    watched(clients["bare"], state="down", status=Server.Status.DECOMMISSIONED)
    shown = {row["slug"]: row["health"]["status"] for row in rows(reader)}
    assert shown == {
        "ok": "healthy", "down": "down", "alerted": "warn", "stale": "unknown", "maintained": "maintenance",
        "two": "warn", "bare": None,
    }  # fmt: skip
    for slug, client in clients.items():
        assert reader.get(f"/api/clients/{client.pk}/health/").json()["status"] == shown[slug]


def test_the_version_is_what_the_servers_run(reader):
    recorded = {"installed_release": make_release("v1.2.9"), "installed_recorded_at": timezone.now()}
    reported, noted, mixed, same = (make_client(slug=name) for name in ("reported", "noted", "mixed", "same"))
    watched(reported, version="v1.3.1", **recorded)  # the server's own word before the record
    watched(noted, **recorded)
    watched(mixed, version="v1.3.1")
    watched(mixed, version="v1.3.0")
    watched(same, version="v1.2.9")
    watched(same, **recorded)
    found = {row["slug"]: row["version_running"] for row in rows(reader)}
    assert (found["reported"]["running"], found["reported"]["source"]) == ("v1.3.1", "reported")
    assert (found["noted"]["running"], found["noted"]["source"]) == ("v1.2.9", "recorded")
    assert found["mixed"] == {"hidden": False, "running": None, "source": None, "versions": ["v1.3.0", "v1.3.1"]}
    assert (found["same"]["running"], found["same"]["source"]) == ("v1.2.9", "recorded")


def test_the_share_is_the_rate_of_the_terms_in_force_today(reader):
    today = cairo_today()
    names = ("changed", "ended", "future", "bands", "flat", "unset", "renewed", "one-rate")
    clients = {name: make_client(slug=name) for name in names}
    changed = contract(clients["changed"], model="percent", rate_bp=500)
    add_terms(changed, 2, today, model="hybrid", rate_bp=600, minimum_minor=1000)
    add_terms(changed, 3, today + timedelta(days=1), model="percent", rate_bp=700)
    contract(clients["ended"], ends_on=today - timedelta(days=1), model="percent", rate_bp=500)
    contract(clients["future"], starts_on=today + timedelta(days=1), model="percent", rate_bp=500)
    bands = [{"from_students": 1, "rate_bp": 900}, {"from_students": 100, "rate_bp": None}]
    contract(clients["bands"], model="student_band", rate_bp=400, bands=bands)
    contract(clients["flat"], model="flat", minimum_minor=5000)
    contract(clients["unset"], model="percent")
    contract(clients["renewed"], model="percent", rate_bp=100)
    contract(clients["renewed"], starts_on=date(2026, 2, 1), model="percent", rate_bp=200)
    contract(clients["one-rate"], model="student_band", bands=[{"from_students": 1, "rate_bp": 300}])
    found = {
        row["slug"]: (row["share"]["model"], row["share"]["rate_bp"], row["share"]["rates_bp"]) for row in rows(reader)
    }
    assert found == {
        "changed": ("hybrid", 600, [600]),
        "ended": (None, None, []),
        "future": (None, None, []),
        "bands": ("student_band", None, [400, 900]),
        "flat": ("flat", None, []),
        "unset": ("percent", None, []),
        "renewed": ("percent", 200, [200]),
        "one-rate": ("student_band", 300, [300]),
    }


def test_the_package_says_custom_and_outdated(reader):
    package = Package.objects.create(name="Growth", features=["core", "quizzes"], version=2)
    old, custom = make_client(slug="old"), make_client(slug="custom")
    choose(old, package, version=1)
    choose(custom)
    found = {row["slug"]: row["package"] for row in rows(reader)}
    assert found["old"]["package"] == {"id": str(package.pk), "name": "Growth"}
    assert found["old"]["outdated"] and not found["old"]["matches_package"]
    assert found["custom"]["package"] is None and found["custom"]["custom"]


# --- permissions -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("missing", "hidden"),
    [
        ("servers.view", {"health", "version_running"}),
        ("clients.business_metrics", {"share"}),
        ("finance.view", {"share"}),  # the contract is a finance reader's
        ("features.manage", {"package"}),
    ],
)
def test_a_missing_permission_hides_its_fields_only(clock, missing, hidden):
    full(make_client())
    row = rows(without(clock, missing))[0]
    assert {name for name in FIELDS if row[name] == HIDDEN} == hidden
    assert all(row[name]["hidden"] is False for name in set(FIELDS) - hidden)


def test_a_plain_client_reader_gets_the_list_with_everything_hidden(clock):
    client = make_client()
    full(client)
    response = sign_in(clock, "list.plain@example.test", {"clients.view": "all"}).get(SUMMARY)
    assert response.status_code == 200
    assert all(response.json()["results"][0][name] == HIDDEN for name in FIELDS)
    text = without_random_values(response.content.decode())  # a timestamp's microseconds may hold any digits
    for leaked in ("v1.3.1", "777", f"Package of {client.slug}"):
        assert leaked not in text


@pytest.mark.parametrize("path", [SUMMARY, COUNTS])
@pytest.mark.parametrize("value", ["down", "none", "nonsense"])
def test_the_health_filter_is_refused_without_a_server_reader(clock, path, value):
    full(make_client())
    response = without(clock, "servers.view").get(f"{path}?health={value}")
    assert response.status_code == 403 and response.json()["code"] == "permission_denied"


@pytest.mark.parametrize("path", [SUMMARY, COUNTS])
def test_both_need_a_client_reader_and_only_read(clock, client, path):
    assert client.get(path).status_code in (401, 403)
    assert without(clock, "clients.view").get(path).status_code == 403
    manager = sign_in(clock, "list.manager@example.test", {"clients.manage": "all"})
    assert manager.get(path).status_code == 200
    for method in ("post", "put", "patch", "delete"):
        assert manager.send(method, path, {}).status_code == 405


# --- filters, counts and paging --------------------------------------------------------------------------------------


@pytest.fixture
def fleet():
    today = timezone.localdate()
    ended = {"support_until": today - timedelta(days=1)}
    clients = {
        "a-uat": make_client(slug="a-uat"),
        "b-live": make_client(slug="b-live", stage="live", support_policy="continue", **ended),
        "c-live-blocked": make_client(slug="c-live-blocked", stage="live", **ended),
        "d-stopped": make_client(slug="d-stopped", stage="live", status="suspended"),
        "e-archived": make_client(slug="e-archived", status="archived"),
        "f-internal": make_client(slug="f-internal", kind="internal", support_until=today),
    }
    for slug, state in (("a-uat", "ok"), ("b-live", "down"), ("c-live-blocked", "degraded"), ("e-archived", "down")):
        watched(clients[slug], state=state)
    return clients


def test_the_counts(reader, fleet):
    assert reader.get(COUNTS).json() == {"all": 5, "uat": 2, "live": 2, "stopped": 1, "archived": 1}


@pytest.mark.parametrize(
    "query",
    ["", "health=down", "health=warn,healthy", "health=none", "health=down,none", "health=maintenance",
     "updates_blocked=true", "updates_blocked=false", "kind=internal", "support_policy=continue", "search=live",
     "health=down&updates_blocked=false&search=b-", "health="],
)  # fmt: skip
def test_the_counts_agree_with_the_rows_of_every_tab(reader, fleet, query):
    tabs = {
        "all": "", "uat": "status=active&stage=uat", "live": "status=active&stage=live", "stopped": "status=suspended",
        "archived": "status=archived",
    }  # fmt: skip
    counted = reader.get(f"{COUNTS}?{query}").json()
    assert counted == {tab: reader.get(f"{SUMMARY}?{query}&{of}").json()["count"] for tab, of in tabs.items()}
    assert counted["all"] == counted["uat"] + counted["live"] + counted["stopped"]


@pytest.mark.parametrize("status", ["healthy", "warn", "down", "none"])
def test_the_health_filter_returns_the_rows_that_show_it(reader, fleet, status):
    wanted = None if status == "none" else status
    shown = [row["slug"] for row in rows(reader, "?include_archived=true") if row["health"]["status"] == wanted]
    assert shown and slugs(reader, f"?include_archived=true&health={status}") == shown


def test_updates_blocked_is_the_eligibility_rule_in_every_case(reader):
    today = timezone.localdate()
    for status in Client.Status.values:
        for policy in Client.SupportPolicy.values:
            for until in (None, today - timedelta(days=1), today, today + timedelta(days=1)):
                make_client(status=status, support_policy=policy, support_until=until)
    for path in (LIST, SUMMARY):
        for blocked in (True, False):
            query = f"?include_archived=true&page_size=200&updates_blocked={str(blocked).lower()}"
            expected = {
                client.slug
                for client in Client.objects.all()  # guard: unscoped-ok: test
                if update_eligibility(client).allowed is not blocked
            }
            assert expected and set(slugs(reader, query, path)) == expected


def test_paging_and_order_are_the_lists_own(reader, fleet):
    for query in ("?page_size=2", "?page_size=2&page=2", "?page_size=2&page=3"):
        summary, plain = reader.get(SUMMARY + query).json(), reader.get(LIST + query).json()
        assert summary["count"] == plain["count"] == 5
        assert [row["id"] for row in summary["results"]] == [row["id"] for row in plain["results"]]
        assert bool(summary["next"]) == bool(plain["next"])
    assert reader.get(SUMMARY + "?page_size=2&page=4").status_code == 404
    filtered = reader.get(SUMMARY + "?health=down,warn&page_size=1&page=2").json()
    assert filtered["count"] == 2 and len(filtered["results"]) == 1


@pytest.mark.parametrize(
    "url",
    [f"{SUMMARY}?health=broken", f"{COUNTS}?health=down,", f"{SUMMARY}?updates_blocked=yes",
     f"{LIST}?updates_blocked=1", f"{COUNTS}?status=active", f"{COUNTS}?stage=uat", f"{COUNTS}?include_archived=true"],
)  # fmt: skip
def test_a_wrong_filter_is_a_400_never_ignored(reader, url):
    assert reader.get(url).status_code == 400


@pytest.mark.parametrize("url", [SUMMARY, f"{SUMMARY}?health=down", COUNTS, f"{COUNTS}?health=down"])
def test_the_queries_do_not_grow_with_the_rows(reader, url):
    full(make_client())
    reader.get(url)
    with CaptureQueriesContext(connection) as one:
        assert reader.get(url).status_code == 200
    for _ in range(5):
        client = make_client()
        full(client)
        watched(client)
    with CaptureQueriesContext(connection) as many:
        assert reader.get(url).status_code == 200
    assert len(one) == len(many)
