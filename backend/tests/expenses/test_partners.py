"""The partners: the register, the share history and the entries. Never revenue, an expense or a payment; append-only
with reversal (model and database); no repayment beyond the loans; nothing personal in the audit. Names, shares and
amounts are made up."""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

import pytest
from django.core.cache import cache
from django.db import DatabaseError, connection, transaction
from django.test.utils import CaptureQueriesContext

from accounts.services import STEP_UP_PURPOSES
from expenses.models import ExpenseChangeError, PartnerEntry, PartnerShare
from finance.services import cairo_today
from rbac import catalog as permissions
from tests.finance.noise import without_random_values

from .conftest import events, sign_in

pytestmark = pytest.mark.django_db

PURPOSE = "finance.partners"
PARTNERS = "/api/finance/partners/"
SHARES = "/api/finance/partner-shares/"
ENTRIES = "/api/finance/partner-entries/"
BALANCES = "/api/finance/partner-balances/"
MISSING = "00000000-0000-4000-8000-000000000042"


def day(offset: int = 0) -> str:
    return (cairo_today() + timedelta(days=offset)).isoformat()


def write(actor, clock, method, path, body):
    cache.clear()  # many step-ups in one session
    actor.step_up(clock, PURPOSE)
    return actor.send(method, path, body)


@pytest.fixture
def manager(db, clock):
    return sign_in(clock, "partners.manager@example.test", {"finance.partners.manage": "all"})


@pytest.fixture
def viewer(db, clock):
    return sign_in(clock, "partners.viewer@example.test", {"finance.partners.view": "all"})


def add(actor, clock, name="Partner A") -> str:
    response = write(actor, clock, "post", PARTNERS, {"name": name})
    assert response.status_code == 201, response.content
    return response.json()["id"]


@pytest.fixture
def partner(manager, clock):
    return add(manager, clock)


def body(partner, kind="contribution", amount=1_000, currency="XXX", on=0, **extra) -> dict:
    return {
        "partner": partner,
        "kind": kind,
        "happened_on": day(on),
        "amount_minor": amount,
        "currency": currency,
        **extra,
    }


def attempt(actor, clock, *args, **kwargs):
    return write(actor, clock, "post", ENTRIES, body(*args, **kwargs))


def enter(actor, clock, *args, **kwargs) -> dict:
    response = attempt(actor, clock, *args, **kwargs)
    assert response.status_code == 201, response.content
    return response.json()


def reverse(actor, clock, pk, reason="Entered twice"):
    return write(actor, clock, "post", f"{ENTRIES}{pk}/reverse/", {"reason": reason})


def refused(response, status: int, expected: str) -> None:
    assert response.status_code == status and response.json()["code"] == expected, response.content


def balances(actor) -> dict:
    return {
        (row["partner"]["name"], row["currency"]): tuple(
            row[f"{name}_minor"] for name in ("contributed", "lent", "repaid", "outstanding")
        )
        for row in actor.send("get", BALANCES).json()["results"]
    }


def set_shares(actor, clock, version, on=0, **shares):
    lines = [{"partner": pk, "share_bps": bps} for pk, bps in shares.items()]
    return write(actor, clock, "post", SHARES, {"starts_on": day(on), "shares": lines, "version": version})


# --- permissions ---------------------------------------------------------------------------------------------------


def test_permissions_and_step_up_purpose():
    view, manage = permissions.get("finance.partners.view"), permissions.get("finance.partners.manage")
    assert view.scopes == ("all",) and not view.dangerous
    assert manage.scopes == ("all",) and manage.dangerous
    assert PURPOSE in STEP_UP_PURPOSES


@pytest.mark.parametrize(
    "perms",
    [{"finance.view": "all", "finance.expenses.manage": "all"}, {"finance.partners.view": "all"}],
)
def test_without_manage_a_write_is_403_before_any_400_or_404(clock, perms):
    actor = sign_in(clock, "no.manage@example.test", perms)
    for method, path in [
        ("post", PARTNERS),
        ("patch", f"{PARTNERS}{MISSING}/"),
        ("post", SHARES),
        ("post", ENTRIES),
        ("post", f"{ENTRIES}{MISSING}/reverse/"),
    ]:
        refused(write(actor, clock, method, path, {"nonsense": 1}), 403, "permission_denied")
    assert [e.outcome for e in events("finance.partner_saved")] == ["refused", "refused"]


def test_only_a_partners_reader_reads(clock, manager, viewer, partner):
    made = enter(manager, clock, partner)
    paths = (PARTNERS, f"{PARTNERS}{partner}/", SHARES, ENTRIES, f"{ENTRIES}{made['id']}/", BALANCES)
    expenses = sign_in(clock, "expenses@example.test", {"finance.expenses.manage": "all", "finance.view": "all"})
    owner = sign_in(clock, "owner@example.test", owner=True)
    for path in paths:
        assert expenses.send("get", path).status_code == 403
        for reader in (viewer, manager, owner):
            assert reader.send("get", path).status_code == 200, path


def test_every_write_needs_its_own_step_up(clock, manager, partner):
    shares = {"starts_on": day(), "shares": [{"partner": partner, "share_bps": 1}], "version": 0}
    made = enter(manager, clock, partner)
    for method, path, sent in [
        ("post", PARTNERS, {"name": "Partner B"}),
        ("patch", f"{PARTNERS}{partner}/", {"name": "Partner B", "version": 1}),
        ("post", SHARES, shares),
        ("post", ENTRIES, body(partner)),
        ("post", f"{ENTRIES}{made['id']}/reverse/", {"reason": "x"}),
    ]:
        response = manager.send(method, path, sent)
        refused(response, 403, "step_up_required")
        assert response.json()["purpose"] == PURPOSE


# --- the register --------------------------------------------------------------------------------------------------


def test_the_register_is_versioned_and_holds_no_number(clock, manager, partner):
    path = f"{PARTNERS}{partner}/"
    refused(write(manager, clock, "post", PARTNERS, {}), 400, "name_required")
    refused(write(manager, clock, "post", PARTNERS, {"name": "partner a"}), 409, "name_taken")
    refused(write(manager, clock, "post", PARTNERS, {"name": "P 1234 5678"}), 400, "label_has_number")
    refused(write(manager, clock, "post", PARTNERS, {"name": "P", "account_number": "1"}), 400, "invalid")
    refused(write(manager, clock, "patch", path, {"name": "Partner C"}), 428, "version_required")
    changed = write(manager, clock, "patch", path, {"name": "Partner C", "version": 1}).json()
    assert (changed["name"], changed["version"], changed["active"]) == ("Partner C", 2, True)
    refused(write(manager, clock, "patch", path, {"active": False, "version": 1}), 409, "stale_version")
    assert write(manager, clock, "patch", path, {"active": False, "version": 2}).json()["active"] is False
    assert manager.send("get", f"{PARTNERS}?active=true").json()["results"] == []
    assert manager.send("delete", path).status_code == 405


# --- the shares ----------------------------------------------------------------------------------------------------


def test_shares_are_usable_only_when_complete(clock, manager, viewer, partner):
    other = add(manager, clock, "Partner B")
    empty = viewer.send("get", SHARES).json()
    assert (empty["usable"], empty["code"], empty["version"], empty["total_bps"]) == (False, "no_shares", 0, 0)
    first = set_shares(manager, clock, 0, on=-10, **{partner: 2_500})
    assert first.status_code == 201, first.content
    assert (first.json()["usable"], first.json()["code"]) == (False, "shares_not_complete")
    second = set_shares(manager, clock, 1, on=-10, **{other: 7_500}).json()
    assert (second["usable"], second["code"], second["total_bps"], second["version"]) == (True, None, 10_000, 2)
    over = set_shares(manager, clock, 2, on=5, **{other: 7_501}).json()
    assert (over["on"], over["usable"], over["total_bps"]) == (day(5), False, 10_001)
    assert viewer.send("get", SHARES).json()["usable"] is True
    assert viewer.send("get", f"{SHARES}?on={day(-11)}").json()["code"] == "no_shares"
    assert viewer.send("get", f"{SHARES}?on={day(4)}").json()["total_bps"] == 10_000
    assert viewer.send("get", f"{SHARES}?on=soon").status_code == 400


def test_the_newest_row_of_a_day_wins_and_the_history_stays(clock, manager, partner):
    other = add(manager, clock, "Partner B")
    set_shares(manager, clock, 0, **{partner: 6_000, other: 4_000})
    after = set_shares(manager, clock, 2, **{partner: 10_000, other: 0}).json()
    assert [(row["partner"]["name"], row["share_bps"]) for row in after["shares"]] == [("Partner A", 10_000)]
    assert after["usable"] is True and len(after["history"]) == after["version"] == 4


def test_refused_shares(clock, manager, partner):
    refused(set_shares(manager, clock, None, **{partner: 1}), 400, "invalid")
    refused(write(manager, clock, "post", SHARES, {"starts_on": day(), "shares": [], "version": 0}), 400, "invalid")
    line = {"partner": partner, "share_bps": 1}
    sent = {"starts_on": day(), "shares": [line]}
    refused(write(manager, clock, "post", SHARES, sent), 428, "version_required")
    refused(write(manager, clock, "post", SHARES, {**sent, "shares": [line] * 2, "version": 0}), 400, "repeated_line")
    refused(set_shares(manager, clock, 0, **{partner: 10_001}), 400, "invalid")
    refused(set_shares(manager, clock, 0, **{MISSING: 1}), 400, "unknown_partner")
    refused(set_shares(manager, clock, 0, on=5_000, **{partner: 1}), 400, "invalid_date")
    assert PartnerShare.objects.count() == 0  # guard: unscoped-ok: test
    set_shares(manager, clock, 0, **{partner: 1})
    refused(set_shares(manager, clock, 0, **{partner: 2}), 409, "stale_version")


@pytest.mark.parametrize("starts", [-3, 3])
def test_a_partner_with_a_share_is_not_switched_off(clock, manager, partner, starts):
    set_shares(manager, clock, 0, on=starts, **{partner: 10_000})
    off = {"active": False, "version": 1}
    refused(write(manager, clock, "patch", f"{PARTNERS}{partner}/", off), 409, "partner_has_share")
    set_shares(manager, clock, 1, on=starts, **{partner: 0})
    if starts < 0:
        assert write(manager, clock, "patch", f"{PARTNERS}{partner}/", off).status_code == 200
        refused(set_shares(manager, clock, 2, **{partner: 1}), 400, "inactive_partner")


def test_a_future_share_corrected_to_zero_does_not_keep_the_partner_on(clock, manager, partner):
    off = {"active": False, "version": 1}
    set_shares(manager, clock, 0, on=30, **{partner: 5_000})
    set_shares(manager, clock, 1, on=30, **{partner: 0})  # the correction: the last row of that day counts
    set_shares(manager, clock, 2, on=60, **{partner: 2_000})
    refused(write(manager, clock, "patch", f"{PARTNERS}{partner}/", off), 409, "partner_has_share")
    set_shares(manager, clock, 3, on=60, **{partner: 0})
    assert write(manager, clock, "patch", f"{PARTNERS}{partner}/", off).status_code == 200


# --- the entries ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("extra", "code"),
    [
        ({"kind": "gift"}, "invalid"),
        ({"amount_minor": 0}, "invalid"),
        ({"amount_minor": "5"}, "invalid"),
        ({"amount_minor": 10**13 + 1}, "invalid_amount"),
        ({"currency": "xx"}, "invalid_currency"),
        ({"happened_on": "1999-12-31"}, "invalid_date"),
        ({"partner": MISSING}, "unknown_partner"),
        ({"note": "To account 0123 4567 89"}, "label_has_number"),
        ({"iban": "x"}, "invalid"),
    ],
)
def test_refused_entries(clock, manager, partner, extra, code):
    refused(write(manager, clock, "post", ENTRIES, {**body(partner), **extra}), 400, code)
    assert PartnerEntry.objects.count() == 0  # guard: unscoped-ok: test


def test_a_future_day_is_refused(clock, manager, partner):
    refused(attempt(manager, clock, partner, on=2), 400, "happened_in_future")


def test_balances_are_per_partner_and_currency(clock, manager, viewer, partner):
    other = add(manager, clock, "Partner B")
    enter(manager, clock, partner, amount=5_000)
    enter(manager, clock, partner, "loan", 3_000)
    enter(manager, clock, partner, "loan", 700, "XTS")
    enter(manager, clock, partner, "loan_repayment", 1_000)
    enter(manager, clock, other, amount=40)
    mistake = enter(manager, clock, other, amount=9, currency="XTS")
    assert reverse(manager, clock, mistake["id"]).status_code == 201
    assert balances(viewer) == {
        ("Partner A", "XXX"): (5_000, 3_000, 1_000, 2_000),
        ("Partner A", "XTS"): (0, 700, 0, 700),
        ("Partner B", "XXX"): (40, 0, 0, 0),
    }


def test_a_repayment_stays_within_the_partner_s_loans_in_that_currency(clock, manager, partner):
    other = add(manager, clock, "Partner B")
    enter(manager, clock, partner, "loan", 1_000, on=-5)
    enter(manager, clock, other, "loan", 1_000, on=-5)
    for args, on in [
        ((partner, "loan_repayment", 1_001), 0),
        ((partner, "loan_repayment", 1, "XTS"), 0),
        ((partner, "loan_repayment", 1), -6),  # before the loan was made
    ]:
        refused(attempt(manager, clock, *args, on=on), 409, "repayment_exceeds_loans")
    enter(manager, clock, partner, "loan_repayment", 1_000)
    refused(attempt(manager, clock, partner, "loan_repayment", 1), 409, "repayment_exceeds_loans")
    refused(attempt(manager, clock, partner, "loan_repayment", 1, on=-3), 409, "repayment_exceeds_loans")


def test_reversals_count_both_ways(clock, manager, partner):
    loan = enter(manager, clock, partner, "loan", 1_000)
    paid = enter(manager, clock, partner, "loan_repayment", 600)
    refused(reverse(manager, clock, loan["id"]), 409, "loan_already_repaid")
    refused(attempt(manager, clock, partner, "loan_repayment", 500), 409, "repayment_exceeds_loans")
    assert reverse(manager, clock, paid["id"]).status_code == 201  # what was repaid is owed again
    paid = enter(manager, clock, partner, "loan_repayment", 1_000)
    assert reverse(manager, clock, paid["id"]).status_code == 201
    assert reverse(manager, clock, loan["id"]).status_code == 201
    refused(attempt(manager, clock, partner, "loan_repayment", 1), 409, "repayment_exceeds_loans")
    assert balances(manager) == {}


def test_a_switched_off_partner_can_only_be_repaid(clock, manager, partner):
    enter(manager, clock, partner, "loan", 1_000)
    write(manager, clock, "patch", f"{PARTNERS}{partner}/", {"active": False, "version": 1})
    for kind in ("contribution", "loan"):
        refused(attempt(manager, clock, partner, kind), 400, "inactive_partner")
    enter(manager, clock, partner, "loan_repayment", 1_000)


def test_the_loans_are_summed_under_the_partner_lock(clock, manager, partner):
    loan = enter(manager, clock, partner, "loan", 1_000)
    for act in (
        lambda: attempt(manager, clock, partner, "loan_repayment", 1_001),
        lambda: reverse(manager, clock, loan["id"]),
    ):
        with CaptureQueriesContext(
            connection,
        ) as captured:
            act()
        statements = [query["sql"] for query in captured]
        locked = next(
            i for i, sql in enumerate(statements) if 'FROM "expenses_partner"' in sql and "FOR NO KEY UPDATE" in sql
        )
        summed = next(i for i, sql in enumerate(statements) if "SUM(" in sql and "expenses_partnerentry" in sql)
        assert locked < summed


def test_a_reversal_copies_its_entry_once_and_nothing_changes(clock, manager, viewer, partner):
    made = enter(manager, clock, partner, on=-40, note="A note")
    undone = reverse(manager, clock, made["id"]).json()
    for field in ("partner", "kind", "happened_on", "amount_minor", "currency"):
        assert undone[field] == made[field]
    assert (undone["reverses"], undone["reason"], undone["note"]) == (made["id"], "Entered twice", "")
    assert viewer.send("get", f"{ENTRIES}{made['id']}/").json()["reversed_by"] == undone["id"]
    refused(reverse(manager, clock, made["id"]), 409, "already_reversed")
    refused(reverse(manager, clock, undone["id"]), 409, "cannot_reverse_reversal")
    refused(reverse(manager, clock, made["id"], reason=" "), 400, "reason_required")
    refused(reverse(manager, clock, MISSING), 404, "not_found")
    for method in ("patch", "delete"):
        assert manager.send(method, f"{ENTRIES}{made['id']}/", {}).status_code == 405


def test_the_model_and_the_database_refuse_every_change(clock, manager, partner):
    made = enter(manager, clock, partner)
    set_shares(manager, clock, 0, **{partner: 10_000})
    for model in (PartnerEntry, PartnerShare):
        row = model.objects.get()  # guard: unscoped-ok: test
        rows = model.objects.filter(pk=row.pk)  # guard: unscoped-ok: test
        for change in (row.save, row.delete, rows.delete, lambda rows=rows: rows.update(recorded_at=None)):
            with pytest.raises(ExpenseChangeError):
                change()
        table = model._meta.db_table
        for sql in ("UPDATE {} SET partner_id = partner_id", "DELETE FROM {}", "TRUNCATE {}"):
            with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
                cursor.execute(sql.format(table))
    entry = PartnerEntry.objects.get(pk=made["id"])  # guard: unscoped-ok: test
    copied = {name: getattr(entry, name) for name in ("partner", "kind", "happened_on", "currency", "recorded_by")}
    with pytest.raises(DatabaseError, match="copies it"), transaction.atomic():
        # guard: unscoped-ok: test
        PartnerEntry.objects.create(**copied, amount_minor=1, reverses=entry, reason="x", recorded_at=entry.recorded_at)


def test_the_list_filters_by_period_partner_and_kind(clock, manager, viewer, partner):
    other = add(manager, clock, "Partner B")
    old = enter(manager, clock, partner, on=-400)
    loan = enter(manager, clock, other, "loan")

    def ids(query=""):
        return [row["id"] for row in viewer.send("get", f"{ENTRIES}{query}").json()["results"]]

    assert ids() == ids("?period=lifetime") == [loan["id"], old["id"]]
    assert ids("?period=30d") == ids("?kind=loan") == ids(f"?partner={other}") == [loan["id"]]
    assert ids(f"?period=custom&from={day(-401)}&to={day(-399)}") == [old["id"]]
    for query in ("?period=week", "?kind=gift", "?partner=x", "?offset=-1"):
        assert viewer.send("get", f"{ENTRIES}{query}").status_code == 400


def test_the_audit_carries_no_name_share_amount_or_text(clock, manager, partner):
    set_shares(manager, clock, 0, **{partner: 9_876})
    made = enter(manager, clock, partner, "loan", 7_654_321, note="Private words")
    reverse(manager, clock, made["id"], reason="Private reason")
    recorded = [
        *events("finance.partner_saved"),
        *events("finance.partner_shares_recorded"),
        *events("finance.partner_entry_recorded"),
        *events("finance.partner_entry_reversed"),
    ]
    assert [event.outcome for event in recorded] == ["success"] * 4
    assert recorded[1].details == {"partner_ids": [partner], "starts_on": day()}
    assert recorded[2].details["kind"] == "loan" and recorded[3].details["reversed_entry_id"] == made["id"]
    stored = without_random_values(str([event.details for event in recorded]))
    for private in ("Partner A", "9876", "7654321", "Private", "XXX"):
        assert private not in stored


# --- never revenue, an expense or a payment ------------------------------------------------------------------------


def test_no_expense_or_revenue_read_moves(clock, manager, partner):
    owner = sign_in(clock, "owner@example.test", owner=True)
    paths = (
        "/api/finance/expenses/",
        "/api/finance/expense-report/?period=lifetime",
        "/api/finance/profit-and-loss/?period=lifetime",
        "/api/finance/revenue/",
        "/api/finance/invoices/",
        "/api/exports/datasets/",
    )

    def read() -> list:
        answers = [owner.send("get", path) for path in paths]
        assert [answer.status_code for answer in answers] == [200] * len(paths)
        return [answer.json() for answer in answers]

    before = read()
    enter(manager, clock, partner, amount=5_000)
    enter(manager, clock, partner, "loan", 3_000)
    enter(manager, clock, partner, "loan_repayment", 1_000)
    assert read() == before


def test_no_other_module_reads_the_partner_records():
    """A report, a dashboard or an export that starts to read them must fail here first."""
    backend = Path(__file__).resolve().parents[2]
    allowed = {f"expenses/{name}.py" for name in ("models", "partners", "partner_views", "serializers")}
    names = re.compile(r"\bPartner(Entry|Share)\b|expenses_partner|import .*\b(Partner|partners)\b|\.partners import")
    found = set()
    for path in backend.rglob("*.py"):
        name = path.relative_to(backend).as_posix()
        if name.startswith(("tests/", "expenses/migrations/")) or name in allowed or "/tests/" in name:
            continue
        if names.search(path.read_text()):
            found.add(name)
    assert found == set()
