"""The ingest endpoint's work (design/observability.md §5, with the owner's decisions of 2026-12-06).

``POST https://hooks.<cp-domain>/hooks/report/``, in this order:

1. **Authentication, before the body is read**: ``Authorization: Bearer <key_id>.<secret>``; the row by key id, the
   SHA-256 of the secret compared in constant time; the token live and its server ``provisioned``, ``ready`` or in
   ``maintenance`` (the monthly report: ``ready`` or ``maintenance`` only). Any failure answers ``401`` with no body.
2. **Limits on requests without a valid token only** (PR #31 note 1): at most 600 such requests a minute on the path
   (``429 busy``), and failures counted per source address: 20 in 10 minutes block that address on this path for an
   hour (``429``); a report with a valid token is never blocked by that rule (PR #29 note 4). 100 failures in an
   hour open a warning (someone is guessing).
3. **Source address**: a report is accepted only from the IP on its server's record, read under the forwarded-header
   rules (``core.net.client_ip``). From any other address it is refused (``403 wrong_source``) and a critical alert
   opens: a stolen token used elsewhere (PR #29 note 5).
4. **Body**: ``application/json``, no content encoding, a length given and at most 64 KB.
5. **Schema** (``report_schema``): refused whole with ``422`` and one code; 10 refused in a row from a server open a
   warning. The report's ``server`` must be the token's.
6. **Order, replay, skew** (§5.4): a live report more than 10 minutes off the panel's clock is refused
   (``clock_skew``); a stream already retired is refused; a ``seq`` not above the stream's last is ignored (``204``);
   a new stream retires the old one (an info alert unless it is the token's first). One live report per 50 s
   (``429``); late reports at most 10 a minute, and stored only up to 1 hour old.
7. **Storage**: the sample, the hour's route statistics, the reported backup runs, and, from the client's business
   source server only, the day's business numbers (``business.record``, O5; never in the sample or ``ServerHealth``).
   Live reports alone update ``ServerHealth`` (the last report time, the values the pages show) and the ingest alerts;
   a late report never does. A ``provisioned`` server's report is stored and the rules run, but its business numbers
   are not kept, and no report ever changes a server's status (decision 54).

The answer is ``204`` with no body, or an error status with ``{"code": ...}`` (``401`` has no body at all). Nothing of a
request is logged or audited: the token is never written anywhere.

Lock order (DEVELOPMENT.md, step 2e): the ``ServerHealth`` row, then the ``ReportToken`` row, its ``ReportStream``
rows, then samples, then the client's ``BusinessDay`` row, then alerts (step 2d) inside ``audit.batch()``.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from audit import services as audit
from core.net import client_ip
from core.security import constant_time_equals
from fleet.models import IN_SERVICE, Server
from fleet.services import open_window
from notifications import services as alerts
from notifications.models import Severity, Subject

from . import business, limits, report_schema, screens, tokens
from .models import BackupRun, ReportSample, ReportStream, ReportToken, RouteStatHour, ServerHealth, State
from .services import GUESS_LIMIT, GUESSING, ROTATION, SILENT, WRONG_SOURCE, _clear, _health, _label, _open

TOTAL_PER_MINUTE = 600
FAIL_WINDOW = 600  # seconds
FAIL_LIMIT = 20
BLOCK_SECONDS = 3600
LIVE_EVERY = timedelta(seconds=50)
LATE_PER_MINUTE = 10
LATE_MAX_AGE = 3600  # seconds
SKEW_WARNING, SKEW_REFUSE, SKEW_REPORTS = 120, 600, 3
REFUSED_ALERT, IGNORED_ALERT = 10, 5
ACCEPTED = tokens.REPORTING  # provisioned too: the first deploy is verified from these reports (decision 54)

AGENT_REFUSED, AGENT_IGNORED, AGENT_RESET = "agent.refused", "agent.ignored", "agent.reset"
CLOCK_SKEW = "clock.skew"


@dataclass(frozen=True)
class Answer:
    status: int
    code: str = ""


NO_CONTENT = Answer(204)


def _count(key: str, timeout: int) -> int:
    cache.add(key, 0, timeout)
    try:
        return cache.incr(key)
    except ValueError:  # expired between add and incr
        cache.set(key, 1, timeout)
        return 1


def _now() -> datetime:
    return timezone.now()


def receive(request) -> Answer:
    now = _now()
    token, answer = sender(request, now)
    if answer is not None:
        return answer
    server = token.server
    problem = body_problem(request, report_schema.MAX_BYTES)
    if problem:
        return problem
    try:
        report = report_schema.parse(request.body)
    except report_schema.ReportInvalid as exc:
        _refused(server, now)
        return Answer(422, exc.code)
    if report["server"] != str(server.pk):
        _refused(server, now)
        return Answer(422, "wrong_server")
    with transaction.atomic(), audit.batch():
        return _accept(token.pk, server, report, now)


def sender(
    request, now: datetime, path: str = "ingest", accepted: tuple = ACCEPTED
) -> tuple[ReportToken | None, Answer | None]:
    """Steps 1 to 3, shared by every path of the agent's channel (``path`` keeps each path's counters apart; the
    monthly report, design/finance.md §2.1, uses ``"monthly"``): the token before the body, the limits on requests
    without a valid one, and the source address. Returns the token (None when the request has no valid token of a
    server in an ``accepted`` status) and the refusal, or None when the request may go on to its body."""
    ip = client_ip(request) or ""
    # A valid token is checked first and limited per server only (one live report per 50 s, in _accept): the total
    # limit and the per-address block apply only to requests without one (decided 2026-12-06, PR #31 note 1).
    token = _authenticate(request.META.get("HTTP_AUTHORIZATION", ""))
    if token is None:
        if _count(f"{path}:total:{int(now.timestamp() // 60)}", 120) > TOTAL_PER_MINUTE:
            return None, Answer(429, "busy")
        return None, _failure(ip, now, path)
    server = token.server
    if server.archived_at is not None or server.status not in accepted:
        return None, Answer(401)  # a real token of a server out of service: not a guess, not counted
    if not _same_ip(ip, server.address):
        _wrong_source(server, now)
        return token, Answer(403, "wrong_source")
    return token, None


def _authenticate(header: str) -> ReportToken | None:
    match = tokens.BEARER.fullmatch(header)
    if match is None:
        return None
    # guard: unscoped-ok: the token named by the request, checked below
    token = ReportToken.objects.select_related("server").filter(key_id=match["key_id"], revoked_at__isnull=True).first()
    if token is None or not constant_time_equals(tokens.digest(match["secret"]), token.secret_sha256):
        return None
    return token


def _failure(ip: str, now: datetime, path: str) -> Answer:
    blocked = bool(ip) and cache.get(f"{path}:block:{ip}") is not None
    if ip and _count(f"{path}:fail:{ip}:{int(now.timestamp() // FAIL_WINDOW)}", FAIL_WINDOW) >= FAIL_LIMIT:
        cache.set(f"{path}:block:{ip}", 1, BLOCK_SECONDS)
    if _count(f"{path}:fail:total:{int(now.timestamp() // 3600)}", 7200) == GUESS_LIMIT:
        alerts.open_alert(
            GUESSING,
            Severity.WARNING,
            subject_type=Subject.PANEL,
            text=f"The report endpoint refused {GUESS_LIMIT} requests without a valid token within an hour: "
            "someone may be guessing tokens.",
        )
    return Answer(429, "blocked") if blocked else Answer(401)


def _same_ip(ip: str, address: str) -> bool:
    try:
        return bool(ip) and ipaddress.ip_address(ip) == ipaddress.ip_address(address)
    except ValueError:
        return False


def body_problem(request, max_bytes: int, encodings: tuple[str, ...] = ("identity",)) -> Answer | None:
    """Step 4 of every path of the channel: JSON, no content encoding (or one of ``encodings``), a length given and at
    most ``max_bytes``."""
    content_type = request.META.get("CONTENT_TYPE", "").split(";")[0].strip().lower()
    if content_type != "application/json":
        return Answer(415, "content_type")
    if request.META.get("HTTP_CONTENT_ENCODING", "identity").strip().lower() not in encodings:
        return Answer(415, "content_encoding")
    length = request.META.get("CONTENT_LENGTH", "")
    if not length.isdigit():
        return Answer(411, "length_required")
    if int(length) > max_bytes:
        return Answer(413, "too_large")
    return None


def _wrong_source(server: Server, now: datetime) -> None:
    with transaction.atomic(), audit.batch():
        health = _health(server.pk)
        health.wrong_source_at = now
        health.save(update_fields=["wrong_source_at", "updated_at"])
        text = (
            f"A report for server {_label(server)} came from an address that is not the server's and was refused. If "
            "the server's address did not change, its report token may be stolen: revoke it."
        )
        _open(WRONG_SOURCE, Severity.CRITICAL, server, text, muted=False)


def _refused(server: Server, now: datetime) -> None:
    with transaction.atomic(), audit.batch():
        health = _health(server.pk)
        health.refused_in_row += 1
        health.save(update_fields=["refused_in_row", "updated_at"])
        if health.refused_in_row >= REFUSED_ALERT:
            text = (
                f"The agent's reports of server {_label(server)} are refused ({health.refused_in_row} in a row): "
                "usually a version skew between the agent and the panel."
            )
            _open(AGENT_REFUSED, Severity.WARNING, server, text, muted=False)


def _accept(token_id, server: Server, report: dict, now: datetime) -> Answer:
    health = _health(server.pk)
    # Every live token of the server, locked in created_at order after the health row: the order revoke and rotate
    # use, so a rotation's first report and a revoke at the same moment cannot deadlock (PR #31 note 2).
    live = tokens.live_tokens(server.pk, lock=True)
    reporter = token_id
    token = next((row for row in live if row.pk == reporter), None)
    if token is None:
        return Answer(401)  # revoked meanwhile
    # The status read again under the health lock: a server archived or taken out of service since the token was
    # checked gets no report in (PR #31 note 6).
    server = Server.objects.select_related("client").get(pk=server.pk)  # guard: unscoped-ok: the reporting server
    if server.archived_at is not None or server.status not in ACCEPTED:
        return Answer(401)
    late = report["late"]
    skew = int((report_schema.stamp(report["sent_at"]) - now).total_seconds())
    if not late and abs(skew) > SKEW_REFUSE:
        _skew(health, server, skew)
        health.save()
        return Answer(422, "clock_skew")
    if late:
        minute = now.replace(second=0, microsecond=0)
        if health.late_minute != minute:
            health.late_minute, health.late_count = minute, 0
        if health.late_count >= LATE_PER_MINUTE:
            return Answer(429, "too_many_late")
        health.late_count += 1
    elif health.last_report_at is not None and now - health.last_report_at < LIVE_EVERY:
        return Answer(429, "too_soon")

    # guard: unscoped-ok: the streams of the token locked above
    streams = ReportStream.objects.select_for_update().filter(reporter=token)
    row = streams.filter(stream=report["stream"]).first()
    if row is not None and row.retired_at is not None:
        health.refused_in_row += 1
        health.save()
        return Answer(422, "stream_retired")
    if row is None:
        current = streams.filter(retired_at__isnull=True).first()
        if current is not None:
            current.retired_at = now
            current.save(update_fields=["retired_at"])
            text = (
                f"The agent of server {_label(server)} started with a new state (its volume or container was "
                "recreated)."
            )
            alerts.open_alert(AGENT_RESET, Severity.INFO, subject_type=Subject.SERVER, subject_id=server.pk, text=text)
        row = ReportStream.objects.create(reporter=token, stream=report["stream"], started_at=now)  # guard: unscoped-ok
    if report["seq"] <= row.last_seq:
        health.ignored_in_row += 1
        health.save()
        if health.ignored_in_row >= IGNORED_ALERT and not late:
            text = (
                f"The agent's reports of server {_label(server)} are ignored ({health.ignored_in_row} in a row): they "
                "repeat a sequence number already received."
            )
            _open(AGENT_IGNORED, Severity.WARNING, server, text, muted=False)
        return NO_CONTENT
    row.last_seq = report["seq"]
    row.save(update_fields=["last_seq"])
    _used(token, live, server, now)
    health.refused_in_row = health.ignored_in_row = 0

    age = report["age_s"]
    if late and age > LATE_MAX_AGE:
        health.save()
        return NO_CONTENT  # too old to chart: dropped, the sequence still moved on
    _store(server, report, now - timedelta(seconds=age), now)
    if late:
        health.save()
        return NO_CONTENT

    health.last_report_at = now
    health.first_report_at = health.first_report_at or now
    health.current = _current(report, now)
    _skew(health, server, skew)
    window = open_window(server) if server.status == Server.Status.MAINTENANCE else None
    muted = window is not None and window.planned_end > now
    limits.evaluate(health, server, report, health.current["values"], health.current["detail"], now, muted)
    screens.watch(server, health.current["detail"])
    if health.state == State.SILENT:
        health.state, health.since = State.OK, now
    health.save()
    for kind in (AGENT_REFUSED, AGENT_IGNORED):
        _clear(kind, server.pk)
    _clear(SILENT, server.pk)
    return NO_CONTENT


def _skew(health: ServerHealth, server: Server, skew: int) -> None:
    health.skew_seconds = skew
    if abs(skew) <= SKEW_WARNING:
        health.skew_in_row = 0
        _clear(CLOCK_SKEW, server.pk)
        return
    health.skew_in_row += 1
    if health.skew_in_row >= SKEW_REPORTS or abs(skew) > SKEW_REFUSE:  # past 10 minutes: at once
        severity = Severity.CRITICAL if abs(skew) > SKEW_REFUSE else Severity.WARNING
        text = (
            f"The clock of server {_label(server)} is {abs(skew) // 60} minutes off (NTP broken?): TLS, sign-in codes "
            "and backups depend on time."
            + (" Its live reports are refused until it is fixed." if abs(skew) > SKEW_REFUSE else "")
        )
        _open(CLOCK_SKEW, severity, server, text, muted=False)


def _used(token: ReportToken, live: list[ReportToken], server: Server, now: datetime) -> None:
    token.first_used_at = token.first_used_at or now
    token.last_used_at = now
    fields = ["first_used_at", "last_used_at", "updated_at"]
    if token.replaces_id is not None:
        # the first report signed with a rotated token: the old one (already locked, in ``live``) ends now
        replaced = token.replaces_id
        old = [row for row in live if row.pk == replaced]
        tokens.end_by_system(server.pk, old, ReportToken.End.ROTATED)
        token.replaces = None
        fields.append("replaces")
        _clear(ROTATION, server.pk)
    token.save(update_fields=fields)


def _store(server: Server, report: dict, sampled_at: datetime, now: datetime) -> None:
    ReportSample.objects.create(  # guard: unscoped-ok: system write
        server=server,
        sampled_at=sampled_at,
        received_at=now,
        stream=report["stream"],
        seq=report["seq"],
        late=report["late"],
        detail=report_schema.detail(report),
        **report_schema.columns(report),
    )
    hour = sampled_at.replace(minute=0, second=0, microsecond=0)
    # guard: unscoped-ok: system write: the hour's route statistics are replaced by the latest report of that hour
    RouteStatHour.objects.filter(server=server, hour=hour).delete()
    RouteStatHour.objects.bulk_create(
        RouteStatHour(
            server=server,
            hour=hour,
            **{key: value or 0 for key, value in route.items() if key != "route"},
            route=route["route"],
        )
        for route in report["app"]["routes"]
    )
    for run in report["backups"]:
        # guard: unscoped-ok: system write, one row per server, kind and stamp
        BackupRun.objects.update_or_create(
            server=server,
            kind=run["kind"],
            stamp=report_schema.stamp(run["stamp"]),
            defaults={
                "ok": run["ok"],
                "size_bytes": run["size"],
                "dump_entries": run["dump_entries"],
                "reported_at": now,
            },
        )
    # Only a server in service counts: before ``ready`` it may hold test data, and these numbers feed invoices.
    if server.status in IN_SERVICE:
        business.record(server, report, sampled_at)  # the business source's values only, last (its own row lock)


def _current(report: dict, now: datetime) -> dict:
    """What the pages show between reports: the typed values and the lists, never business values."""
    return {
        "at": now.isoformat(),
        "values": report_schema.columns(report),
        "detail": report_schema.detail(report),
    }
