"""The server cost reads (PR F3): a server's cost history and a month's cost rows, read-only. Allowed to
``finance.view`` (every server) and to ``servers.costs`` for the servers its holder can see; refused to everyone
else, with no amount in the refusal. No business number of a client is in any answer (decision 33)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from finance import server_costs
from finance.models import ServerCostMonth
from fleet.models import Server, ServerCostChange
from tests.fleet.conftest import make_client, make_server
from tests.rbac.conftest import sign_in

pytestmark = pytest.mark.django_db
MONTHS = "/api/finance/cost-months/"
HISTORY_KEYS = {"sequence", "effective_on", "amount", "currency", "period", "provider", "plan", "changed_by",
                "recorded_at"}  # fmt: skip
MONTH_KEYS = {"server", "client", "provider", "plan", "amount_minor", "currency", "exponent", "days_counted",
              "computed_at"}  # fmt: skip


def history_path(server) -> str:
    return f"/api/finance/servers/{server.pk}/cost-history/"


@pytest.fixture
def priced(db):
    client = make_client(name="Client A")
    server = make_server(label="priced", client=client, provider="provider-a", plan="small")
    ServerCostChange.objects.create(server=server, sequence=1, effective_on=date(2025, 1, 1), amount=Decimal("30.00"),
                                    currency="XXX", period="month", provider="provider-a", plan="small")  # fmt: skip
    ServerCostChange.objects.create(server=server, sequence=2, effective_on=date(2025, 6, 16), amount=None)
    spare = make_server(label="spare")
    ServerCostChange.objects.create(server=spare, sequence=1, effective_on=date(2025, 1, 1), amount=Decimal("5.00"),
                                    currency="XXX", period="year")  # fmt: skip
    # guard: unscoped-ok: test (both servers existed since January 2025)
    Server.objects.filter(pk__in=[server.pk, spare.pk]).update(created_at=datetime(2025, 1, 1, tzinfo=UTC))
    server_costs.compute_month(date(2025, 6, 1))
    return client, server, spare


def test_finance_view_reads_every_server(clock, priced):
    client, server, spare = priced
    reader = sign_in(clock, "finance.viewer@example.test", {"finance.view": "all"})
    answer = reader.get(history_path(server))
    assert answer.status_code == 200
    body = answer.json()
    assert body["server"] == {"id": str(server.pk), "label": "priced"}
    assert [set(row) for row in body["results"]] == [HISTORY_KEYS, HISTORY_KEYS]
    assert [(r["sequence"], r["effective_on"], r["amount"], r["currency"]) for r in body["results"]] == [
        (1, "2025-01-01", "30.00", "XXX"),
        (2, "2025-06-16", None, ""),
    ]
    months = reader.get(f"{MONTHS}?month=2025-06").json()
    assert months["month"] == "2025-06"
    assert [set(row) for row in months["results"]] == [MONTH_KEYS, MONTH_KEYS]
    first, second = months["results"]
    assert (first["server"]["label"], first["client"], first["amount_minor"], first["days_counted"]) == (
        "priced", {"id": str(client.pk), "name": "Client A"}, 1500, 15
    )  # fmt: skip
    assert (second["server"]["label"], second["client"], second["amount_minor"], second["exponent"]) == (
        "spare", None, 42, 2
    )  # 5.00 a year: 0.4166… a month  # fmt: skip
    only = reader.get(f"{MONTHS}?month=2025-06&client={client.pk}").json()["results"]
    assert [row["server"]["label"] for row in only] == ["priced"]
    by_server = reader.get(f"{MONTHS}?month=2025-06&server={spare.pk}").json()["results"]
    assert [row["server"]["label"] for row in by_server] == ["spare"]
    assert reader.get(f"{MONTHS}?month=2025-05").json()["results"] == []  # not computed


def test_servers_costs_reads_the_servers_its_holder_can_see(clock, priced):
    _client, server, _spare = priced
    books = sign_in(clock, "books@example.test", {"servers.view": "all", "servers.costs": "all"})
    assert books.get(history_path(server)).status_code == 200
    assert len(books.get(f"{MONTHS}?month=2025-06").json()["results"]) == 2


def test_servers_costs_alone_reads_no_server(clock, priced):
    _client, server, _spare = priced
    alone = sign_in(clock, "costs.only@example.test", {"servers.costs": "all"})
    assert alone.get(history_path(server)).status_code == 404
    assert alone.get(f"{MONTHS}?month=2025-06").json()["results"] == []


@pytest.mark.parametrize(
    "perms",
    [
        {"servers.view": "all"},
        {"servers.manage": "all"},
        {"clients.view": "all", "clients.business_metrics": "all"},
        {"finance.manage": "all"},
        {"finance.revenue": "all"},
        {},
    ],
)
def test_everyone_else_is_refused_without_an_amount(clock, priced, perms):
    _client, server, _spare = priced
    who = sign_in(clock, f"refused-{len(perms)}-{'-'.join(sorted(perms)) or 'none'}@example.test", perms)
    for path in (history_path(server), f"{MONTHS}?month=2025-06"):
        answer = who.get(path)
        assert answer.status_code == 403, (perms, path)
        assert "amount" not in answer.content.decode() and "30.00" not in answer.content.decode()


def test_signed_out_is_refused(client, priced):
    assert client.get(f"{MONTHS}?month=2025-06").status_code in (401, 403)


def test_bad_parameters_are_refused(clock, priced):
    reader = sign_in(clock, "finance.viewer@example.test", {"finance.view": "all"})
    for query in ("", "?month=2025-13", "?month=June", "?month=2025-06&server=x", "?month=2025-06&client=1"):
        assert reader.get(f"{MONTHS}{query}").status_code == 400, query
    assert reader.get("/api/finance/servers/00000000-0000-0000-0000-000000000000/cost-history/").status_code == 404


def test_the_reads_are_read_only(clock, priced):
    _client, server, _spare = priced
    reader = sign_in(clock, "finance.viewer@example.test", {"finance.view": "all"})
    for path in (history_path(server), f"{MONTHS}?month=2025-06"):
        for method in ("post", "put", "patch", "delete"):
            assert reader.send(method, path, {}).status_code == 405, (method, path)


def test_no_business_number_is_in_any_answer(clock, priced):
    _client, server, _spare = priced
    reader = sign_in(clock, "finance.viewer@example.test", {"finance.view": "all", "clients.business_metrics": "all"})
    for path in (history_path(server), f"{MONTHS}?month=2025-06"):
        text = reader.get(path).content.decode()
        for word in ("orders", "revenue", "sales", "enrollments", "students", "margin"):
            assert word not in text, (word, path)


def test_a_period_sums_the_stored_months_per_server(clock, priced):
    actor = sign_in(clock, "periods@example.test", {"finance.view": "all"})
    stored = ServerCostMonth.objects.order_by("month")  # guard: unscoped-ok: test
    server = stored.first().server
    ServerCostMonth.objects.filter(server=server).delete()  # guard: unscoped-ok: test setup
    for month, amount in ((date(2025, 1, 1), 100), (date(2025, 2, 1), 250)):
        ServerCostMonth.objects.create(  # guard: unscoped-ok: test setup
            server=server, month=month, amount_minor=amount, currency="XXX", days_counted=28
        )
    url = f"/api/finance/cost-months/?server={server.pk}"
    body = actor.get(f"{url}&period=lifetime").json()
    assert body["month_from"] == "2025-01"
    (row,) = body["results"]
    assert (row["amount_minor"], row["months"], row["days_counted"]) == (350, 2, 56)
    (row,) = actor.get(f"{url}&period=custom&from=2025-01-02&to=2025-02-28").json()["results"]
    assert (row["amount_minor"], row["months"]) == (250, 1)  # January is not wholly inside: left out
    assert actor.get(f"{url}&period=7d").json()["results"] == []
    assert actor.get(f"{url}&period=lifetime&month=2025-01").status_code == 400
    assert sign_in(clock, "none@example.test", {}).get(f"{url}&period=lifetime").status_code == 403
