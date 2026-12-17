"""Part of ``seed_panel_demo`` (development only; run that command, not this one): finance.

Everything through finance's own services, with a step-up proof for each write that asks for one:

- contracts in every state: in force with two versions (student bands, then other bands), in force with a percent
  rate, upcoming, and ended;
- payments: two of the same reference (the second confirmed as a separate payment: the duplicate warning), another
  payment and a refund; and for the first client (the client finance page's Payments tab, PR F7a) a refund and a
  payment reversed through ``payments.reverse`` (a reversal row);
- invoices: a draft of the last closed month, and two overdue ones with their alerts (PR F6): one overdue a day
  (the "invoice overdue" warning, for ``finance.view`` holders and Owners) and one overdue past the Settings'
  proposal days (the suspension proposal, for Owners only); and for the first client (the Invoices tab, PR F7a) an
  issued one, not yet due, with a credit note, and a void one (voided through ``invoices.void``); and an issued one
  of the fourth client with a commission line (its flat terms need no report), hidden from a reader without
  ``clients.business_metrics``;
- payment settlement for the first client: two of its history invoices are linked to marked payments, one paid and
  one partly paid. A third payment stays unlinked and fits the oldest open invoice;
- one recorded email of the invoice overdue a day (PR F9), to that client's seed contact (``_sent``), and the finance
  Settings' company name that an email names (``_company``: ``COMPANY``, the seed's own made-up value, through
  ``finance_settings.change``, only while the name is empty: a name someone set is left alone and reported);
- the "missing monthly report" alert of each of the seed's clients, as the hourly check opens it (from the 3rd of a
  month on), for the seed's clients only;
- the revenue dashboard (PR F8): 12 months of history. Issued invoices of earlier months for the seed's clients
  (``_history``: built by the service as drafts, then issued directly as ``_overdue`` does, with a reserved number
  ``DEMO-SEED-H<client>-<months back>`` and dates in the past; status ``issued``); each seed server's cost per month
  (``_costs``: ``ServerCostMonth`` rows written directly for the seed's own servers and only for months that have
  none, since ``server_costs.compute_month`` counts from a server's creation, today, and replaces a whole month's rows
  of every server); and a made-up exchange rate through ``fx.set_rate`` (EUR to EGP; its source note is the seed's
  mark) for each of the 12 closed months but one (``FX_GAP``), so the margins are converted and that month shows "no
  rate". A month that already has a rate for the pair is left as it is.

Only the seed's own rows (the Supervisor's ruling on demo seeds): it works on the clients the seed made (their notes
are the seed's mark) and nothing else, and marks its contracts (``DEMO-SEED-C-..``) and payments (a ``DEMO-SEED-``
reference and the mark in the note). It issues only an invoice it built in the same run (then numbered
``DEMO-SEED-...``); any other invoice of one of its clients' months, or a payment of someone else's with one of its
references, is left alone and reported.

Not seeded, and why:

- the finance Settings: one row for the whole panel, which the seed did not create and so never changes (the Settings
  page shows the payment terms and the proposal days it has), but for the company name while it is empty (above);
- an invoice issued through ``invoices.issue``: it takes the next number of the panel's invoice counter (a row the
  seed does not own) and is due from today, never in the past. The two overdue invoices are drafts built by the
  service, then issued directly (``_overdue``: the one direct write here) as ``issue`` would, with dates in the past
  and a reserved number (``DEMO-SEED-0001``) instead of the counter's, and moved to overdue as the daily sweep does;
  their alerts come from the sweep's own step (``overdue.raise_alerts``), for those two invoices only. The issued and
  the void ones are issued the same way (``DEMO-SEED-0003`` to ``DEMO-SEED-0005``);
- a credit note through ``invoices.credit``: it takes the next number of the panel's credit note counter. The seed's
  one is written as ``credit`` writes it, with a reserved number (``DEMO-SEED-CN-0001``) instead;
- the email itself: the seed sends nothing (no mail leaves a seed run). The send record is written directly
  (``_sent``) as ``delivery.send`` records one, for the seed's own invoice ``DEMO-SEED-0001`` and the seed's own
  contact only;
- monthly reports and their conflict (``/finance/conflicts/:id``): a report is accepted only when signed with the
  sending server's Ed25519 key, and no app module may import the signing API (the import-linter contract on
  ``cryptography``). Seeding one needs that contract to name a demo module: the owner's decision, not this seed's;
"""

import argparse
from datetime import date, timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core.security import constant_time_equals
from finance import finance_settings, fx, invoices, monthly, overdue, payment_links, payments, services, settlement
from finance.exceptions import Conflict
from finance.models import (
    RECORD_PAYMENT,
    VIEW,
    Contract,
    ContractVersion,
    CreditNote,
    FxRate,
    Invoice,
    InvoiceSend,
    MonthlyReport,
    Payment,
    PaymentLink,
    ServerCostMonth,
)
from finance.server_costs import exponent
from fleet.models import Client, ClientContact, Server
from notifications import services as alerts
from notifications.models import Severity, Subject

CURRENCY = "EGP"
MARK = "seed_panel_demo: made-up data of the local demo. Edit this note and the demo seed leaves the row alone."
NUMBER = "DEMO-SEED-C-"  # a contract's reserved number (the contract has no notes)
REFERENCE = "DEMO-SEED-"  # a payment's reserved reference, and an issued demo invoice's number
COMPANY = "Khatwa (demo)"  # the Settings' company name (PR F9): the seed's own value, set only while the name is empty
FX_MARK = "DEMO-SEED: made-up rate of the local demo"  # a rate's mark (its source note: 100 characters at most)
FX_GAP = 2  # the closed month (counted back) left without a rate: the dashboard's "No rate"
HISTORY = (
    # client, the months back of the oldest and the newest period issued as history (the newer ones are seeded above)
    ("01", 13, 3),
    ("02", 6, 2),
    ("04", 10, 4),
)
CREDIT_NOTE = f"{REFERENCE}CN-0001"  # the demo credit note's reserved number (the panel's counter is not the seed's)
REVERSED = f"{REFERENCE}PAY-0003"  # the demo payment the seed reverses


def allowed() -> bool:
    module = getattr(settings, "SETTINGS_MODULE", "") or ""
    return bool(settings.DEBUG) and not module.endswith(".prod")


def months(start: date, count: int) -> date:
    """The first day of the month ``count`` months after (or before) ``start``'s."""
    index = start.year * 12 + start.month - 1 + count
    return date(index // 12, index % 12 + 1, 1)


class Command(BaseCommand):
    help = "Part of seed_panel_demo (development only): run seed_panel_demo, not this command."

    def add_arguments(self, parser):
        parser.add_argument("--context", default=None, help=argparse.SUPPRESS)  # given by seed_panel_demo only

    def handle(self, *args, context=None, **options):
        if context is None or isinstance(context, str) or not allowed():
            raise CommandError("Run seed_panel_demo (development only), not this part of it. Nothing was written.")
        self.context = context
        self.month = monthly.month_start(context.today)
        # guard: unscoped-ok: the seed's own clients, by their keys and mark
        own = Client.objects.filter(slug__startswith="sample-client-", notes=MARK)
        self.clients = {client.slug[-2:]: client for client in own if client.status == Client.Status.ACTIVE}
        self._contracts()
        self._payments()
        self._reversal()
        self._invoices()
        self._sent()
        self._company()
        self._history()
        self._settlements()
        self._costs()
        self._rate()
        self._missing()

    def _prove(self, purpose: str) -> None:
        self.context.prove(purpose)

    def _package(self, name: str):
        package = ContractVersion._meta.get_field("package").related_model  # finance imports no features code
        # guard: unscoped-ok: the seed's own package, by its name and mark
        return package.objects.filter(name=name, description__endswith=MARK).values_list("pk", flat=True).first()

    def _version(self, starts_on: date, plan: str, fee: int, package: str) -> dict:
        return {
            "starts_on": starts_on,
            "plan": plan,
            "package": self._package(package),
            "base_fee_minor": fee,
            "currency": CURRENCY,
            "billing_period": ContractVersion.BillingPeriod.MONTH,
            "signed_on": starts_on - timedelta(days=10),
        }

    def _contracts(self) -> None:
        actor, request, month = self.context.actor, self.context.request, self.month
        terms = self.context.terms  # the demo's made-up commission terms: finance's code holds no rate (§3.3)
        plans = (
            # client, first version, its terms, a later version and its terms (or None), the end (or None)
            ("01", self._version(months(month, -14), "Standard", 450_000, "Sample Standard"),
             terms["first"],
             (self._version(months(month, -2), "Standard plus", 520_000, "Sample Complete"),
              terms["later"]), None),
            ("02", self._version(months(month, -6), "Complete", 780_000, "Sample Complete"),
             terms["percent"], None, None),
            ("03", self._version(months(month, 1), "Starter", 250_000, "Sample Starter"), None, None, None),
            ("04", self._version(months(month, -10), "Starter", 250_000, "Sample Starter"),
             terms["flat"], None,
             months(month, -3) - timedelta(days=1)),
        )  # fmt: skip
        for number, first, terms, later, ends in plans:
            client = self.clients.get(number)
            if client is None:
                continue
            name = f"{NUMBER}{number}"
            contract = Contract.objects.filter(client=client, number=name).first()  # guard: unscoped-ok: by its key
            if contract is not None:
                continue
            self._prove(services.PURPOSE)
            contract = services.create_contract(
                actor, client_id=client.pk, number=name, first=first, terms=terms, request=request
            )
            self.context.count("contracts")
            if later is not None:
                data, later_terms = later
                self._prove(services.PURPOSE)
                contract = services.add_version(
                    actor, contract, data=data, terms=later_terms, version=contract.version, request=request
                )
            if ends is not None:
                self._prove(services.PURPOSE)
                services.end_contract(
                    actor, contract, ends_on=ends, reason="Made-up end: the client moved to another provider.",
                    version=contract.version, request=request,
                )  # fmt: skip

    def _payments(self) -> None:
        today = self.context.today
        rows = (
            # client, kind, method, amount, days ago, reference, confirmed as a separate one (the duplicate warning)
            ("01", Payment.Kind.PAYMENT, Payment.Method.BANK_TRANSFER, 450_000, 24, f"{REFERENCE}PAY-0001", False),
            ("01", Payment.Kind.PAYMENT, Payment.Method.BANK_TRANSFER, 450_000, 3, f"{REFERENCE}PAY-0001", True),
            ("02", Payment.Kind.PAYMENT, Payment.Method.INSTAPAY, 780_000, 12, f"{REFERENCE}PAY-0002", False),
            ("02", Payment.Kind.REFUND, Payment.Method.INSTAPAY, 65_000, 6, f"{REFERENCE}REF-0001", False),
            ("01", Payment.Kind.REFUND, Payment.Method.BANK_TRANSFER, 30_000, 9, f"{REFERENCE}REF-0002", False),
            ("01", Payment.Kind.PAYMENT, Payment.Method.CASH, 450_000, 40, REVERSED, False),
        )
        for number, kind, method, amount, days, reference, separate in rows:
            client = self.clients.get(number)
            if client is None:
                continue
            # guard: unscoped-ok: the seed's own client's payments with the seed's reference
            same = Payment.objects.filter(client=client, reference=reference)
            if same.exclude(note=MARK).exists():  # someone else's payment holds the reference: left alone
                if f"payment ({reference})" not in self.context.skipped:
                    self.context.skipped.append(f"payment ({reference})")
                continue
            held = same.filter(kind=kind).count()
            if held >= 1 + int(separate):  # the second, confirmed one is the duplicate
                continue
            self._prove(payments.PURPOSE)
            payments.record(
                self.context.actor,
                client.pk,
                kind=kind,
                method=method,
                amount_minor=amount,
                currency=CURRENCY,
                received_on=today - timedelta(days=days),
                reference=reference,
                note=MARK,
                confirm_duplicate=separate,
                duplicate_reason=Payment.DuplicateReason.SEPARATE_PAYMENT if separate else None,
                request=self.context.request,
            )
            self.context.count("payments")

    def _reversal(self) -> None:
        """The seed's payment ``REVERSED`` of the first client, reversed through the service (a reversal row)."""
        client = self.clients.get("01")
        if client is None:
            return
        # guard: unscoped-ok: the seed's own marked payment of its own client
        own = Payment.objects.filter(client=client, reference=REVERSED, note=MARK)
        payment = own.filter(kind=Payment.Kind.PAYMENT).first()
        # guard: unscoped-ok: whether that payment is reversed already
        if payment is None or Payment.objects.filter(reverses=payment).exists():
            return
        self._prove(payments.PURPOSE)
        payments.reverse(
            self.context.actor,
            payment.pk,
            reason="Made-up reversal: recorded against the wrong client.",
            request=self.context.request,
        )
        self.context.count("payment reversals")

    def _invoices(self) -> None:
        proposal_days = finance_settings.current().overdue_proposal_days
        rows = (
            # client, period, what it becomes, days overdue, the reserved number. "credited": issued, not yet due, with
            # the credit note; the fourth client's has a commission line (flat terms need no report), which a reader
            # without clients.business_metrics sees hidden
            ("01", months(self.month, -1), "draft", None, None),
            ("02", months(self.month, -1), "overdue", 1, f"{REFERENCE}0001"),
            ("01", months(self.month, -2), "overdue", proposal_days + 3, f"{REFERENCE}0002"),
            ("01", months(self.month, -3), "credited", None, f"{REFERENCE}0003"),
            ("01", months(self.month, -4), "void", None, f"{REFERENCE}0004"),
            ("04", months(self.month, -4), "issued", None, f"{REFERENCE}0005"),
        )
        for number, period, state, days, reserved in rows:
            client = self.clients.get(number)
            if client is None:
                continue
            if reserved is not None:
                # guard: unscoped-ok: the seed's own invoice of the month, by its reserved number, in any state
                own = Invoice.objects.filter(client=client, period=period, number=reserved).first()
                if own is not None:  # numbered by an earlier run: kept as it is, never built or numbered again
                    void = Invoice.Status.VOID
                    if own.status != void:
                        if state == "credited":
                            self._credit_note(client, own)
                    # guard: unscoped-ok: another invoice of the month, once a person voided the seed's own
                    elif Invoice.objects.filter(client=client, period=period).exclude(status=void).exists():
                        self.context.skipped.append(f"invoice ({client.name}, {period:%Y-%m})")
                    continue
            # guard: unscoped-ok: the seed's own client's invoice of the month
            invoice = Invoice.objects.filter(client=client, period=period).exclude(status=Invoice.Status.VOID).first()
            made = invoice is None
            if made:
                self._prove(invoices.PURPOSE)
                invoice = invoices.build_draft(
                    self.context.actor, client_id=client.pk, period=period, request=self.context.request
                )
                self.context.count("invoices")
            if state == "draft":  # a draft is all it needs
                continue
            if not made:  # an invoice this run did not build and the seed did not number: someone's, left alone
                self.context.skipped.append(f"invoice ({client.name}, {period:%Y-%m})")
                continue
            if state == "overdue":
                self._overdue(client, invoice, days, reserved, proposal_days)
            elif state in ("issued", "credited"):
                # issued yesterday, so due within the payment terms: not overdue
                issued = self._issue(client, invoice, reserved, issued_on=self.context.today - timedelta(days=1))
                if issued and state == "credited":
                    self._credit_note(client, invoice)
            elif self._issue(client, invoice, reserved, issued_on=months(period, 1) + timedelta(days=2)):
                self._prove(invoices.PURPOSE)
                invoices.void(
                    self.context.actor,
                    invoice.pk,
                    reason="Made-up void: issued for the wrong month.",
                    reason_code=Invoice.VoidReason.ISSUED_IN_ERROR,
                    version=invoice.version,
                    request=self.context.request,
                )
                self.context.count("void invoices")

    def _issue(self, client, invoice, number: str, *, issued_on: date) -> bool:
        """Issued as ``invoices.issue`` does, but on ``issued_on`` and with a reserved number (module docstring)."""
        lines = invoices._lines_of(invoice)
        if not lines or invoice.total_minor < 0:
            return False
        terms = invoices._payment_terms(invoice)
        invoice.number = number
        invoice.issued_on = issued_on
        invoice.due_on = issued_on + timedelta(days=terms)
        invoice.payment_terms_days = terms
        invoice.issued_by = self.context.actor
        invoice.issued_at = timezone.now()
        invoice.snapshot = invoices.canonical(invoices._snapshot(invoice, client, lines))
        invoice.snapshot_sha256 = invoices.sha256_hex(invoice.snapshot)
        invoice.status = Invoice.Status.ISSUED
        invoice.newer_data = False
        invoice.version += 1
        invoice.save()
        return True

    def _overdue(self, client, invoice, days: int, number: str, proposal_days: int) -> None:
        """Issued due ``days`` ago (``_issue``); then overdue as the sweep makes it, with the sweep's own alerts for
        this invoice."""
        today = self.context.today
        terms = invoices._payment_terms(invoice)
        if not self._issue(client, invoice, number, issued_on=today - timedelta(days=days + terms)):
            return
        invoice.status = Invoice.Status.OVERDUE
        invoice.version += 1
        invoice.save()
        overdue.raise_alerts(invoice, today=today, proposal_days=proposal_days)
        self.context.count("overdue invoices")

    def _sent(self) -> None:
        """One recorded send of the seed's invoice overdue a day, to its client's seed contact (module docstring)."""
        client = self.clients.get("02")
        if client is None:
            return
        # guard: unscoped-ok: the seed's own issued invoice, by its reserved number
        invoice = Invoice.objects.filter(client=client, number=f"{REFERENCE}0001").first()
        # guard: unscoped-ok: the seed's own contact of the seed's own client
        contact = ClientContact.objects.filter(client=client, name="Sample Contact 02").exclude(email="").first()
        if invoice is None or contact is None or invoice.status not in invoices.LIVE:
            return
        if InvoiceSend.objects.filter(invoice=invoice).exists():  # guard: unscoped-ok: made by an earlier run
            return
        # guard: unscoped-ok: the seed's record of a send of its own invoice
        row = InvoiceSend.objects.create(
            invoice=invoice,
            contact_id=contact.pk,
            sent_by=self.context.actor,
            sent_at=timezone.now() - timedelta(hours=2),
            outcome=InvoiceSend.Outcome.SENDING,  # every record starts so (finance.delivery.send)
        )
        row.settle(InvoiceSend.Outcome.SENT)
        self.context.count("invoice sends")

    def _history(self) -> None:
        """Earlier months' invoices, issued on the 5th of the next month, for the revenue dashboard (PR F8)."""
        for number, oldest, newest in HISTORY:
            client = self.clients.get(number)
            if client is None:
                continue
            for back in range(oldest, newest - 1, -1):
                period = months(self.month, -back)
                reserved = f"{REFERENCE}H{number}-{back:02d}"
                # guard: unscoped-ok: the seed's own client's invoices of the month
                held = Invoice.objects.filter(client=client, period=period)
                if held.filter(number__startswith=REFERENCE).exists():  # the seed's own, in any state (a void stays)
                    continue
                invoice = held.exclude(status=Invoice.Status.VOID).first()
                if invoice is not None:
                    if invoice.number != reserved:  # someone's invoice of that month: left alone
                        self.context.skipped.append(f"invoice ({client.name}, {period:%Y-%m})")
                    continue
                self._prove(invoices.PURPOSE)
                invoice = invoices.build_draft(
                    self.context.actor, client_id=client.pk, period=period, request=self.context.request
                )
                if self._issue(client, invoice, number=reserved, issued_on=months(period, 1) + timedelta(days=4)):
                    self.context.count("issued invoices (history)")

    def _settlements(self) -> None:
        """Show a paid invoice, a partial payment and an unlinked payment that fits the oldest history invoice."""
        client = self.clients.get("01")
        if client is None:
            return
        actor = self.context.actor
        own = Invoice.objects.for_user(actor, VIEW).filter(client=client)
        rows = (
            ("H01-05", "PAID", 2),
            ("H01-06", "PARTIAL", 1),
            ("H01-13", "UNLINKED", 0),
        )
        for number, example, days in rows:
            reference = f"{REFERENCE}PAY-{example}"
            invoice = own.filter(number=f"{REFERENCE}{number}").first()
            if invoice is None or invoice.status not in invoices.LIVE:
                self.context.skipped.append(f"payment ({reference}, {REFERENCE}{number} unavailable)")
                continue
            self._settlement_payment(invoice, reference, example, days)

    def _settlement_payment(self, invoice: Invoice, reference: str, example: str, days: int) -> None:
        actor, request = self.context.actor, self.context.request
        scoped = Payment.objects.for_user(actor, RECORD_PAYMENT)
        same = list(scoped.filter(client_id=invoice.client_id, reference=reference)[:2])
        skipped = f"payment ({reference})"
        payment = same[0] if same else None
        if payment is not None:
            if len(same) > 1 or payment.note != MARK or payment.kind != Payment.Kind.PAYMENT:
                self.context.skipped.append(skipped)
                return
            links = PaymentLink.objects.for_user(actor, RECORD_PAYMENT).filter(payment=payment)
            active = links.filter(unlinked_at__isnull=True).first()
            if scoped.filter(reverses=payment).exists():
                self.context.skipped.append(f"{skipped} was reversed")
                return
            if active is not None or links.exists():
                if example == "UNLINKED" or active is None or active.invoice_id != invoice.pk:
                    self.context.skipped.append(f"{skipped} has a different link state")
                return

        net = invoice.total_minor - invoices.credited(invoice)
        amount = net
        if example == "PARTIAL":
            amount = net // 2
        elif example == "UNLINKED":
            amount = min(10_000, net)
        if amount <= 0 or settlement.paid_minor(actor, invoice, VIEW):
            self.context.skipped.append(f"{skipped} cannot demonstrate settlement on {invoice.number}")
            return
        if payment is not None and (payment.currency != invoice.currency or payment.amount_minor != amount):
            self.context.skipped.append(f"{skipped} no longer matches {invoice.number}")
            return
        if payment is None:
            self._prove(payments.PURPOSE)
            try:
                payment = payments.record(
                    actor,
                    invoice.client_id,
                    kind=Payment.Kind.PAYMENT,
                    method=Payment.Method.BANK_TRANSFER,
                    amount_minor=amount,
                    currency=invoice.currency,
                    received_on=self.context.today - timedelta(days=days),
                    reference=reference,
                    note=MARK,
                    request=request,
                )
            except Conflict as exc:
                if not constant_time_equals(exc.code, "duplicate_reference"):
                    raise
                self.context.skipped.append(skipped)
                return
            self.context.count("payments")
        if example == "UNLINKED":
            return
        self._prove(payment_links.PURPOSE)
        try:
            payment_links.link(actor, payment.pk, invoice.pk, request=request)
        except Conflict as exc:
            self.context.skipped.append(f"payment link ({reference}, {invoice.number}, {exc.code})")
        else:
            self.context.count("payment links")

    def _costs(self) -> None:
        """Each seed server's cost for the last 12 closed months, at its current cost (direct: module docstring)."""
        # guard: unscoped-ok: the seed's own servers, by their key and mark
        own = Server.objects.filter(label__startswith="sample-srv-", notes=MARK, cost_amount__isnull=False)
        for server in own.order_by("label"):
            currency = server.cost_currency
            if not currency or exponent(currency) > 2:
                continue
            amount = int(server.cost_amount * 10 ** exponent(currency))
            if server.cost_period == Server.CostPeriod.YEAR:
                amount //= 12
            for back in range(12, 0, -1):
                month = months(self.month, -back)
                # guard: unscoped-ok: the seed's own server's cost rows
                if ServerCostMonth.objects.filter(server=server, month=month).exists():
                    continue
                ServerCostMonth.objects.create(
                    server=server,
                    month=month,
                    client_id=server.client_id,
                    provider=server.provider,
                    plan=server.plan,
                    amount_minor=amount,
                    currency=currency,
                    days_counted=(months(month, 1) - month).days,
                )
                self.context.count("server cost months")

    def _rate(self) -> None:
        """The demo's made-up exchange rates, one for each of the 12 closed months but ``FX_GAP`` months back (so the
        dashboard shows margins converted with a rate and, that month, "No rate"), through the service (a fresh
        step-up ``finance.fx`` each). A month that already has a rate for the pair keeps it: the seed's own (a rerun
        adds nothing) or someone's (left alone, reported as skipped). Rates are append-only: nothing is changed."""
        pair = self.context.fx
        if not pair:
            return
        for back in range(1, 13):
            if back == FX_GAP:
                continue
            month = months(self.month, -back)
            # guard: unscoped-ok: the month's rates of the demo's pair, checked for the seed's mark
            current = fx.newest(FxRate.objects.all(), month, pair["from_currency"], pair["to_currency"])
            if current is not None:
                if current.source_note != FX_MARK:  # someone's rate: left alone
                    self.context.skipped.append(f"exchange rate ({month:%Y-%m}, {pair['from_currency']})")
                continue
            self._prove(fx.PURPOSE)
            fx.set_rate(
                self.context.actor,
                month=f"{month:%Y-%m}",
                from_currency=pair["from_currency"],
                to_currency=pair["to_currency"],
                rate=pair["rate"],
                source_note=FX_MARK,
                replaces=None,
                request=self.context.request,
            )
            self.context.count("exchange rates")

    def _credit_note(self, client, invoice) -> None:
        """A tenth of the seed's issued invoice, credited as ``invoices.credit`` does, with a reserved number (module
        docstring). Once: the number is unique."""
        # guard: unscoped-ok: the seed's own credit note, by its reserved number
        if CreditNote.objects.filter(number=CREDIT_NOTE).exists():
            return
        amount = invoice.total_minor // 10
        if amount <= 0:
            return
        today = self.context.today
        reason = "Made-up credit: two days of downtime."
        snapshot = invoices.canonical(
            {
                "schema": invoices.CREDIT_NOTE_SCHEMA,
                "number": CREDIT_NOTE,
                "issued_on": today.isoformat(),
                "invoice": {"id": str(invoice.pk), "number": invoice.number},
                "client": invoices._client_part(client),
                "currency": invoice.currency,
                "exponent": invoices.exponent(invoice.currency),
                "amount_minor": amount,
                "reason": reason,
                "salt": invoices._salt(),
            }
        )
        # guard: unscoped-ok: the seed's own credit note on its own issued invoice
        CreditNote.objects.create(
            invoice=invoice,
            number=CREDIT_NOTE,
            issued_on=today,
            amount_minor=amount,
            currency=invoice.currency,
            reason=reason,
            snapshot=snapshot,
            snapshot_sha256=invoices.sha256_hex(snapshot),
            issued_by=self.context.actor,
        )
        invoice.version += 1
        invoice.save()
        self.context.count("credit notes")

    def _company(self) -> None:
        """The seller an emailed invoice names (PR F9), while the Settings have none: through the service, with a fresh
        step-up ``finance.settings``. A name someone set (not ``COMPANY``) is left alone and reported."""
        row = finance_settings.current()
        if row.company_name == COMPANY:
            return
        if row.company_name:
            self.context.skipped.append("finance settings (company name)")
            return
        self._prove(finance_settings.PURPOSE)
        finance_settings.change(
            self.context.actor, changes={"company_name": COMPANY}, version=row.version, request=self.context.request
        )
        self.context.count("company name")

    def _missing(self) -> None:
        """The hourly check's warning (``monthly.check_missing``), opened for the seed's own clients only."""
        now = timezone.now()
        period = monthly.previous_month(self.month)
        if now < monthly.due_at(period):
            return
        for client in monthly.expected_clients(period):
            if client.pk not in {own.pk for own in self.clients.values()}:
                continue
            # guard: unscoped-ok: the seed's own client's reports of the month
            if MonthlyReport.objects.filter(client=client, period=period).exists():
                continue
            alerts.open_alert(
                monthly.MISSING,
                Severity.WARNING,
                subject_type=Subject.CLIENT,
                subject_id=client.pk,
                dedupe=f"{monthly.MISSING}:{client.pk}:{period:%Y-%m}",
                audience=VIEW,
                text=(
                    f"No monthly report from client {client.name} for {period:%Y-%m} yet (it was due on the "
                    f"{monthly.DUE_DAY}rd). Check its server's agent."
                ),
            )
