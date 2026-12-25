"""``GET /api/finance/contracts/``: status, tabs, filters, paging and ``current`` (``finance.contract_list``).
Made-up amounts in ``XXX``."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from finance import contract_list
from finance.models import Contract
from finance.server_costs import cairo_today
from tests.fleet.conftest import make_client

from .conftest import CONTRACTS, sign_in
from .noise import without_random_values
from .test_hub_money import classify, contract, pay
from .test_payment_list import named

pytestmark = pytest.mark.django_db


def day(offset: int):
    return cairo_today() + timedelta(days=offset)


def signed(**extra) -> dict:
    return {"signed_on": day(-40), "starts_on": day(-30), "upfront_minor": 1_000, **extra}


@pytest.fixture
def reader(db, clock):
    return sign_in(clock, "contracts.viewer@example.test", {"finance.view": "all"})


def get(actor, **params) -> dict:
    response = actor.client.get(CONTRACTS, params)
    assert response.status_code == 200, response.content
    return response.json()


def status(actor, row: Contract) -> tuple[str, list[str]]:
    found = next(item for item in get(actor)["results"] if item["id"] == str(row.pk))
    return found["status"], found["status_notes"]


# --- the status ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("version", "ends", "expected"),
    [
        ({}, None, ("awaiting_first_payment", [])),
        ({}, -1, ("ended", [])),
        ({}, 0, ("awaiting_first_payment", [])),  # its last day is today
        ({"signed_on": None}, -1, ("ended", [])),
        ({"signed_on": None}, None, ("draft", ["in_force_unsigned"])),
        ({"signed_on": None, "starts_on": 5}, None, ("draft", [])),
        ({"signed_on": 3, "starts_on": 5}, None, ("draft", [])),  # signing is planned
        ({"signed_on": 0}, None, ("awaiting_first_payment", [])),
        ({"starts_on": 5}, None, ("awaiting_first_payment", ["not_started"])),
        ({"upfront_minor": 0}, None, ("active", [])),
        ({"upfront_minor": None}, None, ("active", ["upfront_unknown"])),
        ({"upfront_minor": 0, "starts_on": 5}, None, ("active", ["not_started"])),
    ],
)
def test_status_without_payments(reader, version, ends, expected):
    fields = {
        name: day(value) if name in ("signed_on", "starts_on") and value is not None else value
        for name, value in version.items()
    }
    row = contract(make_client(), signed(**fields), ends_on=None if ends is None else day(ends))
    assert status(reader, row) == expected


def test_a_first_upfront_payment_makes_it_active_until_it_is_reversed(reader):
    client = make_client()
    row = contract(client, signed())
    pay(client, 50, purpose="revenue_share")
    pay(client, 50, purpose="other")
    assert status(reader, row) == ("awaiting_first_payment", [])

    payment = pay(client, 100)
    assert status(reader, row) == ("active", [])
    pay(client, 100, "reversal", reverses=payment)
    assert status(reader, row) == ("awaiting_first_payment", [])


def test_an_unclassified_payment_is_noted_and_counts_once_classified(reader):
    client = make_client()
    row = contract(client, signed())
    payment = pay(client, 100, purpose=None)
    assert status(reader, row) == ("awaiting_first_payment", ["unclassified_payments"])
    classify(payment, "upfront")
    assert status(reader, row) == ("active", [])
    classify(payment, "other")
    assert status(reader, row) == ("awaiting_first_payment", [])


def test_a_refund_alone_is_no_payment_and_a_refunded_payment_is_noted(reader):
    client = make_client()
    row = contract(client, signed())
    pay(client, 100, "refund")
    assert status(reader, row) == ("awaiting_first_payment", [])
    pay(client, 100)
    assert status(reader, row) == ("active", ["upfront_refunded"])
    pay(client, 1)
    assert status(reader, row) == ("active", [])


def test_a_payment_in_another_currency_is_noted(reader):
    client = make_client()
    row = contract(client, signed())
    pay(client, 100, code="XTS")
    assert status(reader, row) == ("active", ["payment_in_other_currency"])


def test_a_payment_that_may_be_another_contracts_is_noted_until_all_is_paid(reader):
    client = make_client()
    old = contract(client, signed(starts_on=day(-90)), ends_on=day(-60))
    row = contract(client, signed())
    assert status(reader, row) == ("awaiting_first_payment", [])
    pay(client, 1_000)
    assert status(reader, row) == ("active", ["payment_of_other_contract"])
    assert status(reader, old) == ("ended", [])
    pay(client, 1_000)
    assert status(reader, row) == ("active", [])


def test_an_unsigned_change_of_terms_keeps_the_contract_signed(reader):
    row = contract(make_client(), signed(upfront_minor=0), {"starts_on": day(-5), "plan": "Larger"})
    assert status(reader, row) == ("active", [])
    assert get(reader)["results"][0]["current"]["signed_on"] == day(-40).isoformat()

    later = contract(make_client(), {"starts_on": day(-5)}, signed(starts_on=day(5)))  # signed, but not in force yet
    assert status(reader, later) == ("draft", ["in_force_unsigned"])


def test_without_finance_view_the_payments_are_not_read(clock):
    client = make_client()
    row = contract(client, signed())
    pay(client, 100)
    actor = sign_in(clock, "contracts.manager@example.test", {"finance.manage": "all"})
    with CaptureQueriesContext(connection) as seen:
        assert status(actor, row) == ("active", ["payments_hidden"])
    assert not any("finance_payment" in query["sql"] for query in seen)


# --- current ---------------------------------------------------------------------------------------------------------


def current(actor, row: Contract) -> dict:
    return next(item for item in get(actor)["results"] if item["id"] == str(row.pk))["current"]


def value(block: dict) -> tuple:
    return block["value_kind"], block["value_minor"], block["value_currency"]


def test_current_is_the_version_in_force_with_the_contracts_end(reader):
    row = contract(
        make_client(),
        signed(starts_on=day(-60), plan="First"),
        {"starts_on": day(-10), "plan": "Second", "signed_on": day(-12), "base_fee_minor": 70},
        {"starts_on": day(10), "plan": "Third"},
        ends_on=day(90),
    )
    assert current(reader, row) == {
        "version": 2,
        "plan": "Second",
        "currency": "XXX",
        "value_minor": 1_000,  # stated by the first version, as in the hub's balance
        "value_kind": "upfront",
        "value_currency": "XXX",
        "value_exponent": 2,
        "billing_period": "month",
        "starts_on": day(-10).isoformat(),
        "signed_on": day(-12).isoformat(),
        "ends_on": day(90).isoformat(),
    }


def test_current_is_the_first_to_come_or_the_last_once_ended(reader):
    coming = contract(make_client(), {"starts_on": day(5), "plan": "A"}, {"starts_on": day(9), "plan": "B"})
    ended = contract(
        make_client(), {"starts_on": day(-9), "plan": "A"}, {"starts_on": day(-5), "plan": "B"}, ends_on=day(-1)
    )
    assert current(reader, coming)["plan"] == "A" and current(reader, ended)["plan"] == "B"


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ({"upfront_minor": 500, "base_fee_minor": 70}, ("upfront", 500, "XXX")),
        ({"base_fee_minor": 70}, ("base_fee", 70, "XXX")),
        ({"upfront_minor": 0, "base_fee_minor": 70}, ("base_fee", 70, "XXX")),
        ({"upfront_minor": 0}, ("upfront", 0, "XXX")),
        ({}, (None, None, None)),
    ],
)
def test_the_value_says_which_amount_it_is(reader, version, expected):
    assert value(current(reader, contract(make_client(), version))) == expected


def test_a_value_agreed_in_another_currency_carries_its_own(reader):
    row = contract(make_client(), signed(), {"starts_on": day(5), "currency": "XTS", "upfront_minor": 300})
    block = current(reader, row)
    assert block["currency"] == "XXX" and value(block) == ("upfront", 300, "XTS")


# --- the tabs, the filters and the pages ------------------------------------------------------------------------------


@pytest.fixture
def board(reader) -> dict[str, Contract]:
    """The owner's board: six contracts, one awaiting its first payment."""
    rows = {}
    rows["ended"] = contract(named("Client F"), signed(plan="Support"), ends_on=day(-1))
    rows["draft"] = contract(named("Client E"), signed(plan="Lifetime", signed_on=None, starts_on=day(3)))
    for letter in "DCB":
        client = named(f"Client {letter}")
        rows[letter] = contract(client, signed(plan="custom"))
        pay(client, 100)
    rows["awaiting"] = contract(named("Bluebird Tutors"), signed(plan="Lifetime"))
    return rows


def ids(body: dict) -> list[str]:
    return [row["id"] for row in body["results"]]


def test_the_counts_add_up_and_each_status_filter_returns_its_count(reader, board):
    body = get(reader)
    counts = body["counts"]
    assert counts == {"all": 6, "active": 4, "draft": 1, "ended": 1, "awaiting_first_payment": 1}
    assert counts["all"] == counts["active"] + counts["draft"] + counts["ended"]
    assert body["plans"] == ["custom", "Lifetime", "Support"]
    assert body["total"] == 6 and body["more"] is False
    assert ids(body) == [str(row.pk) for row in reversed(board.values())]
    for name in ("active", "draft", "ended", "awaiting_first_payment"):
        found = get(reader, status=name)
        assert len(found["results"]) == found["total"] == counts[name]
        assert found["counts"] == counts and found["plans"] == body["plans"]
    assert str(board["awaiting"].pk) in ids(get(reader, status="active"))


def test_search_plan_and_client(reader, board):
    found = get(reader, search="blueBIRD")
    assert ids(found) == [str(board["awaiting"].pk)] and found["counts"]["all"] == 1
    assert found["plans"] == ["custom", "Lifetime", "Support"]
    found = get(reader, plan="Lifetime")
    assert ids(found) == [str(board["awaiting"].pk), str(board["draft"].pk)]
    assert found["counts"] == {"all": 2, "active": 1, "draft": 1, "ended": 0, "awaiting_first_payment": 1}
    assert ids(get(reader, plan="Lifetime", status="draft")) == [str(board["draft"].pk)]
    assert get(reader, search="%")["total"] == 0 and get(reader, plan="Nope")["total"] == 0
    assert ids(get(reader, client=str(board["B"].client_id))) == [str(board["B"].pk)]
    assert get(reader, status="", search="", plan="")["total"] == 6


def test_paging(reader, board, monkeypatch):
    monkeypatch.setattr(contract_list, "PAGE", 4)
    first, second = get(reader), get(reader, offset="4")
    assert ids(first) + ids(second) == [str(row.pk) for row in reversed(board.values())]
    assert (first["more"], second["more"]) == (True, False)
    assert first["total"] == second["total"] == 6 and first["counts"] == second["counts"]


@pytest.mark.parametrize("params", [{"status": "nope"}, {"offset": "x"}, {"search": "x" * 201}, {"client": "x"}])
def test_a_bad_parameter_is_a_400(reader, params):
    assert reader.client.get(CONTRACTS, params).status_code == 400


def test_the_rows_keep_their_fields_and_hide_the_commission_numbers(reader):
    row = contract(make_client(), signed(), terms={"model": "percent", "rate_bp": 777})
    listed = get(reader)["results"][0]
    one = reader.client.get(f"{CONTRACTS}{row.pk}/").json()
    assert {key: listed[key] for key in one} == one
    assert set(listed) - set(one) == {"status", "status_notes", "current"}
    assert listed["commission"] == "hidden" and "rate_bp" not in listed["versions"][0]["commission_terms"]
    assert "777" not in without_random_values(json.dumps(listed["current"]))


def test_with_no_contracts(reader):
    assert get(reader) == {
        "results": [],
        "more": False,
        "total": 0,
        "counts": {"all": 0, "active": 0, "draft": 0, "ended": 0, "awaiting_first_payment": 0},
        "plans": [],
    }


def test_the_number_of_queries_does_not_grow_with_the_rows(reader):
    def queries() -> int:
        with CaptureQueriesContext(connection) as seen:
            get(reader, search="client")
        return len(seen)

    def add(name: str) -> None:
        client = named(name)
        contract(client, signed(), {"starts_on": day(-5)}, terms={"model": "percent", "rate_bp": 100})
        pay(client, 100)
        pay(client, 100, purpose=None)

    add("Client 0")
    queries()  # the first read of a session may do more
    before = queries()
    for index in range(1, 5):
        add(f"Client {index}")
    assert queries() == before
