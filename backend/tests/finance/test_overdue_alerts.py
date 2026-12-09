"""Overdue invoices: the day-1 warning and the suspension proposal (design/finance.md §4.5, §5, §7.3, §7.4; PR F6).

The warning goes to ``finance.view`` holders and Owners, the proposal to Owners alone (whatever anyone else holds);
both in-app and by email, never Telegram, never an amount; each once per invoice. A void or the credit note that covers
the rest clears both in its own transaction. An Owner dismisses the proposal with a reason and the alert's version (no
step-up); it returns after 7 days if the invoice is still overdue. Nothing in ``finance`` can suspend a client (an
import-linter contract, checked here on the real import graph). Neutral names, made-up numbers in ``XXX``; "today" is
fixed and moved by hand; no network (no Telegram row is ever written)."""

from __future__ import annotations

import json
import re
import tomllib
from datetime import date, timedelta
from pathlib import Path

import pytest
from django.core import mail
from django.db import DatabaseError, transaction

from finance import overdue
from finance.models import Invoice, ProposalDismissal
from fleet.models import Client
from notifications import services as alert_services
from notifications.models import OWNERS, Alert, Notification
from rbac import catalog

from . import test_invoices as kit
from .conftest import events, sign_in
from .test_invoices import BASE_FEE, contracted, credit, issued, path, void

# the invoice tests' fixtures, shared by name: "boss" (finance.manage, finance.view and the business numbers), "today"
# (Cairo's day, fixed and moved by hand) and the forgotten report keys
boss = kit.boss
today = kit.today
_forget_keys = kit._forget_keys

pytestmark = pytest.mark.django_db

DUE = date(2027, 2, 17)  # issued on 3 February with 14 days of terms
DAY_1 = DUE + timedelta(days=1)
ALERTS = "/api/alerts/"
SETTINGS = "/api/finance/settings/"


@pytest.fixture(autouse=True)
def _same_day(monkeypatch, today):
    monkeypatch.setattr(overdue, "cairo_today", lambda now=None: today["day"])


@pytest.fixture
def boss_owner(db, clock):
    return sign_in(clock, "owner.one@example.test", owner=True)


@pytest.fixture
def everything(db, clock):
    """Every permission of the catalog, at its widest scope, but not the Owner role."""
    return sign_in(clock, "not.an.owner@example.test", {p.key: p.widest for p in catalog.permissions()})


@pytest.fixture
def finance_reader(db, clock):
    return sign_in(clock, "finance.reader@example.test", {"finance.view": "all"})


@pytest.fixture
def operator(db, clock):
    return sign_in(clock, "operator@example.test", {"alerts.view": "all", "alerts.ack": "all"})


def overdue_invoice(boss, clock, today) -> Invoice:
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    assert invoice.due_on == DUE
    return invoice


def sweep(today, day: date) -> int:
    from finance import invoices

    today["day"] = day
    return invoices.sweep_overdue(day)


def alerts_of(kind: str) -> list[Alert]:
    return list(Alert.objects.filter(kind=kind).order_by("opened_at", "id"))  # guard: unscoped-ok: test


def the_one(kind: str) -> Alert:
    (alert,) = alerts_of(kind)
    return alert


def emails(alert: Alert) -> list[str]:
    rows = Notification.objects.filter(alert=alert, channel="email", event="opened")  # guard: unscoped-ok: test
    return sorted(rows.values_list("recipient__email", flat=True))


def telegram_rows() -> int:
    return Notification.objects.filter(channel="telegram").count()  # guard: unscoped-ok: test


def listed(actor) -> set[str]:
    response = actor.get(ALERTS)
    if response.status_code == 403:
        return set()
    assert response.status_code == 200, response.content
    return {row["kind"] for row in response.json()["results"]}


def set_proposal_days(boss, clock, days: int) -> None:
    boss.step_up(clock, "finance.settings")
    version = boss.get(SETTINGS).json()["version"]
    response = boss.send("patch", SETTINGS, {"overdue_proposal_days": days, "version": version})
    assert response.status_code == 200, response.content


def dismiss_path(alert: Alert) -> str:
    return f"/api/finance/suspension-proposals/{alert.pk}/dismiss/"


def dismiss(actor, alert: Alert, reason="Paying next week by agreement", version: int | None = -1):
    body: dict = {"reason": reason}
    if version == -1:
        version = Alert.objects.get(pk=alert.pk).version  # guard: unscoped-ok: test
    if version is not None:
        body["version"] = version
    return actor.send("post", dismiss_path(alert), body)


def amount_texts(amount: int) -> list[str]:
    """Every way the amount could be written: minor units, with a decimal point, with separators."""
    major, minor = divmod(amount, 100)
    return [str(amount), f"{major}.{minor:02d}", f"{major:,}", f"{major:,}.{minor:02d}", f"{amount:,}"]


# --- day 1 ------------------------------------------------------------------------------------------------------------


def test_day_one_opens_one_warning_for_finance_readers_and_owners_by_email_never_telegram(
    boss, boss_owner, finance_reader, operator, clock, today
):
    invoice = overdue_invoice(boss, clock, today)
    assert sweep(today, DUE) == 0 and alerts_of(overdue.OVERDUE_KIND) == []  # due today: not yet overdue
    assert sweep(today, DAY_1) == 1
    alert = the_one(overdue.OVERDUE_KIND)
    client_name = Client.objects.get(pk=invoice.client_id).name  # guard: unscoped-ok: test
    assert alert.text == f"Invoice INV-2027-0001 of {client_name} is overdue."
    assert alert.severity == "warning" and alert.audience == "finance.view"
    assert alert.subject_type == "client" and alert.subject_id == invoice.client_id
    assert alert.link == f"/finance/contracts/{invoice.client_id}"  # a page finance readers can open
    assert emails(alert) == sorted(
        ["finance.boss@example.test", "finance.reader@example.test", "owner.one@example.test"]
    )
    assert telegram_rows() == 0
    assert "finance.invoice_overdue" in listed(finance_reader) and "finance.invoice_overdue" in listed(boss_owner)
    assert "finance.invoice_overdue" not in listed(operator)  # an alert reader without finance.view never sees it


def test_the_warning_is_raised_once_per_invoice(boss, boss_owner, clock, today):
    overdue_invoice(boss, clock, today)
    sweep(today, DAY_1)
    sent = Notification.objects.count()  # guard: unscoped-ok: test
    for day in (DAY_1, DAY_1 + timedelta(days=1), DAY_1 + timedelta(days=5)):
        sweep(today, day)
    alert = the_one(overdue.OVERDUE_KIND)
    assert alert.resolved_at is None and alert.times_seen == 4
    assert Notification.objects.count() == sent  # guard: unscoped-ok: test  (seen again: nothing new sent)
    assert [e.details["kind"] for e in events("alert.opened")] == [overdue.OVERDUE_KIND]


def test_a_fully_credited_invoice_is_never_warned_about(boss, clock, today):
    invoice = overdue_invoice(boss, clock, today)
    assert credit(boss, clock, invoice, BASE_FEE).status_code == 201
    sweep(today, DAY_1 + timedelta(days=40))
    assert alerts_of(overdue.OVERDUE_KIND) == [] and alerts_of(overdue.PROPOSAL_KIND) == []


# --- the proposal -----------------------------------------------------------------------------------------------------


def test_the_proposal_comes_at_n_days_not_before_to_owners_only(boss, boss_owner, everything, clock, today):
    invoice = overdue_invoice(boss, clock, today)
    sweep(today, DUE + timedelta(days=29))
    assert alerts_of(overdue.PROPOSAL_KIND) == [] and events("finance.suspension_proposal_opened") == []
    sweep(today, DUE + timedelta(days=30))
    alert = the_one(overdue.PROPOSAL_KIND)
    client_name = Client.objects.get(pk=invoice.client_id).name  # guard: unscoped-ok: test
    assert alert.text == f"Consider suspending {client_name}: invoice INV-2027-0001 is 30 days overdue."
    assert alert.audience == OWNERS and alert.link == f"/clients/{invoice.client_id}"
    assert emails(alert) == ["owner.one@example.test"]  # not the finance boss, not the holder of every permission
    assert telegram_rows() == 0
    (event,) = events("finance.suspension_proposal_opened")
    assert event.details == {
        "invoice_id": str(invoice.pk),
        "client_id": str(invoice.client_id),
        "number": "INV-2027-0001",
        "days_overdue": 30,
        "alert_id": str(alert.pk),
    }
    sweep(today, DUE + timedelta(days=31))  # once per invoice
    assert the_one(overdue.PROPOSAL_KIND).pk == alert.pk and len(events("finance.suspension_proposal_opened")) == 1
    assert Client.objects.get(pk=invoice.client_id).status == "active"  # guard: unscoped-ok: test  (never automatic)


def test_n_is_read_from_settings_at_sweep_time(boss, clock, today):
    overdue_invoice(boss, clock, today)
    set_proposal_days(boss, clock, 10)
    sweep(today, DUE + timedelta(days=9))
    assert alerts_of(overdue.PROPOSAL_KIND) == []
    sweep(today, DUE + timedelta(days=10))
    assert "is 10 days overdue" in the_one(overdue.PROPOSAL_KIND).text


def test_a_longer_n_set_later_holds_the_proposal_back(boss, clock, today):
    overdue_invoice(boss, clock, today)
    set_proposal_days(boss, clock, 45)
    sweep(today, DUE + timedelta(days=44))
    assert alerts_of(overdue.PROPOSAL_KIND) == []
    sweep(today, DUE + timedelta(days=45))
    assert "is 45 days overdue" in the_one(overdue.PROPOSAL_KIND).text


def test_no_one_but_an_owner_sees_the_proposal_whatever_they_hold(
    boss, boss_owner, everything, finance_reader, operator, clock, today
):
    overdue_invoice(boss, clock, today)
    sweep(today, DUE + timedelta(days=30))
    alert = the_one(overdue.PROPOSAL_KIND)
    held = set(everything.get("/api/me/").json()["permissions"])
    assert {"alerts.view", "alerts.ack", "finance.view", "finance.manage", "clients.suspend"} <= held
    assert overdue.PROPOSAL_KIND in listed(boss_owner)
    for actor in (everything, boss, finance_reader, operator):
        assert overdue.PROPOSAL_KIND not in listed(actor)
        assert actor.get(f"{ALERTS}{alert.pk}/").status_code in (403, 404)
        assert not alert_services.may_receive(actor.user, alert)
    acknowledged = everything.send("post", f"{ALERTS}{alert.pk}/acknowledge/", {"version": alert.version})
    assert acknowledged.status_code == 404
    assert everything.get(f"{ALERTS}{alert.pk}/").status_code == 404
    assert boss_owner.get(f"{ALERTS}{alert.pk}/").status_code == 200


def test_an_owner_who_loses_the_role_gets_no_proposal_email(boss, boss_owner, clock, today):
    from rbac.models import UserRole

    overdue_invoice(boss, clock, today)
    sweep(today, DUE + timedelta(days=30))
    (row,) = Notification.objects.filter(alert=the_one(overdue.PROPOSAL_KIND))  # guard: unscoped-ok: test
    UserRole.objects.filter(user=boss_owner.user).delete()  # guard: unscoped-ok: test
    assert alert_services.deliver(row.pk) == "cancelled"
    assert mail.outbox == []


def test_no_amount_in_any_text_email_or_audit_event(boss, boss_owner, finance_reader, clock, today):
    invoice = overdue_invoice(boss, clock, today)
    sweep(today, DAY_1)
    sweep(today, DUE + timedelta(days=30))
    owner_alert = the_one(overdue.PROPOSAL_KIND)
    assert dismiss(boss_owner, owner_alert).status_code == 200
    sweep(today, DUE + timedelta(days=37))
    void(boss, clock, invoice)
    for row in Notification.objects.filter(state="pending"):  # guard: unscoped-ok: test
        alert_services.deliver(row.pk)
    assert len(mail.outbox) >= 4
    texts = [a.text for a in Alert.objects.all()]  # guard: unscoped-ok: test
    texts += [f"{m.subject}\n{m.body}" for m in mail.outbox]
    texts += [
        json.dumps(e.details)
        for action in (
            "finance.suspension_proposal_opened",
            "finance.suspension_proposal_dismissed",
            "alert.opened",
            "alert.resolved",
        )
        for e in events(action)
    ]
    blob = "\n".join(texts)
    for written in amount_texts(BASE_FEE):
        assert written not in blob
    assert "XXX" not in blob  # not even the currency
    assert "Paying next week" not in blob  # the dismissal's reason stays on its row


# --- clearing ---------------------------------------------------------------------------------------------------------


def test_a_void_clears_both_alerts_in_its_transaction(boss, clock, today):
    invoice = overdue_invoice(boss, clock, today)
    sweep(today, DUE + timedelta(days=30))
    assert void(boss, clock, invoice).status_code == 200
    warning, proposal = the_one(overdue.OVERDUE_KIND), the_one(overdue.PROPOSAL_KIND)
    assert warning.resolved_at is not None and proposal.resolved_at is not None
    sweep(today, DUE + timedelta(days=60))
    assert len(alerts_of(overdue.OVERDUE_KIND)) == 1 and len(alerts_of(overdue.PROPOSAL_KIND)) == 1  # not again


def test_a_failed_void_clears_nothing(boss, clock, today, monkeypatch):
    from finance import invoices

    invoice = overdue_invoice(boss, clock, today)
    sweep(today, DUE + timedelta(days=30))
    boss.step_up(clock, "finance.invoice")
    original = invoices.audit.record

    def failing(action, **kwargs):
        if action == "finance.invoice_voided":
            raise DatabaseError("the audit write failed")
        return original(action, **kwargs)

    monkeypatch.setattr(invoices.audit, "record", failing)
    version = Invoice.objects.get(pk=invoice.pk).version  # guard: unscoped-ok: test
    body = {"version": version, "reason": "Sent to the wrong address", "reason_code": "issued_in_error"}
    with pytest.raises(DatabaseError):
        boss.send("post", path(invoice.pk, "void"), body)
    assert the_one(overdue.OVERDUE_KIND).resolved_at is None and the_one(overdue.PROPOSAL_KIND).resolved_at is None
    assert Invoice.objects.get(pk=invoice.pk).status == "overdue"  # guard: unscoped-ok: test


def test_a_partial_credit_keeps_them_and_the_rest_clears_them(boss, clock, today):
    invoice = overdue_invoice(boss, clock, today)
    sweep(today, DUE + timedelta(days=30))
    assert credit(boss, clock, invoice, 1_000).status_code == 201
    assert the_one(overdue.OVERDUE_KIND).resolved_at is None and the_one(overdue.PROPOSAL_KIND).resolved_at is None
    assert credit(boss, clock, invoice, BASE_FEE - 1_000).status_code == 201
    assert the_one(overdue.OVERDUE_KIND).resolved_at is not None
    assert the_one(overdue.PROPOSAL_KIND).resolved_at is not None
    sweep(today, DUE + timedelta(days=60))
    assert len(alerts_of(overdue.PROPOSAL_KIND)) == 1  # nothing owed: never raised again


# --- dismissal --------------------------------------------------------------------------------------------------------


def test_an_owner_dismisses_with_a_reason_and_it_returns_after_seven_days_not_before(boss, boss_owner, clock, today):
    invoice = overdue_invoice(boss, clock, today)
    sweep(today, DUE + timedelta(days=30))
    alert = the_one(overdue.PROPOSAL_KIND)
    response = dismiss(boss_owner, alert)
    assert response.status_code == 200, response.content
    dismissed_on = DUE + timedelta(days=30)
    assert response.json()["returns_on"] == (dismissed_on + timedelta(days=7)).isoformat()
    row = ProposalDismissal.objects.get()  # guard: unscoped-ok: test
    assert row.reason == "Paying next week by agreement" and row.dismissed_by == boss_owner.user
    assert row.invoice_id == invoice.pk and row.dismissed_on == dismissed_on
    assert Alert.objects.get(pk=alert.pk).resolved_at is not None  # guard: unscoped-ok: test
    (event,) = [e for e in events("finance.suspension_proposal_dismissed") if e.outcome == "success"]
    assert event.actor_id == boss_owner.user.pk
    assert event.details == {
        "invoice_id": str(invoice.pk),
        "client_id": str(invoice.client_id),
        "number": "INV-2027-0001",
        "alert_id": str(alert.pk),
        "dismissal_id": str(row.pk),
        "returns_on": (dismissed_on + timedelta(days=7)).isoformat(),
    }
    for days in range(31, 37):  # days 1 to 6 after the dismissal
        sweep(today, DUE + timedelta(days=days))
        assert len(alerts_of(overdue.PROPOSAL_KIND)) == 1
    sweep(today, DUE + timedelta(days=37))
    first, again = alerts_of(overdue.PROPOSAL_KIND)
    assert first.pk == alert.pk and again.resolved_at is None and "is 37 days overdue" in again.text
    assert len(events("finance.suspension_proposal_opened")) == 2
    assert the_one(overdue.OVERDUE_KIND).resolved_at is None  # the warning stays while the invoice is overdue


def test_a_dismissed_proposal_does_not_return_once_the_invoice_is_void(boss, boss_owner, clock, today):
    invoice = overdue_invoice(boss, clock, today)
    sweep(today, DUE + timedelta(days=30))
    assert dismiss(boss_owner, the_one(overdue.PROPOSAL_KIND)).status_code == 200
    void(boss, clock, invoice)
    sweep(today, DUE + timedelta(days=40))
    assert len(alerts_of(overdue.PROPOSAL_KIND)) == 1


def test_a_non_owner_is_refused_before_anything_is_read(boss, everything, clock, today):
    overdue_invoice(boss, clock, today)
    sweep(today, DUE + timedelta(days=30))
    alert = the_one(overdue.PROPOSAL_KIND)
    for body in ({"reason": "x", "version": alert.version}, {}, {"unknown": 1}, {"reason": ""}):
        response = everything.send("post", dismiss_path(alert), body)
        assert response.status_code == 403 and response.json()["code"] == "owner_only", body
    missing = everything.send("post", "/api/finance/suspension-proposals/00000000-0000-4000-8000-000000000000/dismiss/")
    assert missing.status_code == 403  # never a 404 that says whether a proposal exists
    refused = [e for e in events("finance.suspension_proposal_dismissed") if e.outcome == "refused"]
    assert len(refused) == 5 and all(e.details == {"refusal": "owner_only"} for e in refused)
    assert Alert.objects.get(pk=alert.pk).resolved_at is None  # guard: unscoped-ok: test
    assert not ProposalDismissal.objects.exists()  # guard: unscoped-ok: test


@pytest.mark.parametrize("reason", ["", "   ", None, "x" * 501])
def test_a_dismissal_needs_a_reason(boss, boss_owner, clock, today, reason):
    overdue_invoice(boss, clock, today)
    sweep(today, DUE + timedelta(days=30))
    alert = the_one(overdue.PROPOSAL_KIND)
    body: dict = {"version": alert.version}
    if reason is not None:
        body["reason"] = reason
    response = boss_owner.send("post", dismiss_path(alert), body)
    assert response.status_code == 400, response.content
    assert Alert.objects.get(pk=alert.pk).resolved_at is None  # guard: unscoped-ok: test


def test_a_dismissal_names_the_current_version(boss, boss_owner, clock, today):
    overdue_invoice(boss, clock, today)
    sweep(today, DUE + timedelta(days=30))
    alert = the_one(overdue.PROPOSAL_KIND)
    missing = dismiss(boss_owner, alert, version=None)
    assert missing.status_code == 428 and missing.json()["code"] == "version_required"
    acknowledged = boss_owner.send("post", f"{ALERTS}{alert.pk}/acknowledge/", {"version": alert.version})
    assert acknowledged.status_code == 200  # someone moved it on meanwhile
    stale = dismiss(boss_owner, alert, version=alert.version)
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"
    assert stale.json()["version"] == alert.version + 1
    assert not ProposalDismissal.objects.exists()  # guard: unscoped-ok: test
    assert dismiss(boss_owner, alert).status_code == 200
    closed = dismiss(boss_owner, alert)
    assert closed.status_code == 409 and closed.json()["code"] == "proposal_closed"


def test_only_a_proposal_is_dismissed(boss, boss_owner, clock, today):
    overdue_invoice(boss, clock, today)
    sweep(today, DAY_1)
    warning = the_one(overdue.OVERDUE_KIND)
    response = dismiss(boss_owner, warning)
    assert response.status_code == 404
    assert Alert.objects.get(pk=warning.pk).resolved_at is None  # guard: unscoped-ok: test


def test_a_dismissal_is_a_record_the_database_keeps(boss, boss_owner, clock, today):
    overdue_invoice(boss, clock, today)
    sweep(today, DUE + timedelta(days=30))
    assert dismiss(boss_owner, the_one(overdue.PROPOSAL_KIND)).status_code == 200
    row = ProposalDismissal.objects.get()  # guard: unscoped-ok: test
    from django.db import connection

    for sql in (
        "UPDATE finance_proposaldismissal SET reason = 'changed'",
        "DELETE FROM finance_proposaldismissal",
        "TRUNCATE finance_proposaldismissal",
    ):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql)
    assert ProposalDismissal.objects.get().reason == row.reason  # guard: unscoped-ok: test


# --- never automatic --------------------------------------------------------------------------------------------------

BACKEND = Path(__file__).resolve().parents[2]
CONTRACT = "finance never suspends a client, not even indirectly"


def _contract() -> dict:
    config = tomllib.loads((BACKEND / "pyproject.toml").read_text())["tool"]["importlinter"]
    (found,) = [c for c in config["contracts"] if c["name"].startswith(CONTRACT)]
    return {**found, "root_packages": config["root_packages"]}


def test_the_import_linter_contract_forbids_every_chain_to_the_suspend_service():
    contract = _contract()
    assert contract["type"] == "forbidden" and contract["source_modules"] == ["finance"]
    assert {"features.suspension", "features.signer"} <= set(contract["forbidden_modules"])
    assert not contract.get("allow_indirect_imports", False)  # indirect chains count too


def test_no_import_chain_from_finance_reaches_the_suspend_service_and_a_new_one_would_be_caught():
    import grimp

    contract = _contract()
    graph = grimp.build_graph(*contract["root_packages"], cache_dir=None)
    for forbidden in contract["forbidden_modules"]:
        assert not graph.find_shortest_chains(importer="finance", imported=forbidden, as_packages=True), forbidden
    graph.add_import(importer="finance.overdue", imported="fleet.helpers_for_test")
    graph.add_import(importer="fleet.helpers_for_test", imported="features.suspension")
    assert graph.find_shortest_chains(importer="finance", imported="features.suspension", as_packages=True)


def test_nothing_in_finance_changes_a_clients_status():
    sources = {p: p.read_text() for p in (BACKEND / "finance").rglob("*.py") if "migrations" not in p.parts}
    writes = re.compile(r"\.status\s*=\s*Client\.Status|Client\.Status\.SUSPENDED|status=Client\.Status")
    assert not [str(p) for p, text in sources.items() if writes.search(text)]
    assert not [str(p) for p, text in sources.items() if re.search(r"^\s*(from|import)\s+features", text, re.M)]
