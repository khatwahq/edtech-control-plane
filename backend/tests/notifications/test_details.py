"""The typed fields of an alert (``notifications.details``): read from the objects now, by the reader's permission;
the invoice's days and hidden total by finance's own rules; ``subject_name`` on the alerts API (AL2). Neutral names,
made-up amounts in ``XXX``."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.db import connection
from django.test.utils import CaptureQueriesContext

from expenses import alert_details as vendor_details
from expenses import reminders
from expenses.models import Vendor
from finance import alert_details as finance_details
from finance import invoices, overdue
from notifications import details, services
from notifications.models import Alert
from tests.accounts.test_today import TODAY, _overdue_invoice
from tests.currencies import placeholder_currencies  # noqa: F401  (autouse)
from tests.fleet.conftest import make_client, make_server

from .conftest import sign_in

pytestmark = pytest.mark.django_db
INBOX = "/api/inbox/"
FINANCE = {"finance.view": "all"}


@pytest.fixture(autouse=True)
def _same_day(monkeypatch):
    for module in (finance_details, vendor_details):
        monkeypatch.setattr(module, "cairo_today", lambda: TODAY)


@pytest.fixture
def boss(db, clock):
    return sign_in(clock, "boss@example.test", owner=True)


def only(actor, path: str = INBOX) -> dict:
    (row,) = actor.get(path).json()["results"]
    return row


def raise_overdue(invoice, proposal_days: int = 99) -> None:
    overdue.raise_alerts(invoice, today=TODAY, proposal_days=proposal_days)


def test_a_server_alert_names_the_server_and_its_client_to_a_server_reader_only(clock):
    client = make_client(name="Bluebird Tutors")
    server = make_server(label="bluebird-staging-1", client=client)
    services.open_alert("health.down", "critical", subject_type="server", subject_id=server.pk, text="It is down.")
    reader = sign_in(clock, "servers@example.test", {"alerts.view": "all", "servers.view": "all"})
    row = only(reader)
    assert row["server"] == {"id": str(server.pk), "name": "bluebird-staging-1"}
    assert row["client"] == {"id": str(client.pk), "name": "Bluebird Tutors"}
    assert row["subject_name"] == "bluebird-staging-1" == only(reader, "/api/alerts/")["subject_name"]
    assert row["invoice"] is row["vendor"] is row["period"] is None

    type(server).objects.filter(pk=server.pk).update(label="bluebird-live-1")
    assert only(reader)["subject_name"] == "bluebird-live-1"  # as it is now, not as it was

    reader.role.grants.filter(permission="servers.view").delete()
    row = only(reader)
    assert row["server"] is row["client"] is row["subject_name"] is None
    alert = only(reader, "/api/alerts/")
    assert alert["subject_name"] is None and alert["subject_id"] == str(server.pk)


def test_a_client_alert_names_the_client_and_a_panel_alert_or_a_missing_object_nothing(clock):
    client = make_client(name="Bluebird Tutors")
    reader = sign_in(clock, "clients@example.test", {"alerts.view": "all", "clients.view": "all"})
    alert = services.open_alert("features.hold", "critical", subject_type="client", subject_id=client.pk, text="x")
    assert only(reader)["subject_name"] == "Bluebird Tutors" and only(reader)["server"] is None
    assert reader.get(f"/api/alerts/{alert.pk}/").json()["subject_name"] == "Bluebird Tutors"
    services.resolve_alert(alert.dedupe)
    services.open_alert("panel.update_failed", "warning", subject_type="panel", text="x")
    assert only(reader)["subject_name"] is None
    services.resolve_alert("panel.update_failed:panel:-")
    services.open_alert("health.down", "warning", subject_type="server", subject_id=alert.pk, text="x")
    assert only(reader)["subject_name"] is None


def test_an_overdue_invoice_has_its_fields_and_finances_own_days(boss, clock, monkeypatch):
    invoice = _overdue_invoice(boss, clock, commission=True, days=13)
    raise_overdue(invoice)
    accountant = sign_in(clock, "accountant@example.test", FINANCE)
    row = only(accountant)
    assert (row["kind"], row["category"], row["period"]) == ("finance.invoice_overdue", "money", "2027-01")
    assert row["client"] == {"id": str(invoice.client_id), "name": invoice.client.name}  # by finance.view alone
    assert row["subject_name"] == invoice.client.name
    expected = {
        "id": str(invoice.pk),
        "number": "INV-2027-0001",
        "status": "overdue",
        "line_kinds": ["base_fee", "commission"],
        "due_on": (TODAY - timedelta(days=13)).isoformat(),
        "days_late": 13,
        "currency": "XXX",
        "exponent": 2,
        "total_minor": None,  # it would tell the client's sales
        "commission": "hidden",
    }
    assert row["invoice"] == expected
    assert next(r for r in boss.get(INBOX).json()["results"] if r["invoice"])["invoice"] == {
        **expected,
        "total_minor": 1_234,
        "commission": "shown",
    }
    monkeypatch.setattr(invoices, "days_overdue", lambda row, today=None: 0)  # whatever finance answers is shown
    assert only(accountant)["invoice"]["days_late"] == 0


def test_an_invoice_without_commission_shows_its_total_and_the_proposal_has_the_same_fields(boss, clock):
    raise_overdue(_overdue_invoice(boss, clock, days=40), proposal_days=30)
    accountant = sign_in(clock, "accountant@example.test", FINANCE)
    invoice = only(accountant)["invoice"]
    assert (invoice["total_minor"], invoice["commission"]) == (1_234, "none")
    rows = {row["kind"]: row for row in boss.get(INBOX).json()["results"]}
    assert rows["finance.suspension_proposal"]["invoice"] == invoice


def test_a_report_alert_names_its_month(boss, clock):
    invoice = _overdue_invoice(boss, clock)  # a client with a contract
    services.open_alert(
        "finance.report_missing",
        "warning",
        subject_type="client",
        subject_id=invoice.client_id,
        text="x",
        dedupe=f"finance.report_missing:{invoice.client_id}:2026-12",
        audience="finance.view",
    )
    row = only(sign_in(clock, "accountant@example.test", FINANCE))
    assert (row["period"], row["invoice"], row["subject_name"]) == ("2026-12", None, invoice.client.name)


def test_a_vendor_reminder_names_the_vendor_and_the_days_while_it_is_open(boss, clock):
    vendor = Vendor.objects.create(name="Example Hosting", created_by=boss.user)
    due = TODAY - timedelta(days=4)
    reminders._open(vendor, due, True)
    reader = sign_in(clock, "ledger@example.test", {"finance.expenses.view": "all"})
    row = only(reader)
    assert row["vendor"] == {"id": str(vendor.pk), "name": "Example Hosting", "due_on": due.isoformat(), "days_late": 4}
    assert row["subject_name"] is None and row["category"] == "money"
    services.resolve_alert(reminders.dedupe(vendor.pk, due))
    assert only(reader, f"{INBOX}?state=cleared")["vendor"]["days_late"] == 0


def test_the_invoices_of_a_page_are_read_together(boss, clock):
    accountant = sign_in(clock, "accountant@example.test", FINANCE)

    def queries() -> int:
        with CaptureQueriesContext(connection) as captured:
            assert accountant.get(INBOX).status_code == 200
        return len(captured)

    raise_overdue(_overdue_invoice(boss, clock, n=1))
    accountant.get(INBOX)
    one = queries()
    for n in (2, 3, 4):
        raise_overdue(_overdue_invoice(boss, clock, n=n))
    assert queries() == one and accountant.get(INBOX).json()["count"] == 4


def test_a_dedupe_that_does_not_parse_gives_no_field_and_no_error(boss):
    for kind in ("finance.invoice_overdue", "finance.vendor_due"):
        services.open_alert(kind, "warning", subject_type="panel", text="x", dedupe=f"{kind}:odd")
    assert [row["invoice"] or row["vendor"] for row in boss.get(INBOX).json()["results"]] == [None, None]


def test_a_resolver_can_only_give_the_known_fields(boss, monkeypatch):
    services.open_alert("health.down", "warning", subject_type="panel", text="x")
    bad = details.Resolver("example", lambda user, held, alerts: {alerts[0].pk: {"amount": 1}}, None)
    monkeypatch.setattr(details, "_resolvers", [bad])
    with pytest.raises(ImproperlyConfigured):
        details.of(boss.user, {}, list(Alert.objects.all()))


def test_the_date_helpers_agree():
    assert vendor_details._parts(Alert(dedupe=reminders.dedupe(Vendor().pk, date(2027, 1, 2))))[1] == date(2027, 1, 2)
