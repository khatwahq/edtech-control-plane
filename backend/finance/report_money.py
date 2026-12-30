"""Rows of money in EGP, for the Reports section (docs/design/reports.md §2; ``reports.money``). Read only.

A payment counts by its own stored rate, and without one by the newest rate of the month it was received in, as in the
profit and loss; an invoice and a credit note by the newest rate of the month they were issued in. Without a rate
``egp`` is ``None``: the caller shows the amount apart. The caller holds ``finance.revenue`` at scope all."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from django.db.models import Max, Min, Q, Sum

from core.periods import month_of

from . import revenue, settlement
from .models import REVENUE, VIEW, CreditNote, Invoice, Payment, PaymentAllocation, Service
from .payment_fx import PAYMENT_FX_CURRENCY, to_egp

UPFRONT, SHARE, OTHER, UNTAGGED = "upfront", "revenue_share", "other", "untagged"
INCOME_KINDS = (UPFRONT, SHARE, Service.KHATWA_AI.value, Service.VSTREAM.value, OTHER, UNTAGGED)


@dataclass(frozen=True)
class Money:
    client_id: object
    day: date
    currency: str
    amount: int  # minor units of ``currency``; a refund or a credit note is below zero
    egp: int | None
    kind: str = ""

    @property
    def month(self) -> date:
        return month_of(self.day)


@dataclass(frozen=True)
class Open:
    client_id: object
    client_name: str
    number: str
    due_on: date
    currency: str
    amount: int
    egp: int | None


class _Rates:
    """The newest rate to EGP of each month, read once for the days the rows can have."""

    def __init__(self, user, first: date, last: date):
        self.known = revenue.rates(user, [month_of(first), month_of(last)])

    def egp(self, amount: int, currency: str, day: date, own=None) -> int | None:
        if currency == PAYMENT_FX_CURRENCY:
            return amount
        rate = self.known.get((month_of(day), currency, PAYMENT_FX_CURRENCY)) if own is None else own
        return (
            None
            if rate is None
            else to_egp(amount, currency, rate)
            if amount >= 0
            else -to_egp(-amount, currency, rate)
        )


def _kind(service: str, purpose: str | None) -> str:
    """A service of its own first, then the purpose of the platform's money."""
    if service in (Service.KHATWA_AI, Service.VSTREAM):
        return str(service)
    return purpose if purpose in (UPFRONT, SHARE, OTHER) else OTHER if service else UNTAGGED


def first_day(user) -> date | None:
    """The earliest day with money in it."""
    from .services import money_received  # the services import this module

    # guard: unscoped-ok: the earliest day of the rows this reader reads
    return min(
        (
            day
            for day in (
                money_received(user).aggregate(day=Min("received_on"))["day"],
                revenue.earliest_day(user, None),
            )
            if day is not None
        ),
        default=None,
    )


def received(user, first: date, last: date, client_id=None) -> list[Money]:
    """Payments and refunds that count."""
    from .services import money_received

    rows = money_received(user).filter(received_on__range=(first, last))
    if client_id is not None:
        rows = rows.filter(client_id=client_id)
    fields = ("client_id", "received_on", "currency", "amount_minor", "kind", "fx_rate", "service", "purpose_now")
    rates, found = _Rates(user, first, last), []
    for client, day, currency, amount, kind, own, service, purpose in rows.order_by().values_list(*fields):
        signed = -amount if kind == Payment.Kind.REFUND else amount
        found.append(
            Money(client, day, currency, signed, rates.egp(signed, currency, day, own), _kind(service, purpose))
        )
    return found


def received_from(user, clients, last: date) -> dict:
    """``{client id: money rows}``: all that these clients paid up to ``last``. What came in EGP is one row a client,
    added up by the database; any other payment is its own row, because each is turned into EGP and rounded alone."""
    from .services import money_received

    rows = money_received(user).filter(client_id__in=clients, received_on__lte=last).order_by()
    found: dict = defaultdict(list)
    back = Q(kind=Payment.Kind.REFUND)
    sums = {"paid": Sum("amount_minor", filter=~back), "returned": Sum("amount_minor", filter=back)}
    egp = rows.filter(currency=PAYMENT_FX_CURRENCY).values("client_id")
    for row in egp.annotate(**sums, day=Max("received_on")):
        total = int(row["paid"] or 0) - int(row["returned"] or 0)
        found[row["client_id"]].append(Money(row["client_id"], row["day"], PAYMENT_FX_CURRENCY, total, total))
    others = rows.exclude(currency=PAYMENT_FX_CURRENCY)
    first = others.aggregate(day=Min("received_on"))["day"]
    if first is not None:
        rates = _Rates(user, first, last)
        for client, day, currency, amount, kind, own in others.values_list(
            "client_id", "received_on", "currency", "amount_minor", "kind", "fx_rate"
        ):
            amount = -amount if kind == Payment.Kind.REFUND else amount
            found[client].append(Money(client, day, currency, amount, rates.egp(amount, currency, day, own)))
    return dict(found)


def billed(user, first: date, last: date, client_id=None) -> list[Money]:
    """Issued invoices, and their credit notes below zero, each on the day it was issued; no void one."""
    span = {"issued_on__range": (first, last)}
    invoices = Invoice.objects.for_user(user, REVENUE).filter(status__in=revenue.LIVE, **span)
    notes = CreditNote.objects.for_user(user, REVENUE).filter(invoice__status__in=revenue.LIVE, **span)
    if client_id is not None:
        invoices, notes = invoices.filter(client_id=client_id), notes.filter(invoice__client_id=client_id)
    rates = _Rates(user, first, last)
    found = [
        Money(client, day, currency, total, rates.egp(total, currency, day))
        for client, day, currency, total in invoices.order_by().values_list(
            "client_id", "issued_on", "currency", "total_minor"
        )
    ]
    for client, day, currency, total in notes.order_by().values_list(
        "invoice__client_id", "issued_on", "currency", "amount_minor"
    ):
        found.append(Money(client, day, currency, -total, rates.egp(-total, currency, day)))
    return found


def still_open(user, client_id=None) -> list[Open]:
    """What is still to pay on issued invoices now (``finance.settlement``)."""
    rows = settlement.owing(Invoice.objects.for_user(user, REVENUE))
    if client_id is not None:
        rows = rows.filter(client_id=client_id)
    fields = ("client_id", "client__name", "number", "issued_on", "due_on", "currency", "open_sum")
    held = list(rows.order_by("due_on", "number").values_list(*fields))
    if not held:
        return []
    days = [row[3] for row in held]
    rates = _Rates(user, min(days), max(days))
    return [
        Open(client, name, number, due_on, currency, int(left), rates.egp(int(left), currency, issued_on))
        for client, name, number, issued_on, due_on, currency, left in held
    ]


def days_to_pay(user, first: date, last: date, client_id=None) -> dict:
    """From an invoice's day to the day the payment that settled it came in, over the invoices issued in the days given
    and fully paid since; the slowest client first. An invoice still open is in no average: ``unpaid`` counts them."""
    rows = settlement.with_settlement(Invoice.objects.for_user(user, REVENUE)).filter(issued_on__range=(first, last))
    if client_id is not None:
        rows = rows.filter(client_id=client_id)
    paid = {
        pk: (client, name, issued_on)
        for pk, client, name, issued_on in rows.filter(settlement=settlement.PAID)
        .order_by()
        .values_list("pk", "client_id", "client__name", "issued_on")
    }
    # guard: unscoped-ok: the allocations of invoices the caller scoped
    links = PaymentAllocation.objects.filter(settlement.COUNTS, invoice__in=list(paid)).order_by()
    waits: dict = defaultdict(list)
    for pk, day in links.values("invoice").annotate(day=Max("payment__received_on")).values_list("invoice", "day"):
        client, name, issued_on = paid[pk]
        waits[(client, name)].append(max((day - issued_on).days, 0))  # paid ahead: no wait
    every = [days for held in waits.values() for days in held]
    clients = [
        {"client": {"id": str(pk), "name": name}, "days": round(sum(held) / len(held)), "invoices": len(held)}
        for (pk, name), held in waits.items()
    ]
    return {
        "days": round(sum(every) / len(every)) if every else None,
        "invoices": len(every),
        "unpaid": settlement.owing(rows).count(),
        "by_client": sorted(clients, key=lambda row: (-row["days"], row["client"]["name"].casefold())),
    }


def days_late(user, day: date) -> dict:
    """``{client id: days}``: how late each client's oldest unpaid invoice was at the end of ``day``, only those above
    zero. An invoice paid since counts as open until the day the payment that settled it came in; one its credit notes
    cover was never owed. The caller holds ``finance.view`` at scope all."""
    rows = settlement.with_settlement(Invoice.objects.for_user(user, VIEW)).filter(
        due_on__lt=day, status__in=revenue.LIVE
    )
    held = list(
        rows.exclude(settlement=settlement.CREDITED).order_by().values_list("pk", "client_id", "due_on", "settlement")
    )
    paid = [pk for pk, _, _, word in held if word == settlement.PAID]
    # guard: unscoped-ok: the allocations of invoices the caller scoped
    links = PaymentAllocation.objects.filter(settlement.COUNTS, invoice__in=paid).order_by()
    settled = dict(links.values("invoice").annotate(day=Max("payment__received_on")).values_list("invoice", "day"))
    found: dict = {}
    for pk, client, due_on, _ in held:
        if pk in settled and settled[pk] <= day:
            continue
        found[client] = max(found.get(client, 0), (day - due_on).days)
    return found
