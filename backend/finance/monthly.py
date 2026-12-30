"""The signed monthly report's ingest (design/finance.md §2; PR F2).

``POST https://hooks.<cp-domain>/hooks/monthly/``: the platform's agent sends a closed Cairo month's report on the
agent's channel, inbound only (decision 18: the panel calls nothing). Verified in this order (§2.6):

1. **Token and source** (``monitoring.services.report_sender``): the agent's report token, checked before the body is
   read; the limits on requests without a valid token, counted for this path apart; the server's registered address
   (``403 wrong_source`` and its critical alert). Then at most ``PER_HOUR`` monthly requests per server an hour
   (``429``), apart from the live report's one per 50 s.
2. **Size**: JSON, no content encoding, a length, at most 32 KB (``monthly_schema.MAX_BYTES``; the edge refuses more).
3. **``signed_by`` names a trusted key of this server** (``ReportSigningKey``). A key presented for the first time
   (``public``) is stored ``pending`` and the report refused ``422 key_pending``: a person trusts it later, never the
   first sight. A rotation candidate is stored the same way while a trusted key exists. The one exception (GAP 4c):
   the key the server's own "Prepare server" pinned (``report_keys.pinned_prepare``) is trusted by the system on
   first sight, audited, and the report goes on.
4. **The Ed25519 signature** over ``edtech-monthly/1\\n`` + the exact payload bytes.
5. **The schema** (``monthly_schema.parse``), then the report's ``server`` and ``client`` against the token's server.
6. **The period**: a closed Cairo month (``period_open``), at most 13 months back (``period_too_old``), generated
   after it closed (``generated_early``), and not before the client's first contract version (``no_contract``).
7. **The version** (§2.4): the same version with the same bytes is ``204`` and changes nothing; with other bytes it is
   ``409 version_conflict`` with a critical alert and the first one stays; a lower version than the newest is ``204``
   and ignored; a higher one supersedes the newest, which stays stored. No invoice exists yet (F5); when one does, a
   correction never changes it (§2.4).

**A conflict** (FQ12, decision 44): the other bytes are kept as a ``MonthlyReportCandidate`` (distinct bytes only, at
most ``MAX_CANDIDATES`` per version; past that, refused unkept), each with its own critical alert, so a second,
different conflict is never folded into an alert already open. The answer stays ``409 version_conflict``. Nothing here
closes a conflict alert, not even a newer version: only a person resolving it does (``finance.conflicts``). Bytes a
person has already decided on (a rejected candidate or report) are refused again with no new alert.

Any other refusal stores **nothing of the body**: a ``MonthlyReportRefusal`` row and a refused audit event, the code
only. The answer is ``204`` with no body, ``401`` with none, or ``{"code": ...}``: never an echo of the input. Nothing
of a request is logged; amounts are never in the audit log or an alert.

After acceptance, ``daily_check`` compares the report's days with the agent's daily business numbers: a mark, never a
block. Lock order: the ``Client`` row (step 2b), the client's ``MonthlyReport`` rows of the period, the version's
``MonthlyReportCandidate`` rows, then the alerts (step 2d) and the audit events (``audit.batch``).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone

from audit import services as audit
from fleet.models import Client, Server
from monitoring import services as monitoring
from monitoring.models import BusinessDay
from notifications import services as alerts
from notifications.models import Severity, Subject

from . import monthly_schema as schema
from . import report_keys, report_signature
from .models import (
    MAX_CANDIDATES,
    VIEW,
    ContractVersion,
    MonthlyReport,
    MonthlyReportCandidate,
    MonthlyReportRefusal,
    ReportSigningKey,
)

PATH = "monthly"  # the counters of this path of the agent's channel
PER_HOUR = 10  # monthly requests per server an hour (§2.1)
MAX_PENDING = 5  # keys a server may have waiting for a person at once
MAX_MONTHS_BACK = 13  # §2.5
DUE_DAY = 3  # expected by the 3rd of the next month, Cairo
MISSING, CONFLICT = "finance.report_missing", "finance.report_conflict"


@dataclass(frozen=True)
class Answer:
    status: int
    code: str = ""


NO_CONTENT = Answer(204)


def _now() -> datetime:
    return timezone.now()


# --- months, in Cairo ---------------------------------------------------------------------------------------------


def month_start(day: date) -> date:
    return day.replace(day=1)


def next_month(start: date) -> date:
    return (start.replace(day=28) + timedelta(days=4)).replace(day=1)


def previous_month(start: date) -> date:
    return (start - timedelta(days=1)).replace(day=1)


def _cairo_midnight(day: date) -> datetime:
    return timezone.make_aware(datetime(day.year, day.month, day.day), timezone.get_default_timezone())


def due_at(period: date) -> datetime:
    """When a period's report is due: 00:00 (Cairo) on the 3rd of the next month (§2.5)."""
    return _cairo_midnight(next_month(period).replace(day=DUE_DAY))


def _months_between(earlier: date, later: date) -> int:
    return (later.year - earlier.year) * 12 + later.month - earlier.month


# --- receiving ----------------------------------------------------------------------------------------------------


def receive(request) -> Answer:
    now = _now()
    token, refusal = monitoring.report_sender(request, now, PATH)
    if refusal is not None:
        if token is not None:  # an authenticated request from the wrong address
            _refuse(token.server, refusal.code, now)
        return Answer(refusal.status, refusal.code)
    server = token.server
    if _count(f"{PATH}:server:{server.pk}:{int(now.timestamp() // 3600)}", 7200) > PER_HOUR:
        return Answer(429, "too_many")
    problem = monitoring.report_body_problem(request, schema.MAX_BYTES)
    if problem is not None:
        return _refuse(server, problem.code, now, status=problem.status)
    try:
        envelope = schema.parse_envelope(request.body)
    except schema.Invalid as exc:
        return _refuse(server, exc.code, now)
    signer, refused = _signer(server, envelope, now)
    if refused is not None:
        return refused
    if not report_signature.verify(bytes(signer.public_bytes), envelope["signature"], envelope["payload"]):
        return _refuse(server, "bad_signature", now)
    try:
        report = schema.parse(envelope["payload"])
    except schema.Invalid as exc:
        return _refuse(server, exc.code, now)
    period = report["period"]
    server = Server.objects.select_related("client").get(pk=server.pk)  # guard: unscoped-ok: the token's server
    if report["server"] != str(server.pk):
        return _refuse(server, "wrong_server", now, period)
    client = server.client
    if client is None or report["client"] != client.slug:
        return _refuse(server, "wrong_client", now, period)
    code = _period_problem(client, report, now)
    if code:
        return _refuse(server, code, now, period)
    with transaction.atomic(), audit.batch():
        return _store(server, client, signer, envelope, report, now)


def _count(key: str, timeout: int) -> int:
    cache.add(key, 0, timeout)
    try:
        return cache.incr(key)
    except ValueError:  # expired between add and incr
        cache.set(key, 1, timeout)
        return 1


def _refuse(server: Server, code: str, now: datetime, period: date | None = None, *, status: int = 422) -> Answer:
    """Records a refusal: the code, never the body. In its own transaction (or the caller's)."""
    with transaction.atomic(), audit.batch():
        # guard: unscoped-ok: system write by the ingest; the code only
        MonthlyReportRefusal.objects.create(server=server, period=period, code=code[:32], at=now)
        audit.record(
            "finance.monthly_report_refused",
            actor=audit.SYSTEM,
            target_type="server",
            target_id=server.pk,
            outcome=audit.REFUSED,
            details={"server_id": str(server.pk), "period": f"{period:%Y-%m}" if period else None, "refusal": code},
        )
    return Answer(status, code)


def _signer(
    server: Server, envelope: dict, now: datetime, refuse=None, prefix: bytes = report_signature.PREFIX
) -> tuple[ReportSigningKey | None, Answer | None]:
    """Step 3: the trusted key ``signed_by`` names, or the refusal. A presented key is stored ``pending``. The sales
    receiver (``finance.sales``) shares this step and passes its own ``refuse(server, code, now)``
    and its own signing ``prefix``."""
    refuse = refuse or _refuse
    named = envelope["signed_by"]
    public = envelope["public"]
    if named in report_signature.TEST_FINGERPRINTS:
        return None, refuse(server, "test_key", now)
    if public is not None and report_signature.fingerprint(public) not in (named,):
        return None, refuse(server, "key_mismatch", now)
    # guard: unscoped-ok: the key the request names, of the token's server
    row = ReportSigningKey.objects.filter(server=server, fingerprint=named).first()
    if row is None:
        if public is None:
            return None, refuse(server, "unknown_key", now)
        return _present(server, envelope, now, refuse, prefix)
    refusal = {
        ReportSigningKey.State.PENDING: "key_pending",
        ReportSigningKey.State.RETIRED: "key_retired",
        ReportSigningKey.State.REVOKED: "key_revoked",
    }.get(row.state)
    if refusal:
        return None, refuse(server, refusal, now)
    return row, None


def _present(
    server: Server, envelope: dict, now: datetime, refuse, prefix: bytes
) -> tuple[ReportSigningKey | None, Answer | None]:
    """A key seen for the first time: stored ``pending`` (a first key or a rotation candidate) and the report refused,
    unless the server's own prepare pinned exactly this key (GAP 4c, ``report_keys.pinned_prepare``) and the request
    proves it holds the key (its signature verifies): then it is stored ``trusted`` by the system, audited, and the
    report goes on. A pinned key with a bad signature stores nothing (``bad_signature``)."""
    named, public = envelope["signed_by"], envelope["public"]
    keys = ReportSigningKey.objects.filter(server=server)  # guard: unscoped-ok: the token's server's keys
    prepare_id = report_keys.pinned_prepare(server, named)
    if prepare_id is not None and not report_signature.verify(
        public, envelope["signature"], envelope["payload"], prefix
    ):
        return None, refuse(server, "bad_signature", now)
    if prepare_id is None and keys.filter(state=ReportSigningKey.State.PENDING).count() >= MAX_PENDING:
        return None, refuse(server, "key_limit", now)
    rotation = keys.filter(state=ReportSigningKey.State.TRUSTED).exists()
    fields = {}
    if prepare_id is not None:
        fields = {"state": ReportSigningKey.State.TRUSTED, "trusted_at": now, "trusted_from_prepare": prepare_id}
    try:
        with transaction.atomic(), audit.batch():
            # guard: unscoped-ok: system write; a public key, pending until a person trusts it (or pinned by prepare)
            row = ReportSigningKey.objects.create(
                server=server, public_bytes=public, fingerprint=named, first_seen_at=now, **fields
            )
            audit.record(
                "finance.report_key_presented",
                actor=audit.SYSTEM,
                target_type="server",
                target_id=server.pk,
                details={"server_id": str(server.pk), "fingerprint": named, "rotation": rotation},
            )
            if prepare_id is not None:
                audit.record(
                    "finance.report_key_trusted",
                    actor=audit.SYSTEM,
                    target_type="server",
                    target_id=server.pk,
                    details={
                        "server_id": str(server.pk),
                        "fingerprint": named,
                        "retired_fingerprints": [],
                        "reason": report_keys.PREPARE_PINNED,
                        "prepare_id": str(prepare_id),
                    },
                )
    except IntegrityError:  # the same key presented twice at once: the other request stored it
        return None, refuse(server, "key_pending", now)
    if row.state == ReportSigningKey.State.TRUSTED:
        return row, None
    return None, refuse(server, "key_pending", now)


def _period_problem(client: Client, report: dict, now: datetime) -> str:
    period = report["period"]
    current = month_start(timezone.localdate(now))
    if period >= current:
        return "period_open"
    if _months_between(period, current) > MAX_MONTHS_BACK:
        return "period_too_old"
    if report["generated_at"] < _cairo_midnight(next_month(period)):
        return "generated_early"
    last = schema.period_last_day(period)
    # guard: unscoped-ok: does the client have a contract version starting by the period's end
    if not ContractVersion.objects.filter(contract__client=client, starts_on__lte=last).exists():
        return "no_contract"
    return ""


def _store(server, client, signer, envelope: dict, report: dict, now: datetime) -> Answer:
    # guard: unscoped-ok: the reporting server's client, locked (step 2b)
    client = Client.objects.select_for_update(no_key=True).get(pk=client.pk)
    period, version = report["period"], report["version"]
    payload = envelope["payload"]
    digest_hex = hashlib.sha256(payload).hexdigest()
    # guard: unscoped-ok: the client's reports of the period, locked by the ingest that writes them
    locked = list(MonthlyReport.objects.select_for_update().filter(client=client, period=period).order_by("version"))
    held = [row for row in locked if row.state != MonthlyReport.State.REJECTED]
    same = next((row for row in held if row.version == version), None)
    if same is not None:
        if same.payload_sha256 in (digest_hex,):
            return NO_CONTENT  # a resend of the bytes already held: nothing changes
        rejected = {row.payload_sha256 for row in locked if row.version == version and row not in held}
        _keep_candidate(server, client, signer, envelope, report, same, digest_hex, rejected, now)
        return _refuse(server, "version_conflict", now, period, status=409)
    newest = held[-1] if held else None
    if newest is not None and version < newest.version:
        _refuse(server, "older_version", now, period)
        return NO_CONTENT  # a lower version than the newest: ignored, counted
    check, mismatch = daily_check(client, report)
    if newest is not None:
        newest.state = MonthlyReport.State.SUPERSEDED
        newest.save(update_fields=["state", "updated_at"])
    # guard: unscoped-ok: system write by the ingest
    row = MonthlyReport.objects.create(
        client=client,
        server=server,
        period=period,
        version=version,
        payload=payload,
        payload_sha256=digest_hex,
        signature=envelope["signature"],
        signer=signer,
        received_at=now,
        late=now >= due_at(period),
        totals=schema.stored_totals(report),
        daily_check=check,
        mismatch_days=mismatch,
        supersedes=newest,
    )
    audit.record(
        "finance.monthly_report_accepted",
        actor=audit.SYSTEM,
        target_type="client",
        target_id=client.pk,
        details={
            "client_id": str(client.pk),
            "server_id": str(server.pk),
            "report_id": str(row.pk),
            "period": f"{period:%Y-%m}",
            "version": version,
            "supersedes_version": newest.version if newest else None,
            "payload_sha256": digest_hex,
            "check": check,
            "late": row.late,
        },
    )
    alerts.resolve_alert(_dedupe(MISSING, client.pk, period))
    from . import corrections  # here: corrections reads invoices, which import this module

    corrections.evaluate(client, period)  # an invoice of the month keeps its numbers: the difference is shown (§2.4)
    # A conflict alert stays open: a newer version does not say which report of the older one was right (FQ12).
    return NO_CONTENT


def _dedupe(kind: str, client_id, period: date) -> str:
    return f"{kind}:{client_id}:{period:%Y-%m}"


def conflict_dedupe_prefix(client_id, period: date, version: int) -> str:
    """Every conflict alert of one (client, period, version) starts with this: one per kept candidate, one for the
    ones refused past the limit. The resolution closes them all."""
    return f"{_dedupe(CONFLICT, client_id, period)}:v{version}:"


def conflict_link(report: MonthlyReport) -> str:
    """The panel's "Resolve conflict" screen of the report kept for a version."""
    return f"/finance/conflicts/{report.pk}"


def _keep_candidate(server, client, signer, envelope, report, kept, digest_hex, rejected, now) -> None:
    """A second report of a held version with other bytes (FQ12): kept as a candidate with its own alert, unless its
    bytes are already a candidate (the same alert, seen again), were already decided on (no new alert: a person chose
    another report over these bytes), or the version already has ``MAX_CANDIDATES`` (refused unkept, its own alert)."""
    period, version = report["period"], report["version"]
    candidates = list(
        # guard: unscoped-ok: the version's candidates, locked by the ingest that writes them (after the reports)
        MonthlyReportCandidate.objects.select_for_update()
        .filter(client=client, period=period, version=version)
        .order_by("received_at", "id")
    )
    if digest_hex in rejected:
        return
    known = next((row for row in candidates if row.payload_sha256 in (digest_hex,)), None)
    if known is not None:
        if known.state == MonthlyReportCandidate.State.OPEN:
            _conflict(server, client, kept, f"{known.pk}", len(candidates))
        return
    if len(candidates) >= MAX_CANDIDATES:
        _conflict(server, client, kept, "more", len(candidates), over=True)
        return
    # guard: unscoped-ok: system write by the ingest; signed by a trusted key and parsed (steps 3 to 5)
    row = MonthlyReportCandidate.objects.create(
        client=client,
        server=server,
        period=period,
        version=version,
        payload=envelope["payload"],
        payload_sha256=digest_hex,
        signature=envelope["signature"],
        signer=signer,
        received_at=now,
        totals=schema.stored_totals(report),
    )
    audit.record(
        "finance.monthly_report_candidate_kept",
        actor=audit.SYSTEM,
        target_type="client",
        target_id=client.pk,
        details={
            "client_id": str(client.pk),
            "server_id": str(server.pk),
            "candidate_id": str(row.pk),
            "period": f"{period:%Y-%m}",
            "version": version,
            "payload_sha256": digest_hex,
            "kept_payload_sha256": kept.payload_sha256,
        },
    )
    _conflict(server, client, kept, f"{row.pk}", len(candidates) + 1)


def _conflict(server: Server, client: Client, kept: MonthlyReport, key: str, count: int, *, over=False) -> None:
    """Two different reports claim one version: a broken agent or a forgery. Critical, for finance readers and Owners
    only, in-app and email; not Telegram until the owner answers FQ11 (the audience keeps it off Telegram). One alert
    per kept candidate (``key``), so each new one is sent; it links to the screen where a person resolves it."""
    period = kept.period
    what = (
        f"More than {MAX_CANDIDATES} different monthly reports of client {client.name} for {period:%Y-%m} claim "
        f"version {kept.version}: the ones past {MAX_CANDIDATES} are refused and not kept."
        if over
        else f"Two different monthly reports of client {client.name} for {period:%Y-%m} claim version "
        f"{kept.version} ({count} other report{'s' if count != 1 else ''} kept so far): the first one counts until a "
        "finance manager resolves the conflict."
    )
    alerts.open_alert(
        CONFLICT,
        Severity.CRITICAL,
        subject_type=Subject.CLIENT,
        subject_id=client.pk,
        dedupe=f"{conflict_dedupe_prefix(client.pk, period, kept.version)}{key}",
        audience=VIEW,
        link=conflict_link(kept),
        text=f"{what} A broken agent or a forged report; check server {server.label}.",
    )


# --- the daily cross-check (§2.6) ---------------------------------------------------------------------------------


def _agent_orders(orders) -> dict | None:
    """The agent's orders of a day per currency, ``{currency: (count, amount)}``, or None when unusable or not
    measured (null, from ``/4``: that day proves nothing; ``[]`` says that no order was paid)."""
    if orders is None:
        return None
    found = {}
    for order in orders:
        if not isinstance(order, dict):
            return None
        currency, count, amount = order.get("currency"), order.get("count"), order.get("amount")
        if not isinstance(currency, str) or type(count) is not int or isinstance(amount, bool):
            return None
        try:
            found[currency] = (count, Decimal(str(amount)))
        except InvalidOperation:
            return None
    return found


def daily_check(client: Client, report: dict) -> tuple[str, list[str]]:
    """Each Cairo day of the report against the ``BusinessDay`` the agent sent that day: paid counts per currency must
    match exactly, amounts within one minor unit (the agent's amount is a float of major units). ``mismatch`` lists
    the days that differ; ``no_daily_data`` when some day has no business numbers; else ``ok``."""
    start = report["period"]
    last = schema.period_last_day(start)
    # guard: unscoped-ok: the ingest's own cross-check; the days are shown only to finance.view + business_metrics
    rows = BusinessDay.objects.filter(client=client, day__gte=start, day__lte=last).values_list("day", "orders")
    agent = {day: _agent_orders(orders) for day, orders in rows}
    reported: dict[date, dict[str, list[int]]] = {}
    for row in report["days"]:
        entry = reported.setdefault(row["day"], {}).setdefault(row["currency"], [0, 0])
        entry[0] += row["paid_count"]
        entry[1] += row["paid_minor"]
    exponents = report["exponents"]
    mismatch, missing = [], False
    day = start
    while day <= last:
        orders = agent.get(day)
        if orders is None:
            missing = True
        else:
            ours = reported.get(day, {})
            for currency in set(orders) | set(ours):
                count, minor = ours.get(currency, [0, 0])
                theirs = orders.get(currency, (0, Decimal(0)))
                exponent = exponents.get(currency)
                if exponent is None or theirs[0] != count or abs(theirs[1].scaleb(exponent) - minor) > 1:
                    mismatch.append(day.isoformat())
                    break
        day += timedelta(days=1)
    if mismatch:
        return MonthlyReport.Check.MISMATCH, mismatch
    return (MonthlyReport.Check.NO_DAILY_DATA if missing else MonthlyReport.Check.OK), []


# --- the missing report (§2.5) ------------------------------------------------------------------------------------


def expected_clients(period: date) -> list[Client]:
    """The clients that owe a report for ``period``: not archived, with a contract version starting by the period's
    end and a contract not ended before it began."""
    last = schema.period_last_day(period)
    # guard: unscoped-ok: system read by the beat job; nothing is shown to a user
    versions = ContractVersion.objects.filter(starts_on__lte=last).select_related("contract__client")
    clients = {}
    for version in versions:
        contract = version.contract
        if contract.ends_on is not None and contract.ends_on < period:
            continue
        if contract.client.status == Client.Status.ARCHIVED:
            continue
        clients[contract.client_id] = contract.client
    return sorted(clients.values(), key=lambda c: str(c.pk))


def check_missing(now: datetime | None = None) -> int:
    """Beat, hourly: from 00:00 on the 3rd (Cairo), a warning for each client with no report of the month before,
    for finance readers and Owners only (§7.4); it clears when the report arrives. Returns how many are missing."""
    now = now or _now()
    today = timezone.localdate(now)
    period = previous_month(month_start(today))
    if now < due_at(period):
        return 0
    missing = 0
    for client in expected_clients(period):
        # guard: unscoped-ok: system read by the beat job
        if MonthlyReport.objects.filter(client=client, period=period).exists():
            continue
        missing += 1
        with transaction.atomic(), audit.batch():
            alerts.open_alert(
                MISSING,
                Severity.WARNING,
                subject_type=Subject.CLIENT,
                subject_id=client.pk,
                dedupe=_dedupe(MISSING, client.pk, period),
                audience=VIEW,
                text=(
                    f"No monthly report from client {client.name} for {period:%Y-%m} yet (it was due on the "
                    f"{DUE_DAY}rd). Check its server's agent."
                ),
            )
    return missing


# --- checking the stored reports again (manage.py finance_verify_reports) -------------------------------------------


@dataclass(frozen=True)
class Verified:
    checked: int
    failures: list[str]  # "<report id> (<client id> <period> v<version>): <problem>"
    revoked: list[str]  # report ids signed by a key revoked since


def verify_stored() -> Verified:
    """Every stored report, again: the payload's SHA-256, the Ed25519 signature with the key that signed it, the
    payload's schema, period and version against the row, and the ``finance.monthly_report_accepted`` event in the
    hash-chained audit log with the same hash. A report signed by a key revoked later is listed, not failed: its
    signature still holds. Nothing is printed of a report's content."""
    failures, revoked, checked = [], [], 0
    # guard: unscoped-ok: the host command reads every report; it prints ids, periods and problems only
    rows = MonthlyReport.objects.select_related("signer").order_by("received_at", "id")
    for row in rows.iterator():
        checked += 1
        problem = _stored_problem(row)
        if problem:
            failures.append(f"{row.pk} ({row.client_id} {row.period:%Y-%m} v{row.version}): {problem}")
        if row.signer_revoked:
            revoked.append(str(row.pk))
    return Verified(checked, failures, revoked)


def _stored_problem(row: MonthlyReport) -> str:
    payload = bytes(row.payload)
    if hashlib.sha256(payload).hexdigest() not in (row.payload_sha256,):
        return "the payload does not match its SHA-256"
    if not report_signature.verify(bytes(row.signer.public_bytes), bytes(row.signature), payload):
        return "the signature does not verify with the key that signed it"
    try:
        report = schema.parse(payload)
    except schema.Invalid as exc:
        return f"the payload is not a valid report ({exc.code})"
    if (report["period"], report["version"], report["server"]) != (row.period, row.version, str(row.server_id)):
        return "the payload's period, version or server differs from the row"
    if not audit.recorded(
        "finance.monthly_report_accepted", report_id=row.pk, payload_sha256=row.payload_sha256, version=row.version
    ):
        return "no matching finance.monthly_report_accepted event in the audit log"
    return ""
