"""Sales reconciliation: the events the panel holds against the platform's signed totals (``finance.sales_totals``), per
client, Africa/Cairo month and currency.

- **Events**: the stored ``paid`` and ``reversed`` events with ``seq <= through_seq`` and ``occurred_at`` in the month
  must equal the report's, counts and amounts exactly. While the panel holds less than ``through_seq`` the month is
  **pending**, not a mismatch; still pending after an hour alerts. (``adjusted``, a planned kind, is not part of
  ``edtech-sales-totals/1`` and is left out.)
- **Approved orders**: shown next to the events. Their difference is not an alert (a reversal counts in the month it
  happened, so they legitimately differ); the platform's own counts of orders against events are what alert.
- **Delivery**: the platform's oldest undelivered event older than 15 minutes alerts.

Nothing is changed or corrected. Alerts are for finance readers and Owners and hold no amount.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.db.models import Count, DateField, Min, Q, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from audit import services as audit
from fleet.models import Client
from notifications import services as alerts
from notifications.models import Severity, Subject

from . import monthly, sales
from .models import VIEW, SalesEvent, SalesTotalsReport

CAIRO = ZoneInfo("Africa/Cairo")  # fixed by the contract, not the server's TIME_ZONE setting
PENDING_AFTER = timedelta(hours=1)
UNDELIVERED_MAX_S = 900
REEVALUATE_MONTHS = 13
MISMATCH = "finance.sales_mismatch"
PENDING = "finance.sales_totals_pending"
CHECKS = "finance.sales_checks"
UNDELIVERED = "finance.sales_undelivered"
ORDER_CHECKS = ("paid_without_event", "event_without_paid_order", "amount_mismatch")
KINDS = ("paid", "reversed")


def month_bounds(period: date) -> tuple[datetime, datetime]:
    """``[00:00 of day 1, 00:00 of the next month's day 1)`` in Cairo, as aware instants (DST by zoneinfo)."""
    end = monthly.next_month(period)
    return datetime(period.year, period.month, 1, tzinfo=CAIRO), datetime(end.year, end.month, 1, tzinfo=CAIRO)


def _empty() -> dict:
    return {f"{kind}_{what}": 0 for kind in KINDS for what in ("count", "minor")}


def compare(report: SalesTotalsReport) -> dict:
    """The report against the stored events of its client. The caller has the right to see ``report``."""
    return compare_all([report])[report.pk][0]


REPORTS_PER_QUERY = 100


def compare_all(reports: list[SalesTotalsReport]) -> dict:
    """``{report id: (compare's answer, its gap)}`` for reports the caller may see, at most one per client and month, in
    a fixed number of queries per ``REPORTS_PER_QUERY`` reports. The gap is ``None`` unless the month is a mismatch."""
    stored: dict[tuple, dict[str, dict]] = {}
    exponents: dict[tuple, dict[str, set[int]]] = {}
    for at in range(0, len(reports), REPORTS_PER_QUERY):
        asked = Q()
        for report in reports[at : at + REPORTS_PER_QUERY]:
            start, end = month_bounds(report.period)
            asked |= Q(
                client_id=report.client_id, seq__lte=report.through_seq, occurred_at__gte=start, occurred_at__lt=end
            )
        # guard: unscoped-ok: only the events of the clients of reports the caller may see
        events = SalesEvent.objects.filter(asked, kind__in=KINDS).order_by()
        events = events.annotate(month=TruncMonth("occurred_at", output_field=DateField(), tzinfo=CAIRO))
        groups = events.values("client_id", "month", "currency", "kind", "exponent")
        for row in groups.annotate(n=Count("id"), total=Sum("amount_minor")):
            key = (row["client_id"], row["month"])
            totals = stored.setdefault(key, {}).setdefault(row["currency"], _empty())
            totals[f"{row['kind']}_count"] += row["n"]
            totals[f"{row['kind']}_minor"] += int(row["total"])
            exponents.setdefault(key, {}).setdefault(row["currency"], set()).add(row["exponent"])
    held = sales.heads({report.client_id for report in reports})
    found = {}
    for report in reports:
        key = (report.client_id, report.period)
        found[report.pk] = _compared(report, stored.get(key, {}), exponents.get(key, {}), held.get(report.client_id, 0))
    return found


def _compared(report: SalesTotalsReport, stored: dict, exponents: dict, head: int) -> tuple[dict, list | None]:
    reported = {row["currency"]: row for row in report.currencies}
    rows, gap = [], []
    for currency in sorted(set(stored) | set(reported)):
        theirs = reported.get(currency)
        said = theirs["events"] if theirs else _empty()
        held = stored.get(currency, _empty())
        exponent = theirs["exponent"] if theirs else min(exponents[currency])
        same_unit = exponents.get(currency, {exponent}) == {exponent}
        row = {
            "currency": currency,
            "exponent": exponent,
            "reported_events": said,
            "stored_events": held,
            "orders": theirs["orders"] if theirs else {"paid_count": 0, "paid_minor": 0},
            "counts_match": all(said[f"{kind}_count"] == held[f"{kind}_count"] for kind in KINDS),
            "amounts_match": same_unit and all(said[f"{kind}_minor"] == held[f"{kind}_minor"] for kind in KINDS),
        }
        rows.append(row)
        if not (row["counts_match"] and row["amounts_match"]):
            gap.append(_gap(currency, exponent, said, held, same_unit))
    if head < report.through_seq:
        status = "pending"
    elif not gap:
        status = "matched"
    else:
        status = "mismatch"
    return {"status": status, "head": head, "currencies": rows}, gap if status == "mismatch" else None


def _gap(currency: str, exponent: int, said: dict, held: dict, same_unit: bool) -> dict:
    """What the platform's signed totals say **minus** what the events held here say. ``amount_minor`` is the size of
    the difference: the paid and the reversed differences without their signs, added, so that one never hides the
    other. Amounts in different units are not compared: all null."""
    apart = {key: said[key] - held[key] for key in _empty()}
    if not same_unit:
        apart |= {f"{kind}_minor": None for kind in KINDS}
    amount = sum(abs(apart[f"{kind}_minor"]) for kind in KINDS) if same_unit else None
    return {"currency": currency, "exponent": exponent, "amount_minor": amount, **apart}


def data(report: SalesTotalsReport, amounts: bool) -> dict:
    """One month for the API: counts always, amounts only with ``amounts``."""
    result = compare(report)
    if not amounts:
        for row in result["currencies"]:
            for part in ("reported_events", "stored_events", "orders"):
                row[part] = {key: value for key, value in row[part].items() if not key.endswith("_minor")}
    return {
        "period": f"{report.period:%Y-%m}",
        "server": str(report.server_id),
        "generated_at": report.generated_at,
        "received_at": report.received_at,
        "through_seq": report.through_seq,
        "outbox_since": report.outbox_since,
        "checks": report.checks,
        **result,
    }


# --- alerts --------------------------------------------------------------------------------------------------------


def _set(kind: str, client: Client, dedupe: str, on: bool, text: str) -> None:
    if not on:
        alerts.resolve_alert(dedupe)
        return
    alerts.open_alert(
        kind,
        Severity.WARNING,
        subject_type=Subject.CLIENT,
        subject_id=client.pk,
        dedupe=dedupe,
        audience=VIEW,
        text=text,
    )


def evaluate_period(client: Client, period: date, now: datetime) -> None:
    """Opens or clears the alerts of one month from its current report. The caller holds the client's row lock."""
    # guard: unscoped-ok: system read by the ingest and the beat job
    reports = SalesTotalsReport.objects.filter(client=client, period=period)
    report = reports.order_by("-received_at", "-generated_at").first()
    if report is None:
        return
    result = compare(report)
    month = f"{period:%Y-%m}"
    key = f"{client.pk}:{month}"
    who = f"Sales of client {client.name} for {month}"
    if result["status"] == "pending":
        since = reports.filter(through_seq__gt=result["head"]).aggregate(first=Min("received_at"))["first"]
        if now - since >= PENDING_AFTER:
            _set(
                PENDING,
                client,
                f"{PENDING}:{key}",
                True,
                f"{who}: the platform counts events the panel has not received for over an hour, so the month cannot "
                "be compared. Check the sales sender on the client's server.",
            )
    else:
        _set(PENDING, client, f"{PENDING}:{key}", False, "")
        _set(
            MISMATCH,
            client,
            f"{MISMATCH}:{key}",
            result["status"] == "mismatch",
            f"{who}: the events held here do not add up to the platform's signed totals. Open the reconciliation.",
        )
    _set(
        CHECKS,
        client,
        f"{CHECKS}:{key}",
        any(report.checks[name] for name in ORDER_CHECKS),
        f"{who}: the platform finds paid orders and sales events that do not agree (a sale with no event, an event "
        "with no paid order, or another amount). Open the reconciliation.",
    )


def evaluate_delivery(client: Client) -> None:
    """The undelivered-event age is the platform's whole outbox, not one month's: from the report received last."""
    # guard: unscoped-ok: system read by the ingest
    report = SalesTotalsReport.objects.filter(client=client).order_by("-received_at", "-generated_at").first()
    if report is None:
        return
    _set(
        UNDELIVERED,
        client,
        f"{UNDELIVERED}:{client.pk}",
        report.checks["oldest_undelivered_age_s"] > UNDELIVERED_MAX_S,
        f"Sales events of client {client.name} wait on its server for more than 15 minutes. Check the sales sender.",
    )


def evaluate_all(now: datetime | None = None) -> None:
    """Beat: every month's current report again, one transaction and client lock each."""
    if not settings.SALES_RECEIVER_ENABLED:
        return
    now = now or timezone.now()
    oldest = monthly.month_start(timezone.localdate(now))
    for _ in range(REEVALUATE_MONTHS):
        oldest = monthly.previous_month(oldest)
    # guard: unscoped-ok: system read by the beat job
    months = SalesTotalsReport.objects.filter(period__gte=oldest).order_by().values_list("client_id", "period")
    for client_id, period in months.distinct():
        with transaction.atomic(), audit.batch():
            # guard: unscoped-ok: system path; the lock the ingests take
            client = Client.objects.select_for_update(no_key=True).get(pk=client_id)
            evaluate_period(client, period, now)
