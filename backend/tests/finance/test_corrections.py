"""An issued invoice whose month has newer numbers (design/finance.md §2.4, ``finance.corrections``): the difference is
found, shown, alerted once and closed by a person, and no invoice, draft or amount changes by itself. Neutral names,
made-up numbers in ``XXX``; January 2027 is the invoiced month."""

from __future__ import annotations

import json
import threading
from datetime import UTC, date, datetime, timedelta

import pytest
from django.conf import settings
from django.db import DatabaseError, OperationalError, close_old_connections, connection, transaction
from django.utils import timezone

from finance import corrections, invoices, monthly, sales_totals, tasks
from finance.models import (
    Adjustment,
    BilledOrder,
    CorrectionClosing,
    CreditNote,
    Invoice,
    InvoiceChangeError,
    InvoiceCorrection,
    InvoiceLine,
    MonthlyReport,
    MonthlyReportCandidate,
    SalesEvent,
)
from fleet.models import Client
from notifications.models import Alert, Notification

from . import test_invoices as kit
from .conftest import add_version, create, events, first_version, sign_in, terms
from .test_charges import FEBRUARY, of
from .test_invoices import PERIOD, PURPOSE, adjust, contracted, credit, issue, issued, lines, path, report, void
from .test_order_credits import JAN, back, month_draft
from .test_per_order import hold, snapshot
from .test_per_order import platform as platform  # the fixture
from .test_sales_intake import event

boss = kit.boss
today = kit.today  # 3 February 2027
_forget_keys = kit._forget_keys

pytestmark = pytest.mark.django_db

LIST = "/api/finance/corrections/"
FIVE_PERCENT = terms(model="percent", rate_bp=500, minimum_minor=None)
FEE = 2_000  # 20.00 an order
PER_ORDER = {"model": "per_order", "per_order_minor": FEE, "base": "paid_orders", "currency": "XXX"}
LATER = datetime(2027, 2, 9, 6, tzinfo=UTC)
MANAGER = {"finance.manage": "all", "finance.view": "all", "clients.business_metrics": "all"}


def sold(platform, version: int, minor: int, period: str = "2027-01") -> MonthlyReport:
    """The month's next report, stored as the ingest stores it: the older one is superseded."""
    # guard: unscoped-ok: test
    for older in MonthlyReport.objects.filter(client=platform.client, state="accepted", period=f"{period}-01"):
        older.state = "superseded"
        older.save(update_fields=["state", "updated_at"])
    days = [{"day": f"{period}-05", "currency": "XXX", "method": "CARD", "paid_count": 3, "paid_minor": minor}]
    return report(platform, period, version, days=days)


def find(platform, period: date = PERIOD) -> None:
    with transaction.atomic():
        client = Client.objects.select_for_update().get(pk=platform.client.pk)  # guard: unscoped-ok: test
        corrections.evaluate(client, period)


def corrected(platform, version: int, minor: int) -> None:
    sold(platform, version, minor)
    find(platform)


def shown(actor, invoice) -> dict | None:
    return actor.get(path(invoice.pk)).json()["correction"]


def numbers(actor, invoice) -> tuple:
    row = shown(actor, invoice)
    return row["state"], row["difference_minor"]


def rows() -> int:
    return InvoiceCorrection.objects.count()  # guard: unscoped-ok: test


def alerts_of(**said) -> list[Alert]:
    # guard: unscoped-ok: test
    return list(Alert.objects.filter(kind=corrections.KIND, **said).order_by("opened_at", "id"))


def is_alerting() -> bool:
    return bool(alerts_of(resolved_at__isnull=True))


def close(actor, clock, invoice, outcome="dismissed", *, version=None, step_up=True, **said):
    if step_up:
        actor.step_up(clock, PURPOSE)
    if outcome == "dismissed":
        said.setdefault("reason", "Agreed with the client")
    body = {"version": version or corrections.version_of(invoice.pk), "outcome": outcome, **said}
    return actor.send("post", path(invoice.pk, "correction/close"), body)


def answer(response) -> tuple:
    return response.status_code, response.json().get("code")


def adjusted(actor, clock, platform, amount: int, period: date = FEBRUARY) -> Adjustment:
    """An adjustment on the client's next draft."""
    invoices.build_for_system(platform.client.pk, period)
    assert adjust(actor, clock, of(platform.client, "XXX", period), amount).status_code == 201
    return Adjustment.objects.latest("created_at")  # guard: unscoped-ok: test


@pytest.fixture
def share(boss, clock):
    """QA's first client: 5 % and a base fee of 3 000.00; January issued from report v2 with sales of 2 100.00."""
    platform = contracted(boss, clock, commission=FIVE_PERCENT, base_fee_minor=300_000)
    sold(platform, 2, 210_000)
    platform.bill = issued(boss, clock, platform)
    assert platform.bill.total_minor == 310_500
    return platform


@pytest.fixture
def per_order(boss, clock, platform):
    """``per_order(2)``: January issued with that many orders at 20.00. Keyword arguments change the terms."""

    def make(orders: int, **changes) -> Invoice:
        create(boss, clock, platform.client, version=first_version(), commission={**PER_ORDER, **changes})
        hold(platform, *(event(n, occurred_at=JAN) for n in range(1, orders + 1)))
        assert issue(boss, clock, month_draft(platform, PERIOD)).status_code == 200
        return of(platform.client, "XXX")

    return make


def late(platform, *rows: dict, generated_at=LATER) -> None:
    hold(platform, *rows)
    snapshot(platform, generated_at=generated_at)
    find(platform)


# --- QA's two cases ---------------------------------------------------------------------------------------------------


def test_a_report_corrected_after_invoicing_is_found_by_the_ingest(boss, clock, share, client, monkeypatch):
    monkeypatch.setattr(monthly, "_now", lambda: datetime(2027, 2, 4, 9, tzinfo=UTC))
    held = Invoice.objects.filter(pk=share.bill.pk).values().get()  # guard: unscoped-ok: test
    assert shown(boss, share.bill) is None
    days = [{"day": "2027-01-05", "currency": "XXX", "method": "CARD", "paid_count": 4, "paid_minor": 270_000}]

    assert share.send(client, share.report("2027-01", 3, days=days)).status_code == 204

    row = shown(boss, share.bill)
    assert row["state"] == "open" and row["figures"] == "shown" and row["version"] == 1
    assert row["invoiced"] == {"sales_minor": 210_000, "orders": None, "commission_minor": 10_500}
    assert row["now"] == {"sales_minor": 270_000, "orders": None, "commission_minor": 13_500}
    assert row["difference_minor"] == 3_000 and row["settled_minor"] == row["order_credits_minor"] == 0
    assert row["report"]["version"] == 3 and row["closed"] is None and row["since"]
    assert Invoice.objects.filter(pk=share.bill.pk).values().get() == held  # guard: unscoped-ok: test
    (listed,) = boss.get(LIST).json()["results"]
    assert {key: listed[key] for key in row} == row
    assert listed["client"]["id"] == str(share.client.pk) and listed["period"] == "2027-01"
    assert listed["invoice"] == {"id": str(share.bill.pk), "number": share.bill.number, "status": "issued"}
    # February's draft takes nothing by itself
    assert invoices.build_for_system(share.client.pk, FEBRUARY) == ["created"]
    assert lines(of(share.client, "XXX", FEBRUARY)) == [("base_fee", 300_000)]


def test_an_order_that_comes_after_the_invoice_is_found(boss, clock, platform, per_order):
    bill = per_order(2)
    late(platform, event(3, occurred_at=JAN))
    row = shown(boss, bill)
    assert row["invoiced"] == {"sales_minor": None, "orders": 2, "commission_minor": 2 * FEE}
    assert row["now"] == {"sales_minor": None, "orders": 3, "commission_minor": 3 * FEE}
    assert (row["state"], row["difference_minor"], row["report"]) == ("open", FEE, None)
    assert invoices.build_for_system(platform.client.pk, PERIOD) == ["issued"]


def test_the_totals_ingest_looks_at_its_month(boss, clock, platform, per_order):
    bill = per_order(2)
    hold(platform, event(3, occurred_at=JAN))
    said = snapshot(platform, generated_at=LATER)
    keep = {key: getattr(said, key) for key in ("stream", "period", "through_seq", "currencies", "checks")}
    envelope = {"payload": b"{} ", "signature": b"\0" * 64}
    with transaction.atomic():
        body = {**keep, "generated_at": LATER + timedelta(hours=1), "outbox_since": None}
        sales_totals._store(platform.server, platform.client, platform.key, envelope, body, timezone.now())
    assert numbers(boss, bill) == ("open", FEE)


def test_a_report_chosen_in_a_conflict_is_found_and_an_open_conflict_is_not(boss, clock, share):
    kept = MonthlyReport.objects.get(client=share.client)  # guard: unscoped-ok: test
    said = [{"day": "2027-01-05", "currency": "XXX", "method": "CARD", "paid_count": 4, "paid_minor": 270_000}]
    payload = json.dumps(share.report("2027-01", 2, days=said)).encode()
    candidate = MonthlyReportCandidate.objects.create(  # guard: unscoped-ok: test
        client=share.client,
        server=share.server,
        period=PERIOD,
        version=2,
        payload=payload,
        payload_sha256="1" * 64,
        signature=b"\0" * 64,
        signer=kept.signer,
        received_at=timezone.now(),
    )
    find(share)
    tasks.check_invoice_corrections()
    assert rows() == 0

    boss.step_up(clock, "finance.report_resolve")
    body = {"choice": str(candidate.pk), "version": 1}
    assert boss.send("post", f"/api/finance/conflicts/{kept.pk}/resolve/", body).status_code == 200
    assert numbers(boss, share.bill) == ("open", 3_000)


def test_a_conflict_of_the_newest_report_keeps_the_state_and_an_older_one_does_not_matter(boss, share):
    # guard: unscoped-ok: test
    v2 = MonthlyReport.objects.get(client=share.client)

    def claim(version: int) -> None:
        # guard: unscoped-ok: test
        MonthlyReportCandidate.objects.create(
            client=share.client, server=share.server, period=PERIOD, version=version, payload=b"{}",
            payload_sha256=f"{version}" * 64, signature=b"\0" * 64, signer=v2.signer, received_at=timezone.now(),
        )  # fmt: skip

    claim(2)
    corrected(share, 3, 270_000)
    assert numbers(boss, share.bill) == ("open", 3_000)
    sold(share, 4, 210_000)
    claim(4)
    find(share)
    assert numbers(boss, share.bill) == ("open", 3_000)  # v4 would clear it, but which v4?


# --- the lines' own terms ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "minor", "expected"),
    [
        ({"model": "hybrid", "minimum_minor": 12_000}, 230_000, None),  # 11 500: still the minimum
        ({"model": "hybrid", "minimum_minor": 12_000}, 270_000, 1_500),  # 13 500 against the minimum
        ({"cap_minor": 11_000}, 270_000, 500),  # up to the cap only
        ({"cap_minor": 10_000}, 270_000, None),  # the cap was reached already
        ({}, 150_000, -3_000),  # downwards
    ],
)
def test_the_minimum_and_the_cap_of_a_share_apply(boss, clock, changes, minor, expected):
    platform = contracted(boss, clock, commission={**FIVE_PERCENT, **changes})
    sold(platform, 1, 210_000)
    bill = issued(boss, clock, platform)
    corrected(platform, 2, minor)
    row = shown(boss, bill)
    assert (row and row["difference_minor"]) == expected and is_alerting() is (expected is not None)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [({"minimum_minor": 7_000}, None), ({"minimum_minor": 5_000}, 1_000), ({"cap_minor": 5_000}, 1_000)],
)
def test_the_minimum_and_the_cap_of_an_order_fee_apply(boss, platform, per_order, changes, expected):
    bill = per_order(2, **changes)
    late(platform, event(3, occurred_at=JAN))
    row = shown(boss, bill)
    assert (row and row["difference_minor"]) == expected


def test_each_line_keeps_its_own_days_and_contract_version(boss, clock):
    platform = contracted(boss, clock, commission=FIVE_PERCENT)
    contract = boss.get(f"/api/finance/contracts/?client={platform.client.pk}").json()["results"][0]
    said = terms(model="percent", rate_bp=1_000, minimum_minor=None)
    assert add_version(boss, clock, contract, starts_on="2027-01-16", commission_terms=said).status_code == 200

    def days(first: int, second: int) -> list:
        row = {"currency": "XXX", "method": "CARD", "paid_count": 1}
        return [{**row, "day": "2027-01-15", "paid_minor": first}, {**row, "day": "2027-01-16", "paid_minor": second}]

    first = report(platform, days=days(100_000, 100_000))
    bill = issued(boss, clock, platform)
    # a version that starts later changes nothing of January
    contract = boss.get(f"/api/finance/contracts/?client={platform.client.pk}").json()["results"][0]
    assert add_version(boss, clock, contract, starts_on="2027-02-01", commission_terms=PER_ORDER).status_code == 200
    first.state = "superseded"
    first.save(update_fields=["state", "updated_at"])
    report(platform, version=2, days=days(140_000, 90_000))
    find(platform)
    row = shown(boss, bill)
    assert (row["invoiced"]["commission_minor"], row["now"]["commission_minor"]) == (15_000, 7_000 + 9_000)
    assert row["now"]["sales_minor"] == 230_000


def test_another_currency_is_never_compared(boss, share):
    sold(share, 3, 270_000)
    # guard: unscoped-ok: test
    newest = MonthlyReport.objects.get(client=share.client, version=3)
    newest.state = "superseded"
    newest.save(update_fields=["state", "updated_at"])
    row = {"method": "CARD", "paid_count": 1, "day": "2027-01-05"}
    days = [{**row, "currency": "XXX", "paid_minor": 270_000}, {**row, "currency": "XTS", "paid_minor": 5_000}]
    report(share, version=4, days=days, currencies=[{"currency": code, "exponent": 2} for code in ("XTS", "XXX")])
    find(share)
    assert rows() == 0


def test_totals_that_do_not_match_the_events_keep_the_state(boss, platform, per_order):
    bill = per_order(2)
    hold(platform, event(3, occurred_at=JAN))
    snapshot(platform, generated_at=LATER, wrong=1)
    find(platform)
    assert rows() == 0
    late(platform, generated_at=LATER + timedelta(hours=1))
    assert numbers(boss, bill) == ("open", FEE)


# --- never twice ------------------------------------------------------------------------------------------------------


def test_a_reversal_alone_is_no_correction(boss, platform, per_order):
    bill = per_order(2)
    late(platform, back(3, 1))
    assert rows() == 0 and boss.get(path(bill.pk)).json()["order_credits"]["open_minor"] == FEE


@pytest.mark.parametrize("credited_first", [False, True])
def test_a_reversal_together_with_an_addition(boss, clock, platform, per_order, credited_first):
    bill = per_order(2)
    hold(platform, back(3, 1))
    if credited_first:
        assert issue(boss, clock, month_draft(platform, FEBRUARY)).status_code == 200
    late(platform, event(4, occurred_at=JAN))
    row = shown(boss, bill)
    # 2 invoiced, 1 of them given back by itself, 1 added: the same total, and still 20.00 nobody asked for
    assert row["now"] == {"sales_minor": None, "orders": 2, "commission_minor": 2 * FEE}
    assert (row["order_credits_minor"], row["difference_minor"]) == (-FEE, FEE)


def test_the_cap_with_a_reversal_and_an_addition_adds_up(boss, platform, per_order):
    bill = per_order(3, cap_minor=5_000)
    late(platform, back(4, 1), back(5, 2), event(6, occurred_at=JAN), event(7, occurred_at=JAN))
    row = shown(boss, bill)
    # billed 5 000 (the cap); without two orders 2 000, so 3 000 comes back; with the two added ones the cap again
    assert (row["order_credits_minor"], row["now"]["commission_minor"], row["difference_minor"]) == (
        -3_000,
        5_000,
        3_000,
    )


def test_an_order_reversed_and_paid_again_in_its_month_is_no_addition(platform, per_order):
    per_order(2)
    late(platform, back(3, 1, JAN), event(4, occurred_at=JAN, order_ref="ORD-1"))
    assert rows() == 0


def test_an_order_another_invoice_billed_is_no_addition(boss, clock, platform, per_order):
    bill = per_order(2)
    hold(platform, event(3, occurred_at=JAN))
    february = month_draft(platform, FEBRUARY)
    assert issue(boss, clock, february).status_code == 200
    line = InvoiceLine.objects.get(invoice=february, kind="commission")  # guard: unscoped-ok: test
    BilledOrder.objects.create(line=line, event=SalesEvent.objects.get(seq=3))  # guard: unscoped-ok: test
    late(platform)
    assert rows() == 0 and shown(boss, bill) is None


def test_an_invoice_from_before_its_orders_were_recorded_compares_the_whole_count(
    boss, platform, per_order, monkeypatch
):
    with monkeypatch.context() as old:
        old.setattr(BilledOrder.objects, "bulk_create", lambda *a, **k: [])
        bill = per_order(3)
    late(platform, back(4, 1), back(5, 2), event(6, occurred_at=JAN))
    row = shown(boss, bill)
    assert (row["now"]["orders"], row["order_credits_minor"], row["difference_minor"]) == (2, 0, -FEE)


# --- the alert --------------------------------------------------------------------------------------------------------


def test_one_alert_per_invoice_for_its_managers_without_an_amount(boss, clock, share):
    sign_in(clock, "finance.reader@example.test", {"finance.view": "all", "clients.business_metrics": "all"})
    only = sign_in(clock, "finance.manager@example.test", {"finance.manage": "all"})
    corrected(share, 3, 270_000)
    for _ in range(3):
        tasks.check_invoice_corrections()
        find(share)
    (alert,) = alerts_of()
    assert (alert.audience, alert.severity, alert.times_seen) == ("finance.manage", "warning", 1)
    assert share.client.name in alert.text and "2027-01" in alert.text and share.bill.number not in alert.text
    assert alert.link == f"/finance/contracts/{share.client.pk}" and rows() == 1
    # guard: unscoped-ok: test
    sent = Notification.objects.filter(alert=alert).values_list("channel", "recipient__email")
    assert sorted(sent) == [("email", "finance.boss@example.test"), ("email", "finance.manager@example.test")]
    (row,) = only.get("/api/alerts/").json()["results"]
    assert row["kind"] == corrections.KIND

    corrected(share, 4, 310_000)  # more new data while it is open: the same alert
    (alert,) = alerts_of()
    assert alert.times_seen == 2 and Notification.objects.filter(alert=alert).count() == 2  # guard: unscoped-ok: test
    for number in ("3000", "5000", "270000", "310000", "13500", "15500", "3,000"):
        assert number not in alert.text


def test_it_closes_by_itself_when_the_difference_is_gone(boss, share):
    corrected(share, 3, 270_000)
    corrected(share, 4, 210_000)
    assert numbers(boss, share.bill) == ("cleared", 0) and not is_alerting()
    assert boss.get(LIST).json()["results"] == []
    assert len(boss.get(f"{LIST}?state=cleared").json()["results"]) == 1
    corrected(share, 5, 230_000)
    assert numbers(boss, share.bill) == ("open", 1_000) and is_alerting() and rows() == 3


# --- the beat ---------------------------------------------------------------------------------------------------------


def test_the_beat_finds_what_no_ingest_saw_once_and_without_a_lock_when_nothing_changed(
    boss, share, django_assert_max_num_queries
):
    assert corrections.evaluate_all() == 0
    sold(share, 3, 270_000)
    assert corrections.evaluate_all() == 1
    assert numbers(boss, share.bill) == ("open", 3_000)
    with django_assert_max_num_queries(12) as seen:
        assert corrections.evaluate_all() == 0
    assert not any("FOR " in query["sql"] and "UPDATE" in query["sql"] for query in seen.captured_queries)
    entry = settings.CELERY_BEAT_SCHEDULE["finance-invoice-corrections"]
    assert entry["task"] == "finance.tasks.check_invoice_corrections" and entry["schedule"] == 15 * 60


def test_the_beat_reads_no_invoice_issued_from_the_newest_data(share, django_assert_max_num_queries):
    with django_assert_max_num_queries(5):
        assert corrections.evaluate_all() == 0


def test_the_beat_finds_an_order_whose_totals_matched_later(boss, platform, per_order):
    bill = per_order(2)
    hold(platform, event(3, occurred_at=JAN))
    snapshot(platform, generated_at=LATER)
    tasks.check_invoice_corrections()
    assert numbers(boss, bill) == ("open", FEE)


# --- a finding that fails -------------------------------------------------------------------------------------------


NEWER = [{"day": "2027-01-05", "currency": "XXX", "method": "CARD", "paid_count": 4, "paid_minor": 270_000}]


def no_amount_logged(caplog, invoice) -> bool:
    (line,) = [row for row in caplog.records if row.name == "finance.corrections"]
    text = line.getMessage()
    return str(invoice.pk) in text and "270000" not in text and "13500" not in text and line.exc_info is None


@pytest.mark.parametrize("broken", ["figures_of", "clear_details", "the_row"])
def test_an_error_in_a_finding_never_refuses_the_report(boss, share, client, monkeypatch, caplog, broken):
    monkeypatch.setattr(monthly, "_now", lambda: datetime(2027, 2, 4, 9, tzinfo=UTC))

    def fail(*_args, **_kwargs):
        raise KeyError("270000 is not a message to log: 13500")

    with monkeypatch.context() as bad:
        if broken == "figures_of":
            bad.setattr(corrections, "figures_of", fail)
        elif broken == "clear_details":  # after the row and the alert were written
            bad.setattr(corrections, "_ids", fail)
        else:  # the database refuses the row: its message holds the figures
            bad.setattr(
                corrections.Figures,
                "numbers",
                lambda self: {"invoiced_minor": 1, "now_minor": 270_000, "difference_minor": 13_500},
            )
        response = share.send(client, share.report("2027-01", 3, days=NEWER))
    assert response.status_code == 204
    # guard: unscoped-ok: test
    kept = MonthlyReport.objects.get(client=share.client, state="accepted")
    (audited,) = events("finance.monthly_report_accepted")
    assert kept.version == 3 and audited.details["report_id"] == str(kept.pk)
    # nothing of the failed finding is left, not even in the audit log
    assert rows() == 0 and alerts_of() == [] and events("alert.opened") == []
    assert events("finance.invoice_correction_found") == [] and no_amount_logged(caplog, share.bill)

    tasks.check_invoice_corrections()
    assert numbers(boss, share.bill) == ("open", 3_000) and is_alerting()


def test_the_databases_own_trouble_reaches_the_caller(share, monkeypatch):
    def deadlock(*_args):
        raise OperationalError("deadlock detected")

    monkeypatch.setattr(corrections, "figures_of", deadlock)
    with pytest.raises(OperationalError):
        find(share)


def test_one_invoice_that_fails_does_not_stop_the_beat(boss, clock, share, monkeypatch, caplog):
    other = contracted(boss, clock, commission=FIVE_PERCENT)
    sold(other, 1, 210_000)
    other.bill = issued(boss, clock, other)
    for one in (share, other):
        sold(one, 3, 270_000)
    first, second = sorted((share, other), key=lambda one: one.bill.pk)  # the beat's order
    real = corrections.figures_of

    def figures_of(invoice, lines):
        if invoice.pk == first.bill.pk:
            raise KeyError("model")
        return real(invoice, lines)

    with monkeypatch.context() as bad:
        bad.setattr(corrections, "figures_of", figures_of)
        assert corrections.evaluate_all() == 1
    assert shown(boss, first.bill) is None and numbers(boss, second.bill) == ("open", 3_000)
    assert no_amount_logged(caplog, first.bill)
    assert corrections.evaluate_all() == 1 and numbers(boss, first.bill) == ("open", 3_000)


# --- settled ----------------------------------------------------------------------------------------------------------


def test_settled_by_an_adjustment_and_a_second_correction_counts_only_the_rest(boss, clock, share):
    corrected(share, 3, 270_000)
    row = adjusted(boss, clock, share, 3_000)
    response = close(boss, clock, share.bill, "settled", adjustment=str(row.pk))
    assert response.status_code == 200, response.content
    said = response.json()["correction"]
    assert (
        said["state"] == "settled"
        and said["version"] == 2
        and said["closed"]["adjustment"] == {"id": str(row.pk), "amount_minor": 3_000}
    )
    assert said["closed"]["by"] == str(boss.user.pk) and said["closed"]["reason"] is None
    assert not is_alerting()
    find(share)
    tasks.check_invoice_corrections()
    assert rows() == 1  # nothing new

    corrected(share, 4, 310_000)
    again = shown(boss, share.bill)
    assert (again["state"], again["settled_minor"], again["difference_minor"]) == ("open", 3_000, 2_000)
    assert again["version"] == 3 and is_alerting() and len(alerts_of()) == 2
    assert answer(close(boss, clock, share.bill, "settled", adjustment=str(row.pk))) == (409, "document_too_old")

    corrected(share, 5, 210_000)  # back to what was invoiced: what was settled is too much now
    assert numbers(boss, share.bill) == ("open", -3_000)


def test_settled_by_a_credit_note_when_too_much_was_invoiced(boss, clock, share):
    corrected(share, 3, 150_000)
    assert numbers(boss, share.bill) == ("open", -3_000)
    assert credit(boss, clock, share.bill, 3_000).status_code == 201
    note = CreditNote.objects.get()  # guard: unscoped-ok: test
    said = close(boss, clock, share.bill, "settled", credit_note=str(note.pk)).json()["correction"]
    assert said["closed"]["credit_note"] == {"id": str(note.pk), "number": note.number, "amount_minor": 3_000}
    find(share)
    assert numbers(boss, share.bill)[0] == "settled"


def test_the_document_must_fit(boss, clock, share):
    early = adjusted(boss, clock, share, 3_000)
    corrected(share, 3, 270_000)
    other = contracted(boss, clock)
    theirs = adjusted(boss, clock, other, 3_000)
    below = adjusted(boss, clock, share, -3_000)
    assert credit(boss, clock, share.bill, 100).status_code == 201
    note = CreditNote.objects.get()  # guard: unscoped-ok: test
    boss.step_up(clock, PURPOSE)
    missing = "00000000-0000-4000-8000-000000000000"
    for said, expected in (
        ({}, (400, "document_required")),
        ({"adjustment": str(below.pk), "credit_note": str(note.pk)}, (400, "document_required")),
        ({"adjustment": str(below.pk), "reason": "x"}, (400, "document_required")),
        ({"adjustment": missing}, (400, "unknown_document")),
        ({"adjustment": str(theirs.pk)}, (400, "unknown_document")),
        ({"adjustment": str(early.pk)}, (409, "document_too_old")),
        ({"adjustment": str(below.pk)}, (409, "document_wrong_direction")),
        ({"credit_note": str(note.pk)}, (409, "document_wrong_direction")),
    ):
        assert answer(close(boss, clock, share.bill, "settled", step_up=False, **said)) == expected
    assert not CorrectionClosing.objects.exists()  # guard: unscoped-ok: test
    fits = adjusted(boss, clock, share, 2_900)  # another amount than the difference is the person's decision
    said = close(boss, clock, share.bill, "settled", adjustment=str(fits.pk)).json()["correction"]
    assert (said["difference_minor"], said["closed"]["adjustment"]["amount_minor"]) == (3_000, 2_900)
    viewer = sign_in(clock, "finance.reader@example.test", {"finance.view": "all"})
    closed = shown(viewer, share.bill)["closed"]  # its id would find the amount on the invoice that charges it
    assert closed["adjustment"] is None and closed["credit_note"] is None and closed["outcome"] == "settled"
    assert str(fits.pk) not in json.dumps(shown(viewer, share.bill))


def test_a_document_settles_one_correction_and_not_a_note_for_reversed_orders(boss, clock, platform, per_order):
    bill = per_order(3)
    late(platform, event(4, occurred_at=JAN))
    first = adjusted(boss, clock, platform, FEE)
    assert close(boss, clock, bill, "settled", adjustment=str(first.pk)).status_code == 200
    late(platform, back(5, 4), back(6, 1), generated_at=LATER + timedelta(hours=1))
    # the added order is reversed too: what was settled for it is too much; ORD-1 comes back by itself
    row = shown(boss, bill)
    assert (row["difference_minor"], row["order_credits_minor"], row["settled_minor"]) == (-FEE, -FEE, FEE)
    assert credit(boss, clock, bill, FEE, for_reversed_orders=True).status_code == 201
    note = CreditNote.objects.get()  # guard: unscoped-ok: test
    refused = close(boss, clock, bill, "settled", credit_note=str(note.pk))
    assert answer(refused) == (409, "document_for_orders")


# --- dismissed --------------------------------------------------------------------------------------------------------


def test_a_dismissal_and_then_a_new_correction(boss, clock, share):
    corrected(share, 3, 270_000)
    boss.step_up(clock, PURPOSE)
    assert answer(close(boss, clock, share.bill, step_up=False, reason=" ")) == (400, "reason_required")
    said = close(boss, clock, share.bill, step_up=False, reason="Too small to ask for").json()["correction"]
    assert (said["state"], said["closed"]["reason"]) == ("dismissed", "Too small to ask for")
    viewer = sign_in(clock, "finance.reader@example.test", {"finance.view": "all"})
    assert "Too small" not in json.dumps(shown(viewer, share.bill)["closed"])  # a reason may name the amount
    assert not is_alerting()
    corrected(share, 4, 270_000)  # a newer report with the same numbers
    tasks.check_invoice_corrections()
    assert rows() == 1 and boss.get(LIST).json()["results"] == []
    assert len(boss.get(f"{LIST}?state=dismissed").json()["results"]) == 1

    corrected(share, 5, 310_000)
    assert numbers(boss, share.bill) == ("open", 5_000)  # all of it: nothing was settled
    assert is_alerting() and shown(boss, share.bill)["closed"] is None


def test_a_dismissal_is_not_opened_by_a_reversal_that_is_credited_by_itself(boss, clock, platform, per_order):
    bill = per_order(2)
    late(platform, event(3, occurred_at=JAN))
    assert close(boss, clock, bill).status_code == 200
    late(platform, back(4, 1), generated_at=LATER + timedelta(hours=1))
    assert numbers(boss, bill) == ("dismissed", FEE) and rows() == 1


# --- void -------------------------------------------------------------------------------------------------------------


def test_a_void_ends_it_and_the_months_new_invoice_starts_clean(boss, clock, share):
    corrected(share, 3, 270_000)
    assert void(boss, clock, share.bill).status_code == 200
    assert not is_alerting() and shown(boss, share.bill) is None and boss.get(LIST).json()["results"] == []
    assert answer(close(boss, clock, share.bill)) == (409, "correction_not_open")
    find(share)
    again = issued(boss, clock, share)
    find(share)
    tasks.check_invoice_corrections()
    assert again.total_minor == 313_500 and shown(boss, again) is None and rows() == 1


def test_what_was_settled_for_a_voided_invoice_is_not_asked_again(boss, clock, share):
    corrected(share, 3, 270_000)
    row = adjusted(boss, clock, share, 3_000)
    assert close(boss, clock, share.bill, "settled", adjustment=str(row.pk)).status_code == 200
    assert issue(boss, clock, of(share.client, "XXX", FEBRUARY)).status_code == 200  # the 30.00 is charged
    assert void(boss, clock, share.bill).status_code == 200
    again = issued(boss, clock, share)  # and is in January's new invoice too
    tasks.check_invoice_corrections()
    assert numbers(boss, again) == ("open", -3_000)


# --- who sees and decides ---------------------------------------------------------------------------------------------


def test_reading_and_hiding_follow_the_invoice(boss, clock, share):
    corrected(share, 3, 270_000)
    viewer = sign_in(clock, "finance.reader@example.test", {"finance.view": "all"})
    row = shown(viewer, share.bill)
    figures = ("invoiced", "now", "order_credits_minor", "settled_minor", "difference_minor")
    assert row["figures"] == "hidden" and [row[key] for key in figures] == [None] * 5 and row["state"] == "open"
    (listed,) = viewer.get(LIST).json()["results"]
    assert [listed[key] for key in figures] == [None] * 5 and "270000" not in json.dumps(listed)
    nobody = sign_in(clock, "finance.nobody@example.test", {"clients.business_metrics": "all", "clients.view": "all"})
    assert nobody.get(LIST).status_code == 403
    for query, status in (("state=odd", 400), ("client=odd", 400), ("offset=-1", 400), ("state=settled", 200)):
        assert boss.get(f"{LIST}?{query}").status_code == status
    assert len(boss.get(f"{LIST}?client={share.client.pk}").json()["results"]) == 1
    other = contracted(boss, clock)
    assert boss.get(f"{LIST}?client={other.client.pk}").json()["results"] == []


def test_closing_needs_the_permissions_a_step_up_and_the_version(boss, clock, share):
    corrected(share, 3, 270_000)
    target = path(share.bill.pk, "correction/close")
    for name, held in (
        ("one", {"finance.view": "all", "clients.business_metrics": "all"}),
        ("two", {"finance.manage": "all"}),
    ):
        actor = sign_in(clock, f"finance.{name}@example.test", held)
        assert actor.send("post", target, {"anything": 1}).status_code == 403
        assert (
            actor.send("post", path("00000000-0000-4000-8000-000000000000", "correction/close"), {}).status_code == 403
        )
    assert {event.outcome for event in events("finance.invoice_correction_closed")} == {"refused"}
    bare = boss.send("post", target, {"outcome": "dismissed", "reason": "x", "version": 1})
    assert bare.status_code == 403 and bare.json()["purpose"] == PURPOSE
    boss.step_up(clock, PURPOSE)
    assert boss.send("post", target, {"outcome": "dismissed", "reason": "x"}).status_code == 428
    assert boss.send("post", target, {"outcome": "odd", "version": 1}).status_code == 400
    corrected(share, 4, 310_000)
    stale = boss.send("post", target, {"outcome": "dismissed", "reason": "x", "version": 1})
    assert answer(stale) == (409, "stale_version") and stale.json()["version"] == 2
    assert close(boss, clock, share.bill, step_up=False).status_code == 200  # the refusals kept the proof
    assert answer(close(boss, clock, share.bill)) == (409, "correction_not_open")


def test_the_audit_log_has_no_amount_and_no_reason(boss, clock, share):
    corrected(share, 3, 270_000)
    assert close(boss, clock, share.bill, reason="Agreed on 3000 less").status_code == 200
    (found,) = events("finance.invoice_correction_found")
    row = InvoiceCorrection.objects.get()  # guard: unscoped-ok: test
    ids = {
        "correction_id": str(row.pk), "invoice_id": str(share.bill.pk), "client_id": str(share.client.pk),
        "number": share.bill.number, "period": "2027-01",
    }  # fmt: skip
    assert found.details == {
        **ids, "differs": True, "report_id": str(row.report_id), "report_version": 3, "sales_totals_id": None,
    }  # fmt: skip
    (closed,) = events("finance.invoice_correction_closed")
    assert closed.actor_id == boss.user.pk and closed.details == {
        **ids, "closing_id": str(row.closing.pk), "outcome": "dismissed", "reason_given": True,
    }  # fmt: skip


# --- the database ----------------------------------------------------------------------------------------------------


def test_nothing_is_changed_or_deleted(boss, clock, share):
    corrected(share, 3, 270_000)
    assert close(boss, clock, share.bill).status_code == 200
    row = InvoiceCorrection.objects.get()  # guard: unscoped-ok: test
    for held in (row, row.closing):
        every = type(held).objects.all()  # guard: unscoped-ok: test
        for change in (held.save, held.delete, every.delete, lambda every=every: every.update(created_at=None)):
            with pytest.raises(InvoiceChangeError):
                change()

    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")  # else a TRUNCATE stops at this test's own pending checks
    for sql in (
        "UPDATE finance_invoicecorrection SET created_at = now()",
        "DELETE FROM finance_invoicecorrection",
        "TRUNCATE finance_invoicecorrection CASCADE",
        "UPDATE finance_correctionclosing SET created_at = now()",
        "DELETE FROM finance_correctionclosing",
        "TRUNCATE finance_correctionclosing CASCADE",
    ):
        with pytest.raises(DatabaseError, match="immutable"), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql)


def test_the_database_checks_a_decision_whoever_writes_it(boss, clock, share):
    early = adjusted(boss, clock, share, 3_000)
    corrected(share, 3, 270_000)
    corrected(share, 4, 310_000)
    below = adjusted(boss, clock, share, -1)
    first, newest = InvoiceCorrection.objects.order_by("number")  # guard: unscoped-ok: test

    def write(row, **said):
        # guard: unscoped-ok: test
        CorrectionClosing.objects.create(correction=row, closed_by=boss.user, closed_at=timezone.now(), **said)

    for row, said in (
        (first, {"outcome": "dismissed", "reason": "x"}),  # not the newest
        (newest, {"outcome": "dismissed"}),
        (newest, {"outcome": "settled"}),
        (newest, {"outcome": "settled", "adjustment": early}),
        (newest, {"outcome": "settled", "adjustment": below}),
    ):
        with pytest.raises(DatabaseError), transaction.atomic():
            write(row, **said)
    for number, extra in ((2, 0), (4, 0), (3, 1)):  # taken, skipped, and figures that do not add up
        with pytest.raises(DatabaseError), transaction.atomic():
            # guard: unscoped-ok: test
            InvoiceCorrection.objects.create(
                invoice=share.bill, number=number, invoiced_minor=1, now_minor=3 + extra,
                difference_minor=2, since=timezone.now(), found_at=timezone.now(),
            )  # fmt: skip


def test_the_columns_with_a_default_have_it_in_the_database_and_older_tables_are_as_they_were(boss, share):
    """A release that does not know a column can still insert: the defaults are the database's. The release before this
    one writes to neither table, and this migration adds no column to any other."""
    # guard: unscoped-ok: test
    now, number = timezone.now(), InvoiceCorrection.objects.count() + 1
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO finance_invoicecorrection (id, created_at, updated_at, invoice_id, number, "
            "invoiced_minor, now_minor, difference_minor, since, found_at) "
            "VALUES (gen_random_uuid(), %s, %s, %s, %s, 1, 3, 2, %s, %s) RETURNING order_credits_minor, settled_minor",
            [now, now, share.bill.pk, number, now, now],
        )
        assert cursor.fetchone() == (0, 0)
        adjustment = "INSERT INTO finance_adjustment (id, created_at, updated_at, client_id, amount_minor, currency, "
        cursor.execute(
            adjustment + "reason, service, created_by_id) VALUES (gen_random_uuid(), %s, %s, %s, 5, 'XXX', 'x', 'lms', "
            "%s) RETURNING amount_minor",
            [now, now, share.client.pk, boss.user.pk],
        )
        assert cursor.fetchone() == (5,)


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_two_people_closing_at_once_decide_once(boss, clock, share):
    corrected(share, 3, 270_000)
    row = adjusted(boss, clock, share, 3_000)
    second = sign_in(clock, "finance.second@example.test", MANAGER)
    said = (
        (boss, {"outcome": "settled", "adjustment": str(row.pk)}),
        (second, {"outcome": "dismissed", "reason": "Not worth it"}),
    )
    for actor, _body in said:
        actor.step_up(clock, PURPOSE)
    start, answers = threading.Barrier(2), [None, None]

    def run(index, actor, body):
        try:
            start.wait(timeout=20)
            answers[index] = answer(actor.send("post", path(share.bill.pk, "correction/close"), {"version": 1, **body}))
        finally:
            close_old_connections()
            connection.close()

    threads = [threading.Thread(target=run, args=(i, *one)) for i, one in enumerate(said)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert sorted(answers, key=str) == [(200, None), (409, "stale_version")]
    assert CorrectionClosing.objects.count() == 1  # guard: unscoped-ok: test
    assert len([e for e in events("finance.invoice_correction_closed") if e.outcome == "success"]) == 1
