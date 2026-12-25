"""The alert for a service charge that waits for a contract (design/finance.md §4.6): one per client, never an amount,
for finance readers and Owners, opened and cleared by itself."""

from __future__ import annotations

from datetime import date

import pytest
from django.conf import settings

from finance import charges, invoices, tasks
from notifications.models import Alert, Notification
from tests.fleet.conftest import make_client

from . import test_charges as kit
from .conftest import CONTRACTS, contract_path, create, first_version, sign_in
from .test_charges import OTHER, PRICE, charge, listed, of, reverse
from .test_invoices import PERIOD, contracted, issue, void

boss = kit.boss
today = kit.today  # 3 February 2027
charge_day = kit.charge_day

pytestmark = pytest.mark.django_db

KIND = "finance.charge_waiting"


def alerts() -> list[Alert]:
    return list(Alert.objects.filter(kind=KIND).order_by("opened_at", "id"))  # guard: unscoped-ok: test


def is_open(actor, client) -> bool:
    # guard: unscoped-ok: test
    found = Alert.objects.filter(kind=KIND, subject_id=client.pk, resolved_at__isnull=True).count()
    assert found <= 1
    waits = any(row["waiting_for"] in ("contract",) for row in listed(actor, client))
    assert waits is bool(found)  # the alert says what the client's page says
    return bool(found)


def test_one_alert_per_client_without_an_amount_for_finance_readers(boss, clock, viewer):
    client = make_client(contract_start=None)
    charge(boss, client)
    charge(boss, client, currency=OTHER)
    (alert,) = alerts()
    assert is_open(boss, client)
    assert (alert.severity, alert.audience, str(alert.subject_id)) == ("warning", "finance.view", str(client.pk))
    assert alert.link == f"/finance/contracts/{client.pk}"
    assert alert.text == f"{client.name} has a service charge no invoice can carry: it waits for a contract."
    rest = alert.text.replace(client.name, "")
    assert str(PRICE) not in rest and "500" not in rest and "minutes" not in rest
    # guard: unscoped-ok: test
    assert "telegram" not in set(Notification.objects.filter(alert=alert).values_list("channel", flat=True))

    support = sign_in(clock, "alerts.only@example.test", {"alerts.view": "all"})
    seen = [row["kind"] for row in support.get("/api/alerts/").json()["results"]]
    assert KIND not in seen
    assert KIND in [row["kind"] for row in viewer.get("/api/alerts/").json()["results"]]


def test_a_charge_a_coming_invoice_can_carry_raises_nothing(boss, clock):
    charge(boss, contracted(boss, clock, commission=None).client)
    assert alerts() == []


def test_a_contract_in_force_clears_it_at_once(boss, clock):
    client = make_client(contract_start=None)
    charge(boss, client)
    assert is_open(boss, client)
    create(boss, clock, client, version=first_version(starts_on="2027-02-01"))
    assert not is_open(boss, client) and len(alerts()) == 1


def test_a_contract_that_starts_later_clears_it_when_its_month_comes(boss, clock, today):
    client = make_client(contract_start=None)
    charge(boss, client)
    create(boss, clock, client, version=first_version(starts_on="2027-03-10"))
    assert is_open(boss, client)
    charges.sweep_waiting()
    assert is_open(boss, client) and len(alerts()) == 1
    today["day"] = date(2027, 3, 1)
    tasks.sweep_waiting_charges()
    assert not is_open(boss, client)


def test_it_clears_only_when_the_last_waiting_charge_is_reversed(boss, clock):
    client = make_client(contract_start=None)
    first, second = charge(boss, client), charge(boss, client, currency=OTHER)
    assert reverse(boss, clock, first).status_code == 201
    assert is_open(boss, client)
    assert reverse(boss, clock, second).status_code == 201
    assert not is_open(boss, client)


def test_an_ended_contract_and_a_voided_invoice_open_it(boss, clock, today):
    client = contracted(boss, clock, commission=None).client
    charge(boss, client)
    invoices.generate_drafts(PERIOD)
    invoice = of(client, "XXX")
    assert issue(boss, clock, invoice).status_code == 200
    contract = boss.get(f"{CONTRACTS}?client={client.pk}").json()["results"][0]
    boss.step_up(clock)
    body = {"version": contract["version"], "ends_on": "2027-01-31", "reason": "Moved"}
    assert boss.send("post", contract_path(contract["id"], "end"), body).status_code == 200
    assert not is_open(boss, client)  # its charge is on an issued invoice

    late = charge(boss, client)  # January is invoiced and no contract is in force
    assert is_open(boss, client)
    assert reverse(boss, clock, late).status_code == 201
    assert not is_open(boss, client)

    today["day"] = date(2027, 3, 3)
    assert void(boss, clock, invoice).status_code == 200
    charges.sweep_waiting()
    assert is_open(boss, client)
    # a person builds January's draft again: the charge is on it
    boss.step_up(clock, "finance.invoice")
    built = boss.send("post", "/api/finance/invoices/", {"client": str(client.pk), "period": "2027-01"})
    assert built.status_code == 201
    charges.sweep_waiting()
    assert not is_open(boss, client)


def test_the_sweep_runs_daily():
    entry = settings.CELERY_BEAT_SCHEDULE["finance-waiting-charges"]
    assert entry["task"] in ("finance.tasks.sweep_waiting_charges",) and len(entry["schedule"].day_of_month) == 31
