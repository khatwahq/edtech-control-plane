"""New money uses a currency of the list in Settings, Catalogs (``core.currencies``): every write where a person chooses
one, with a listed, a hidden and an unlisted code; and everything that keeps the currency it has, or that a person did
not choose, with one hidden since. Made-up names and amounts only."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime

import pytest
from django.core.cache import cache

from aireviewer.models import AiWalletEntry
from audit.models import AuditEvent
from core import currencies
from crm.models import Prospect
from expenses.models import Expense, PartnerEntry, Vendor
from finance import charges, invoices, server_costs
from finance.models import ContractVersion, FinanceSettings, FxRate, Invoice, Payment
from finance.services import cairo_today
from fleet.models import Server, ServerCostChange
from tests.aireviewer.conftest import fake  # noqa: F401  (the AI service, for a top-up)
from tests.catalogs.conftest import SPECS, add, clock, edit, sign_in  # noqa: F401  (clock: a fixture)
from tests.crm.conftest import make_prospect
from tests.currencies import hide
from tests.expenses.conftest import category
from tests.finance.conftest import first_version, terms
from tests.fleet.conftest import make_client, make_server

pytestmark = pytest.mark.django_db

HELD = "EUR"  # on the list, until a test hides it
CONTRACTS = "/api/finance/contracts/"
PERMISSIONS = (
    "finance.view", "finance.manage", "finance.record_payment", "finance.expenses.manage", "finance.partners.manage",
    "clients.business_metrics", "crm.manage", "crm.view", "servers.view", "servers.manage", "servers.costs",
    "aireviewer.view", "aireviewer.manage", "aireviewer.costs",
)  # fmt: skip
LAST_MONTH = (cairo_today().replace(day=1) - date.resolution).strftime("%Y-%m")


@dataclass
class Desk:
    """One person who may record everything, and what they record it on."""

    actor: object
    clock: object

    def __post_init__(self):
        self.client = make_client()
        self.server = make_server()

    def send(self, method: str, path: str, body: dict, purpose: str | None = None):
        if purpose:
            cache.clear()  # many step-ups in one session
            self.actor.step_up(self.clock, purpose)
        return self.actor.send(method, path, body)

    def made(self, response) -> dict:
        assert response.status_code in (200, 201), response.content
        return response.json()

    # --- each write of a currency a person chooses ---

    def contract(self, code, **extra):
        body = {"client": str(self.client.pk), "number": "C-1", "first_version": first_version(currency=code), **extra}
        return self.send("post", CONTRACTS, body, "finance.contract")

    def contract_terms(self, code):
        return self.contract("EGP", commission_terms=terms(currency=code))

    def contract_default_terms(self, code):
        FinanceSettings.objects.update_or_create(  # guard: unscoped-ok: test
            singleton=True, defaults={"commission_model": "percent", "commission_currency": code}
        )
        return self.contract("EGP", commission_from_settings=True)

    def version(self, code, first="EGP", **extra):
        contract = self.made(self.contract(first))
        return self.next_version(contract, code, **extra)

    def next_version(self, contract, code, starts_on="2026-06-01", **extra):
        body = {**first_version(starts_on=starts_on, currency=code), "version": contract["version"], **extra}
        return self.send("post", f"{CONTRACTS}{contract['id']}/versions/", body, "finance.contract")

    def version_terms(self, code):
        return self.version("EGP", commission_terms=terms(currency=code))

    def payment(self, code, kind="payment", **extra):
        body = {"kind": kind, "method": "cash", "amount_minor": 5_000, "currency": code, "fx_rate": "2.5"}
        body |= {"received_on": cairo_today().isoformat(), **extra}
        return self.send("post", f"/api/finance/clients/{self.client.pk}/payments/", body, "finance.payment")

    def charge(self, code):
        """Extra minutes at an approved price, in another currency than the client's contract."""
        charge = {"service": "khatwa_ai", "kind": "extra_minutes", "quantity": 5, "amount_minor": 700}
        charge |= {"client": self.client, "currency": code, "source": "aireviewer.minutes_request", "source_ref": "r-1"}
        return charges.record(self.actor.user, **charge)

    def refund(self, code):
        return self.payment(code, kind="refund")

    def rate(self, source, target="EGP", replaces=None):
        body = {"month": LAST_MONTH, "from_currency": source, "to_currency": target, "rate": "2.5"}
        return self.send("post", "/api/finance/fx-rates/", {**body, "replaces": replaces}, "finance.fx")

    def rate_to(self, code):
        return self.rate("EGP", code)

    def default_terms(self, code, version=1, **extra):
        body = {"version": version, "commission_terms": {"model": "percent", "currency": code, **extra}}
        self.actor.get("/api/finance/settings/")  # makes the row
        return self.send("patch", "/api/finance/settings/", body, "finance.settings")

    def vendor(self, code, name="Vendor A"):
        body = {"name": name, "category": str(category().pk), "currency": code}
        return self.send("post", "/api/finance/vendors/", body, "finance.expenses")

    def expense(self, code, **extra):
        vendor = Vendor.objects.first()  # guard: unscoped-ok: test
        vendor = str(vendor.pk) if vendor else self.made(self.vendor("EGP"))["id"]
        body = {"spent_on": cairo_today().isoformat(), "vendor": vendor, "amount_minor": 900, "currency": code}
        return self.send("post", "/api/finance/expenses/", {**body, **extra}, "finance.expenses")

    def expense_rate(self, code):
        return self.expense("EGP", fx_rate="2.5", fx_currency=code)

    def top_up(self, code):
        vendor = self.made(self.vendor("EGP"))["id"]
        body = {"version": 0, "paid_on": cairo_today().isoformat(), "vendor": vendor, "amount_minor": 900}
        body |= {"currency": code, "credit_micro": 1_000_000}
        return self.send("post", "/api/ai-reviewer/wallets/deepseek/topups/", body, "finance.expenses")

    def partner_entry(self, code):
        partner = self.made(self.send("post", "/api/finance/partners/", {"name": "Partner A"}, "finance.partners"))
        body = {"partner": partner["id"], "kind": "contribution", "happened_on": cairo_today().isoformat()}
        body |= {"amount_minor": 900, "currency": code}
        return self.send("post", "/api/finance/partner-entries/", body, "finance.partners")

    def estimate(self, code):
        return self.send("post", "/api/crm/prospects/", {"name": "A", "estimate_minor": 9, "estimate_currency": code})

    def new_estimate(self, code):
        lead = make_prospect(self.actor.user, estimate_minor=9, estimate_currency="EGP")
        return self.send("patch", f"/api/crm/prospects/{lead.pk}/", {"version": 1, "estimate_currency": code})

    def server_cost(self, code, amount="9.50", version=1):
        body = {"version": version, "cost_amount": amount, "cost_currency": code, "cost_period": "month"}
        return self.send("post", f"/api/servers/{self.server.pk}/cost/", body)

    def plan(self, code):
        provider = add(self.actor, "providers", name="Provider A")
        body = {"provider": provider["id"], "name": "Plan A", **SPECS, "monthly_price_minor": 900, "currency": code}
        return self.send("post", "/api/catalogs/plans/", body)

    def new_plan_price(self, code):
        plan = self.made(self.plan("EGP"))
        return edit(self.actor, "plans", plan, currency=code)


@pytest.fixture
def desk(db, clock, fake) -> Desk:  # noqa: F811
    return Desk(sign_in(clock, "desk@example.test", dict.fromkeys(PERMISSIONS, "all")), clock)


# the write, the request's name for the currency, and the rows it makes (None: the row was there already)
CHOSEN = [
    ("contract", "first_version.currency", ContractVersion),
    ("contract_terms", "commission_terms.currency", ContractVersion),
    ("contract_default_terms", "commission_from_settings", ContractVersion),
    ("version", "currency", None),
    ("version_terms", "commission_terms.currency", None),
    ("payment", "currency", Payment),
    ("refund", "currency", Payment),
    ("rate", "from_currency", FxRate),
    ("rate_to", "to_currency", FxRate),
    ("default_terms", "commission_terms.currency", None),
    ("vendor", "currency", Vendor),
    ("expense", "currency", Expense),
    ("expense_rate", "fx_currency", Expense),
    ("top_up", "currency", AiWalletEntry),
    ("partner_entry", "currency", PartnerEntry),
    ("estimate", "estimate_currency", Prospect),
    ("new_estimate", "estimate_currency", None),
    ("server_cost", "cost_currency", ServerCostChange),
    ("plan", "currency", None),
    ("new_plan_price", "currency", None),
]


def ok(response) -> dict:
    assert response.status_code in (200, 201), response.content
    return response.json()


def refused(response, field: str) -> None:
    assert response.status_code == 400, response.content
    parents = [field.rsplit(".", place)[0] for place in range(field.count("."), 0, -1)]
    assert response.json() == {
        "status": 400,
        "code": "currency_not_listed",
        "message": "Choose a currency from the list in Settings, Catalogs.",
        "fields": {name: ["Choose a currency from the list in Settings, Catalogs."] for name in [*parents, field]},
    }


@pytest.mark.parametrize(("write", "field", "model"), CHOSEN, ids=[row[0] for row in CHOSEN])
def test_a_currency_a_person_chooses_is_on_the_list(desk, write, field, model):
    ok(getattr(desk, write)(HELD))


@pytest.mark.parametrize("code", [HELD, "CHF", "KWD"], ids=["hidden", "unlisted", "three decimals"])
@pytest.mark.parametrize(("write", "field", "model"), CHOSEN, ids=[row[0] for row in CHOSEN])
def test_a_hidden_or_unlisted_one_is_refused_and_nothing_is_kept(desk, write, field, model, code):
    hide(HELD)
    refused(getattr(desk, write)(code), field)
    assert model is None or not model.objects.exists()  # guard: unscoped-ok: test
    assert not AuditEvent.objects.filter(details__refusal=currencies.CODE).exists()  # no refusal of a permission


def test_a_refusal_keeps_the_step_up(desk):
    refused(desk.payment("CHF"), "currency")
    body = {"kind": "payment", "method": "cash", "amount_minor": 5_000, "currency": "EGP"}
    body["received_on"] = cairo_today().isoformat()
    ok(desk.send("post", f"/api/finance/clients/{desk.client.pk}/payments/", body))


def test_a_shown_again_currency_is_accepted_again(desk):
    hide(HELD)
    row = next(row for row in ok(desk.actor.get("/api/catalogs/"))["currencies"] if row["name"] == HELD)
    ok(edit(desk.actor, "currencies", row, is_active=True))
    ok(desk.payment(HELD))


# --- what keeps its currency, now hidden ------------------------------------------------------------------------------


def test_a_contracts_next_version_keeps_its_currency_and_its_terms(desk):
    contract = ok(desk.contract(HELD, commission_terms=terms(currency=HELD)))
    hide(HELD)
    ok(desk.next_version(contract, HELD, commission_terms=terms(currency=HELD)))


def test_terms_keep_their_own_currency_and_the_contract_does_not_move_to_it(desk):
    contract = ok(desk.contract("EGP", commission_terms=terms(currency=HELD)))
    hide(HELD)
    refused(desk.next_version(contract, HELD), "currency")
    contract = ok(desk.next_version(contract, "EGP", commission_terms=terms(currency=HELD)))
    contract = ok(desk.next_version(contract, "EGP", starts_on="2026-07-01"))  # no terms: nothing to keep any more
    again = desk.next_version(contract, "EGP", starts_on="2026-08-01", commission_terms=terms(currency=HELD))
    refused(again, "commission_terms.currency")


def test_a_client_that_had_a_hidden_currency_gets_a_contract_in_it(desk):
    ok(desk.payment(HELD))
    hide(HELD)
    ok(desk.contract(HELD, commission_terms=terms(currency=HELD)))
    desk.client = make_client()
    refused(desk.contract(HELD), "first_version.currency")


def test_a_contract_goes_back_to_a_currency_it_had(desk):
    contract = ok(desk.contract(HELD))
    contract = ok(desk.next_version(contract, "EGP"))
    hide(HELD)
    ok(desk.next_version(contract, HELD, starts_on="2026-07-01"))


def test_a_payment_and_a_refund_are_reversed(desk):
    rows = [ok(desk.payment(HELD)), ok(desk.refund(HELD))]
    hide(HELD)
    for row in rows:
        path = f"/api/finance/payments/{row['id']}/reverse/"
        # guard: not-a-secret: an ISO 4217 currency code
        assert ok(desk.send("post", path, {"reason": "A mistake"}, "finance.payment"))["currency"] == HELD


@pytest.mark.parametrize("owes", ["contract", "payment", "charge"])
def test_what_a_client_owes_in_a_hidden_currency_can_be_paid_and_returned(desk, owes):
    owed = getattr(desk, owes)(HELD)
    assert owes == "charge" or ok(owed)
    hide(HELD)
    ok(desk.payment(HELD, amount_minor=700))
    ok(desk.refund(HELD))
    desk.client = make_client()  # another client never dealt in it
    refused(desk.payment(HELD), "currency")


def test_a_rate_is_corrected_and_a_currency_in_the_books_gets_its_next_one(desk):
    first = ok(desk.rate(HELD))
    hide(HELD)
    ok(desk.rate(HELD, replaces=first["id"]))
    ok(desk.rate("EGP", HELD))
    refused(desk.rate("CHF"), "from_currency")


@pytest.mark.parametrize("held", ["payment", "contract", "expense", "server_cost"])
def test_one_row_alone_puts_its_currency_in_the_books(desk, held):
    ok(getattr(desk, held)(HELD))
    hide(HELD)
    assert HELD in desk.actor.get("/api/finance/fx-rates/").json()["currencies_in_use"]
    ok(desk.rate(HELD))


def test_a_partners_entry_says_nothing_about_its_currency(desk):
    """The partners' records are private: whoever enters rates learns nothing of them."""
    ok(desk.partner_entry(HELD))
    hide(HELD)
    refused(desk.rate(HELD), "from_currency")
    assert HELD not in desk.actor.get("/api/finance/fx-rates/").json()["currencies_in_use"]


def test_a_loan_in_a_hidden_currency_is_repaid_and_recorded_again_for_that_partner_alone(desk):
    def named(name):
        return ok(desk.send("post", "/api/finance/partners/", {"name": name}, "finance.partners"))["id"]

    lender, other = named("Partner A"), named("Partner B")

    def entry(kind, code, amount=900, partner=lender):
        body = {"partner": partner, "kind": kind, "happened_on": cairo_today().isoformat(), "currency": code}
        return desk.send("post", "/api/finance/partner-entries/", {**body, "amount_minor": amount}, "finance.partners")

    ok(entry("loan", HELD))
    hide(HELD)
    ok(entry("loan_repayment", HELD, 400))
    refused(entry("loan", HELD, partner=other), "currency")
    wrong = ok(entry("loan", HELD, 300))
    path = f"/api/finance/partner-entries/{wrong['id']}/reverse/"
    ok(desk.send("post", path, {"reason": "Wrong amount"}, "finance.partners"))
    ok(entry("loan", HELD, 200))
    shown = {row["name"]: row["currencies"] for row in desk.actor.get("/api/finance/partners/").json()["results"]}
    assert shown == {"Partner A": [HELD], "Partner B": []}
    never_lent = entry("loan_repayment", "CHF")
    assert (never_lent.status_code, never_lent.json()["code"]) == (409, "repayment_exceeds_loans")


def test_the_default_terms_keep_their_currency(desk):
    saved = ok(desk.default_terms(HELD))
    hide(HELD)
    ok(desk.default_terms(HELD, version=saved["version"], rate_bp=777))


def test_a_vendor_keeps_its_currency_and_may_drop_it(desk):
    vendor = ok(desk.vendor(HELD))
    hide(HELD)
    path = f"/api/finance/vendors/{vendor['id']}/"
    vendor = ok(desk.send("patch", path, {"version": 1, "currency": HELD, "note": "New"}, "finance.expenses"))
    vendor = ok(desk.send("patch", path, {"version": vendor["version"], "currency": ""}, "finance.expenses"))
    again = desk.send("patch", path, {"version": vendor["version"], "currency": HELD}, "finance.expenses")
    refused(again, "currency")


def test_a_vendor_billed_in_a_hidden_currency_gets_its_next_bill_in_it(desk):
    ok(desk.expense(HELD))
    billed = Vendor.objects.get()  # guard: unscoped-ok: test
    hide(HELD)
    ok(desk.expense(HELD))
    path = f"/api/finance/vendors/{billed.pk}/"
    assert desk.actor.get(path).json()["billed_in"] == [HELD]
    other = ok(desk.vendor("EGP", name="Vendor B"))
    for vendor, answer in ((str(billed.pk), 200), (other["id"], 400)):  # its own currency, by the same rule
        now = desk.actor.get(f"/api/finance/vendors/{vendor}/").json()
        body = {"version": now["version"], "currency": HELD}
        sent = desk.send("patch", f"/api/finance/vendors/{vendor}/", body, "finance.expenses")
        assert sent.status_code == answer, sent.content
    assert other["billed_in"] == []
    refused(desk.expense(HELD, vendor=other["id"]), "currency")  # never billed in it
    refused(desk.expense("CHF"), "currency")
    refused(desk.vendor(HELD, name="Vendor C"), "currency")


def test_an_expense_and_a_partner_entry_are_reversed(desk):
    expense = ok(desk.expense(HELD, fx_rate="2.5", fx_currency="USD"))
    entry = ok(desk.partner_entry(HELD))
    hide(HELD, "USD")
    ok(desk.send("post", f"/api/finance/expenses/{expense['id']}/reverse/", {"reason": "Twice"}, "finance.expenses"))
    path = f"/api/finance/partner-entries/{entry['id']}/reverse/"
    ok(desk.send("post", path, {"reason": "Twice"}, "finance.partners"))


def test_a_servers_earlier_currency_keeps_its_rates_and_can_come_back(desk):
    ok(desk.server_cost(HELD))
    hide(HELD)
    ok(desk.server_cost("EGP", version=2))  # before any cost month of the first one was worked out
    ok(desk.rate(HELD))
    shown = desk.actor.get(f"/api/servers/{desk.server.pk}/").json()
    assert (shown["cost_currency"], shown["cost_currencies"]) == ("EGP", sorted(["EGP", HELD]))
    reader = sign_in(desk.clock, "reader@example.test", {"servers.view": "all"})
    assert "cost_currencies" not in reader.get(f"/api/servers/{desk.server.pk}/").json()
    ok(desk.server_cost(HELD, version=3))
    desk.server = make_server()
    refused(desk.server_cost(HELD), "cost_currency")


def test_a_reversed_bill_of_a_hidden_currency_is_recorded_again(desk):
    wrong = ok(desk.expense(HELD))
    hide(HELD)
    ok(desk.send("post", f"/api/finance/expenses/{wrong['id']}/reverse/", {"reason": "Wrong"}, "finance.expenses"))
    ok(desk.expense(HELD))


def test_a_bill_in_a_hidden_currency_paid_in_another_is_recorded_again(desk):
    wrong = ok(desk.expense("EGP", fx_rate="2.5", fx_currency=HELD))
    hide(HELD)
    ok(desk.send("post", f"/api/finance/expenses/{wrong['id']}/reverse/", {"reason": "Wrong"}, "finance.expenses"))
    ok(desk.expense("EGP", fx_rate="2.6", fx_currency=HELD))
    # guard: unscoped-ok: test
    assert desk.actor.get(f"/api/finance/vendors/{Vendor.objects.get().pk}/").json()["billed_in"] == sorted(
        [HELD, "EGP"]
    )
    other = ok(desk.vendor("EGP", name="Vendor B"))["id"]
    refused(desk.expense("EGP", fx_rate="2.6", fx_currency=HELD, vendor=other), "fx_currency")


def test_the_first_bill_of_a_vendor_is_in_its_own_currency(desk):
    vendor = ok(desk.vendor(HELD))
    hide(HELD)
    assert vendor["billed_in"] == []
    ok(desk.expense(HELD, vendor=vendor["id"]))


def test_a_clients_own_currencies_are_offered_to_whoever_records_its_payment(desk):
    path = f"/api/finance/clients/{desk.client.pk}/currencies/"
    assert desk.actor.get(path).json() == {"currencies": []}
    ok(desk.contract("EGP"))
    desk.charge(HELD)
    hide(HELD)
    assert desk.actor.get(path).json() == {"currencies": sorted([HELD, "EGP"])}
    assert desk.actor.get(f"/api/finance/clients/{desk.server.pk}/currencies/").status_code == 404
    assert sign_in(desk.clock, "none@example.test", {"clients.view": "all"}).get(path).status_code == 403
    assert sign_in(desk.clock, "pay@example.test", {"finance.record_payment": "all"}).get(path).status_code == 200


def test_a_lead_a_server_and_a_plan_keep_theirs(desk):
    lead = make_prospect(desk.actor.user, estimate_minor=9, estimate_currency=HELD)
    ok(desk.server_cost(HELD))
    plan = ok(desk.plan(HELD))
    hide(HELD)
    body = {"version": 1, "estimate_minor": 10, "estimate_currency": HELD}
    ok(desk.send("patch", f"/api/crm/prospects/{lead.pk}/", body))
    ok(desk.server_cost(HELD, amount="10.50", version=2))
    ok(edit(desk.actor, "plans", plan, monthly_price_minor=950, currency=HELD))


# --- what the panel computes, and what is only read ------------------------------------------------------------------


@pytest.fixture
def february(monkeypatch):
    monkeypatch.setattr(invoices, "cairo_today", lambda now=None: date(2027, 2, 3))


def test_drafts_adjustments_credit_notes_charges_and_links_go_on(desk, february):
    paid = ok(desk.payment(HELD))
    ok(desk.contract(HELD))
    ok(desk.send("patch", "/api/finance/settings/", {"version": 1, "company_name": "Made-up Co"}, "finance.settings"))
    hide(HELD)
    charge = {"service": "khatwa_ai", "kind": "extra_minutes", "quantity": 5, "source": "aireviewer.minutes_request"}
    charge |= {"client": desk.client, "amount_minor": 700, "currency": HELD, "source_ref": "request-1"}
    _, created = charges.record(desk.actor.user, **charge)  # a price somebody approved already, never typed here
    assert created
    invoices.generate_drafts(date(2027, 1, 1))
    draft = Invoice.objects.get(client=desk.client)  # guard: unscoped-ok: test
    assert draft.currency == HELD

    def act(action: str, **body) -> dict:
        version = Invoice.objects.get(pk=draft.pk).version  # guard: unscoped-ok: test
        path = f"/api/finance/invoices/{draft.pk}/{action}/"
        return ok(desk.send("post", path, {"version": version, **body}, "finance.invoice"))

    act("adjustments", amount_minor=-100, reason="Goodwill")
    act("issue")
    act("credit-notes", amount_minor=100, reason="Goodwill")
    link = {"invoice": str(draft.pk), "amount_minor": 1_000}
    ok(desk.send("post", f"/api/finance/payments/{paid['id']}/allocations/", link, "finance.payment"))


def test_a_servers_cost_months_are_computed_and_old_rows_are_read(desk):
    ok(desk.payment(HELD))
    ok(desk.expense(HELD))
    ok(desk.server_cost(HELD))
    since = {"sequence": 1, "effective_on": date(2025, 1, 1), "amount": "9.50", "currency": HELD, "period": "month"}
    old = make_server()
    Server.objects.filter(pk=old.pk).update(created_at=datetime(2025, 1, 1, tzinfo=UTC))  # guard: unscoped-ok: test
    ServerCostChange.objects.create(server=old, **since)
    before = desk.actor.get(f"/api/finance/clients/{desk.client.pk}/payments/").json()
    hide(HELD)
    assert server_costs.compute_month(date(2025, 6, 1)) == 1
    assert desk.actor.get(f"/api/finance/clients/{desk.client.pk}/payments/").json() == before
    for path in ("expenses/", "expense-report/", "fx-rates/", "vendors/", "partner-balances/"):
        ok(desk.actor.get(f"/api/finance/{path}"))


# --- the one place ---------------------------------------------------------------------------------------------------


def test_no_answer_is_never_a_yes(monkeypatch):
    monkeypatch.setattr(currencies, "_offered", None)
    currencies.require_listed("", "currency")  # none chosen
    currencies.require_listed("USD", "currency", kept="USD")
    with pytest.raises(RuntimeError):
        currencies.require_listed("USD", "currency")
