"""The expenses, allocations and vendors datasets (decision 56): the same rows as the page, each amount once, the page's
read permission, no free text, and an audit without a value from a row. Amounts are made up, in ``XXX`` and ``XTS``."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest

from exports import datasets
from finance.services import cairo_today
from tests.expenses.conftest import PURPOSE as EXPENSES_PURPOSE
from tests.expenses.conftest import add_vendor, category, write

from .conftest import events, export, make_client, sign_in, table

pytestmark = pytest.mark.django_db

PAGE = "/api/finance/expenses/"
HELD = {"finance.export": "all", "finance.expenses.view": "all"}
DATASETS = ("expenses", "expense_allocations", "vendors")


def day(offset: int = 0) -> str:
    return (cairo_today() + timedelta(days=offset)).isoformat()


@pytest.fixture
def manager(db, clock):
    return sign_in(clock, "expenses.manager@example.test", {"finance.expenses.manage": "all"})


@pytest.fixture
def exporter(db, clock):
    return sign_in(clock, "exporter@example.test", HELD)


@pytest.fixture
def ledger(manager, clock):
    """A split expense, its reversal, an old recurring one in another currency, and a vendor that is switched off."""
    tools = category("tools")
    first = add_vendor(manager, clock, "=Vendor A", category=str(tools.pk), purpose="PURPOSE-HIDDEN", note="N-HIDDEN")
    second = add_vendor(manager, clock, "Vendor B", category=str(tools.pk), paid_from="Company card A")
    clients = [make_client(name="Client A"), make_client(name="Client B")]

    def spend(vendor, **fields):
        body = {"spent_on": day(), "vendor": vendor["id"], "currency": "XXX", "note": "N-HIDDEN", **fields}
        response = write(manager, clock, "post", PAGE, body)
        assert response.status_code == 201, response.content
        return response.json()

    split = spend(
        first,
        amount_minor=90_001,
        fx_rate="50.25",
        fx_currency="XTS",
        allocations=[
            {"client": str(clients[0].pk), "service": "lms", "amount_minor": 60_000},
            {"client": str(clients[1].pk), "amount_minor": 30_001},
        ],
    )
    recurring = {"recurring": True, "cycle": "monthly", "paid_from": "Company card A"}
    old = spend(second, amount_minor=500, currency="XTS", spent_on=day(-400), **recurring)
    undone = write(manager, clock, "post", f"{PAGE}{split['id']}/reverse/", {"reason": "REASON-HIDDEN"})
    assert undone.status_code == 201, undone.content
    off = write(manager, clock, "patch", f"/api/finance/vendors/{second['id']}/", {"active": False, "version": 1})
    assert off.status_code == 200, off.content
    return {"split": split, "old": old, "undone": undone.json(), "clients": clients, "vendors": (first, second)}


def test_expenses_and_reversals_are_rows_of_their_own(clock, exporter, ledger):
    response = export(exporter, clock, "expenses")
    rows = {row["id"]: row for row in table(response)}
    assert len(rows) == 3
    split, undone, old = (rows[ledger[name]["id"]] for name in ("split", "undone", "old"))
    assert (split["kind"], split["reversed_by_id"], split["reverses_id"]) == ("expense", undone["id"], "")
    assert (undone["kind"], undone["reverses_id"], undone["amount"]) == ("reversal", split["id"], "900.01")
    assert undone["number"].startswith("EXP-") and undone["number"] != split["number"]  # each row has its own
    assert (split["net_amount"], undone["net_amount"]) == ("900.01", "-900.01")  # a plain sum nets to zero
    assert (split["amount"], split["currency"], split["fx_rate"], split["fx_currency"]) == (
        "900.01",
        "XXX",
        "50.25",
        "XTS",
    )
    assert (old["amount"], old["currency"], old["fx_rate"], old["cycle"]) == ("5.00", "XTS", "", "monthly")
    assert (split["allocation_count"], old["allocation_count"]) == ("2", "0")
    assert split["vendor_name"] == "'=Vendor A" and old["paid_from"] == "Company card A"
    assert b"HIDDEN" not in response.content


def test_allocations_add_up_and_never_repeat_the_amount(clock, exporter, ledger):
    # one client named: still every line of the expense, so that the lines add up to it
    rows = table(export(exporter, clock, "expense_allocations", {"client": str(ledger["clients"][0].pk)}))
    assert len(rows) == 4 and "amount" not in rows[0]
    for made in (ledger["split"], ledger["undone"]):
        lines = [row for row in rows if row["expense_id"] == made["id"]]
        assert {row["expense_kind"] for row in lines} == {made["kind"]}
        assert {row["expense_number"] for row in lines} == {made["number"]}
        assert sum(Decimal(row["allocated_amount"]) for row in lines) == Decimal("900.01")
        assert {(row["client_name"], row["service"]) for row in lines} == {("Client A", "lms"), ("Client B", "")}
    assert sum(Decimal(row["net_allocated_amount"]) for row in rows) == 0  # the expense and its reversal
    assert table(export(exporter, clock, "expense_allocations", {"recurring": True})) == []  # company-wide


def test_vendors_that_are_switched_off_are_there(clock, exporter, ledger):
    response = export(exporter, clock, "vendors")
    assert [(row["name"], row["active"]) for row in table(response)] == [("'=Vendor A", "yes"), ("Vendor B", "no")]
    assert b"HIDDEN" not in response.content
    refused = export(exporter, clock, "vendors", {"active": True})
    assert refused.status_code == 400 and refused.json()["code"] == "invalid_filters"


def test_every_filter_gives_the_rows_of_the_page(clock, exporter, ledger):
    first, second = ledger["vendors"]
    client = str(ledger["clients"][1].pk)
    cases = [
        ({}, 3),
        ({"period": "lifetime"}, 3),
        ({"period": "7d"}, 2),
        ({"period": "custom", "from": day(-401), "to": day(-399)}, 1),
        ({"vendor": first["id"]}, 2),
        ({"vendor": second["id"], "period": "30d"}, 0),
        ({"category": str(category("tools").pk)}, 3),
        ({"client": client}, 2),
        ({"client": client, "service": "lms"}, 0),  # on the same line
        ({"service": "lms"}, 2),
        ({"recurring": "true"}, 1),
        ({"recurring": "false"}, 2),
        ({"paid_from": "Company card A"}, 1),
        ({"paid_from": "Company card"}, 0),  # the exact label
        ({"paid_from": ""}, 3),
    ]
    for filters, count in cases:
        query = "&".join(f"{name}={value}" for name, value in filters.items())
        page = [row["id"] for row in exporter.get(f"{PAGE}?{query}").json()["results"]]
        assert [row["id"] for row in table(export(exporter, clock, "expenses", filters))] == page, filters
        assert len(page) == count, filters


@pytest.mark.parametrize(
    "filters",
    [
        {"period": "2027-02"},
        {"period": "custom"},
        {"period": "custom", "from": "2026-02-02", "to": "2026-02-01"},
        {"period": "lifetime", "from": "2026-02-02"},
        {"from": "2026-02-02"},
        {"service": "someone"},
        {"offset": 1},
    ],
)
def test_bad_filters_are_refused_and_audited_without_the_callers_text(clock, exporter, filters):
    response = export(exporter, clock, "expenses", filters)
    assert response.status_code == 400 and response.json()["code"] == "invalid_filters", response.content
    [event] = events()
    assert event.details["refusal"] == "invalid_filters" and event.details["filter_from"] is None
    assert "someone" not in str(event.details)


@pytest.mark.parametrize("dataset", DATASETS)
@pytest.mark.parametrize(
    "held",
    [
        {"finance.expenses.view": "all"},
        {"finance.export": "all", "finance.view": "all"},
        {"finance.export": "all", "finance.expenses.manage": "all"},
        {"clients.export": "all", "finance.expenses.view": "all"},
    ],
)
def test_the_export_and_the_page_permission_are_both_needed(clock, dataset, held):
    actor = sign_in(clock, "reader@example.test", held)
    response = export(actor, clock, dataset)
    assert response.status_code == 403 and response.json()["code"] == "permission_denied", response.content
    listed = [row["dataset"] for row in actor.get("/api/exports/datasets/").json()["results"]]
    assert not set(listed) & set(DATASETS)
    [event] = events()
    assert event.outcome == "refused" and event.details["dataset"] == dataset


def test_expense_readers_do_not_gain_the_invoices(clock, exporter):
    listed = exporter.get("/api/exports/datasets/").json()["results"]
    assert [row["dataset"] for row in listed] == list(DATASETS)
    page = {"period", "from", "to", "vendor", "category", "client", "service", "recurring", "paid_from"}
    assert set(listed[0]["filters"]) == set(listed[1]["filters"]) == page and listed[2]["filters"] == []
    assert export(exporter, clock, "finance").status_code == 403


@pytest.mark.parametrize("dataset", DATASETS)
def test_one_fresh_code_for_one_file(clock, exporter, dataset):
    exporter.step_up(clock, EXPENSES_PURPOSE)  # another purpose's code does not count
    assert export(exporter, clock, dataset, step_up=False).status_code == 403
    assert export(exporter, clock, dataset).status_code == 200
    again = export(exporter, clock, dataset, step_up=False)
    assert again.status_code == 403 and again.json()["code"] == "step_up_required"
    assert [event.outcome for event in events()] == ["refused", "success", "refused"]


def test_the_audit_says_a_label_was_given_and_never_the_label(clock, exporter, ledger):
    export(exporter, clock, "expenses", {"paid_from": "Company card A"})
    export(exporter, clock, "expenses")
    given, not_given = (event.details for event in events()[-2:])
    assert given["filter_paid_from"] is True and "Company card" not in str(given)
    assert not_given["filter_paid_from"] is None


def test_the_audit_names_the_filters_and_no_value(clock, exporter, ledger):
    vendor = ledger["vendors"][0]["id"]
    filters = {"period": "custom", "from": day(-3), "to": day(), "vendor": vendor, "recurring": False}
    assert len(table(export(exporter, clock, "expenses", filters))) == 2
    details = events()[-1].details
    assert (details["filter_period"], details["filter_from"], details["filter_to"]) == ("custom", day(-3), day())
    assert (details["filter_vendor"], details["filter_recurring"], details["row_count"]) == (vendor, False, 2)
    stored = str(details)
    assert "900" not in stored.replace(details["sha256"], "").replace(vendor, "") and "Vendor" not in stored


@pytest.mark.parametrize("dataset", DATASETS)
def test_over_the_cap_is_refused_never_cut(clock, exporter, ledger, monkeypatch, dataset):
    size = len(table(export(exporter, clock, dataset)))
    monkeypatch.setattr(datasets, "MAX_ROWS", size)
    assert len(table(export(exporter, clock, dataset))) == size
    monkeypatch.setattr(datasets, "MAX_ROWS", size - 1)
    response = export(exporter, clock, dataset)
    assert response.status_code == 409 and response.json()["code"] == "too_many_rows", response.content
    assert events()[-1].details["refusal"] == "too_many_rows"


def test_the_partners_records_are_in_no_export(clock):
    held = {"finance.export": "all", "finance.partners.view": "all", "finance.partners.manage": "all"}
    actor = sign_in(clock, "partners.reader@example.test", held)
    assert actor.get("/api/exports/datasets/").json()["results"] == []
    assert not [name for name in vars(datasets) if "partner" in name.lower()]
    assert not [name for dataset in datasets.DATASETS.values() for name in dataset.columns if "partner" in name]
