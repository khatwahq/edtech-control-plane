"""The platform's signed monthly sales totals (``edtech-sales-totals/1``): the receiver.

``POST https://<hooks host>/hooks/sales-totals/``: the platform's reporting agent sends a snapshot of one Africa/Cairo
month (its outbox totals, its approved-order totals and counts-only checks). The envelope, the switch, the token and
source rule, the key and the writing-server rule are those of the sales events (``finance.sales``); the signed bytes are
``b"edtech-sales-totals/1\n"`` + payload, so a totals signature is never valid as events or as a monthly report.

A report replaces the earlier ones of its (server, period), and history is append-only: the same bytes again or an older
``generated_at`` answer 204 and change nothing; the same ``generated_at`` with other bytes answers ``409 conflict`` with
a critical alert, and the first one stays. What the panel then compares is ``finance.sales_reconciliation``.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from audit import services as audit
from core.security import constant_time_equals
from fleet.models import Client, Server
from monitoring import services as monitoring
from notifications import services as alerts
from notifications.models import Severity, Subject

from . import corrections, monthly, report_signature, sales, sales_reconciliation
from . import monthly_schema as schema
from .models import VIEW, SalesTotalsReport

PATH = "sales-totals"
SCHEMA = "edtech-sales-totals/1"
TZ = "Africa/Cairo"
MAX_BYTES = 16 * 1024
PER_HOUR = 30  # requests per server
MAX_MONTHS_BACK = 13
MAX_CURRENCIES = 5
CLOCK_SKEW = timedelta(minutes=10)  # a month is current this long before it starts here (the sender's clock)
CONFLICT = "finance.sales_totals_conflict"

PAYLOAD_KEYS = (
    "schema",
    "server",
    "client",
    "stream",
    "period",
    "tz",
    "generated_at",
    "through_seq",
    "outbox_since",
    "currencies",
    "checks",
)
CURRENCY_KEYS = ("currency", "exponent", "events", "orders")
EVENT_TOTAL_KEYS = ("paid_count", "paid_minor", "reversed_count", "reversed_minor")
ORDER_TOTAL_KEYS = ("paid_count", "paid_minor")
CHECK_KEYS = (
    "paid_without_event",
    "event_without_paid_order",
    "amount_mismatch",
    "unsequenced",
    "undelivered",
    "oldest_undelivered_age_s",
)
_CURRENCY = re.compile(r"^[A-Z]{3}$")
_PERIOD = re.compile(r"^([0-9]{4})-(0[1-9]|1[0-2])$")


def period_start(text) -> date | None:
    """The first day of the month ``YYYY-MM`` names, or None."""
    match = _PERIOD.fullmatch(text) if isinstance(text, str) else None
    if match is None or int(match[1]) == 0:
        return None
    return date(int(match[1]), int(match[2]), 1)


def receive(request) -> sales.Answer:
    if not settings.SALES_RECEIVER_ENABLED:
        return sales.Answer(410, "sales_disabled")
    now = timezone.now()
    token, refusal = monitoring.report_sender(request, now, PATH)
    if refusal is not None:
        return sales.Answer(refusal.status, refusal.code)
    server = token.server
    if sales._count(f"{PATH}:server:{server.pk}:{int(now.timestamp() // 3600)}", 7200) > PER_HOUR:
        return sales.Answer(429, "too_many")
    problem = monitoring.report_body_problem(request, MAX_BYTES)
    if problem is not None:
        return sales.Answer(problem.status, problem.code)
    try:
        envelope = schema.parse_envelope(request.body)
    except schema.Invalid as exc:
        return sales.Answer(422, exc.code)
    prefix = report_signature.SALES_TOTALS_PREFIX
    signer, refused = monthly._signer(server, envelope, now, sales._refuse, prefix)
    if refused is not None:
        return refused
    if not report_signature.verify(bytes(signer.public_bytes), envelope["signature"], envelope["payload"], prefix):
        return sales.Answer(422, "bad_signature")
    try:
        report = parse(envelope["payload"])
    except schema.Invalid as exc:
        return sales.Answer(422, exc.code)
    return _accept(server, signer, envelope, report, now)


def _accept(token_server: Server, signer, envelope: dict, report: dict, now: datetime) -> sales.Answer:
    with transaction.atomic(), audit.batch():
        # guard: unscoped-ok: re-reads the token's own server's client id, to lock the client first
        client_id = Server.objects.filter(pk=token_server.pk).values_list("client_id", flat=True).first()
        # guard: unscoped-ok: the client of the token's server, locked (the lock order of finance.sales)
        client = Client.objects.select_for_update(no_key=True).filter(pk=client_id).first()
        # guard: unscoped-ok: the token's own server, locked
        server = Server.objects.select_for_update(no_key=True).get(pk=token_server.pk)
        if report["server"] != str(server.pk):
            return sales.Answer(422, "wrong_server")
        if server.client_id != client_id:  # moved between the read and the lock: the sender backs off and resends
            return sales.Answer(429, "busy")
        if client is None or report["client"] != client.slug:
            return sales.Answer(422, "wrong_client")
        if not sales._may_write(server, client):
            sales._other_server(server, client)
            return sales.Answer(403, "not_business_source")
        code = _period_problem(report["period"], report["generated_at"], now)
        if code:
            return sales.Answer(422, code)
        return _store(server, client, signer, envelope, report, now)


def _period_problem(period: date, generated_at: datetime, now: datetime) -> str:
    # A stamp ahead of the panel would stay "newest" and hide every correct snapshot after it.
    if generated_at > now + CLOCK_SKEW:
        return "future_time"
    current = monthly.month_start(timezone.localdate(now + CLOCK_SKEW))
    if period > current or generated_at < datetime(period.year, period.month, 1, tzinfo=ZoneInfo(TZ)):
        return "bad_period"
    this_month = timezone.localdate(now)
    back = (this_month.year - period.year) * 12 + this_month.month - period.month
    return "period_too_old" if back > MAX_MONTHS_BACK else ""


def _store(server: Server, client: Client, signer, envelope: dict, report: dict, now: datetime) -> sales.Answer:
    digest = hashlib.sha256(envelope["payload"]).hexdigest()
    # guard: unscoped-ok: the ingest, only the reporting server's rows, under the client's lock
    held = SalesTotalsReport.objects.filter(server=server, period=report["period"])
    same_time = held.filter(generated_at=report["generated_at"]).first()
    if same_time is not None:
        if constant_time_equals(same_time.payload_sha256, digest):
            return sales.Answer(204)
        _conflict(server, client, same_time, digest)
        return sales.Answer(409, "conflict")
    if held.filter(generated_at__gt=report["generated_at"]).exists():
        return sales.Answer(204)  # an older snapshot arriving late: ignored
    # guard: unscoped-ok: system write by the ingest
    SalesTotalsReport.objects.create(
        client=client,
        server=server,
        signer=signer,
        stream=report["stream"],
        period=report["period"],
        generated_at=report["generated_at"],
        through_seq=report["through_seq"],
        outbox_since=report["outbox_since"],
        currencies=report["currencies"],
        checks=report["checks"],
        payload=envelope["payload"],
        payload_sha256=digest,
        signature=envelope["signature"],
        received_at=timezone.now(),  # taken under the client's lock: the order of receipt is the order stored
    )
    sales_reconciliation.evaluate_period(client, report["period"], now)
    sales_reconciliation.evaluate_delivery(client)
    corrections.evaluate(client, report["period"])  # orders an issued invoice did not bill (design/finance.md §2.4)
    return sales.Answer(204)


def _conflict(server: Server, client: Client, kept: SalesTotalsReport, digest: str) -> None:
    month = f"{kept.period:%Y-%m}"
    audit.record(
        "finance.sales_totals_conflict",
        actor=audit.SYSTEM,
        target_type="client",
        target_id=client.pk,
        outcome=audit.REFUSED,
        details={
            "client_id": str(client.pk),
            "server_id": str(server.pk),
            "period": month,
            "payload_sha256": digest,
            "kept_payload_sha256": kept.payload_sha256,
        },
    )
    alerts.open_alert(
        CONFLICT,
        Severity.CRITICAL,
        subject_type=Subject.CLIENT,
        subject_id=client.pk,
        dedupe=f"{CONFLICT}:{server.pk}:{month}:{kept.pk}",
        audience=VIEW,
        text=f"Two different sales totals of client {client.name} for {month} carry the same time: the first "
        f"one stays. A broken sender or a forged report; check server {server.label}.",
    )


# --- the payload, strictly ------------------------------------------------------------------------------------------


def _count(value) -> int:
    return sales._int(value, 0, schema.MAX_COUNT)


def _amount(value) -> int:
    return sales._int(value, 0, schema.MAX_MINOR)


def _stamp(value) -> datetime:
    try:
        return schema.stamp(value)
    except schema.Invalid:
        raise schema.Invalid("bad_text") from None


def _currency(raw) -> dict:
    row = schema._object(raw, CURRENCY_KEYS)
    events = schema._object(row["events"], EVENT_TOTAL_KEYS)
    orders = schema._object(row["orders"], ORDER_TOTAL_KEYS)
    return {
        "currency": schema._text(row["currency"], _CURRENCY),
        "exponent": sales._int(row["exponent"], 0, sales.MAX_EXPONENT),
        "events": {key: (_count if key.endswith("count") else _amount)(events[key]) for key in EVENT_TOTAL_KEYS},
        "orders": {key: (_count if key.endswith("count") else _amount)(orders[key]) for key in ORDER_TOTAL_KEYS},
    }


def parse(payload: bytes) -> dict:
    """The verified payload as a dict (``period`` as the month's first day), or ``schema.Invalid`` with a fixed code."""
    data = schema._object(schema._load(payload), PAYLOAD_KEYS)
    if data["schema"] != SCHEMA:
        raise schema.Invalid("bad_schema")
    for key in ("server", "client"):
        sales._text(data[key], 64)
    stream = data["stream"]
    if not isinstance(stream, str) or not sales._STREAM.fullmatch(stream):
        raise schema.Invalid("bad_text")
    if data["tz"] != TZ:
        raise schema.Invalid("bad_text")
    period = period_start(data["period"])
    if period is None:
        raise schema.Invalid("bad_period")
    currencies = [_currency(row) for row in schema._list(data["currencies"], MAX_CURRENCIES)]
    codes = [row["currency"] for row in currencies]
    if codes != sorted(set(codes)):  # sorted by code, each once
        raise schema.Invalid("bad_list")
    checks = schema._object(data["checks"], CHECK_KEYS)
    since = data["outbox_since"]
    return {
        "server": data["server"],
        "client": data["client"],
        "stream": stream,
        "period": period,
        "generated_at": _stamp(data["generated_at"]),
        "through_seq": sales._int(data["through_seq"], 0, sales.MAX_SEQ),
        "outbox_since": None if since is None else _stamp(since),
        "currencies": currencies,
        "checks": {key: sales._int(checks[key], 0, sales.MAX_SEQ) for key in CHECK_KEYS},
    }
