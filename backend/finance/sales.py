"""The platform's signed sales events (``edtech-sales/1``): the receiver.

``POST https://<hooks host>/hooks/sales/``: the platform's sender (``backend/reporting_agent/sales.py`` of the platform
repository, merged) signs one batch of at most 50 events and posts it with the agent's report token. This module is
the panel's side; the platform's code is the truth for the bytes, this note for what the panel does with them.

The body is the monthly report's envelope ``{payload, signed_by, sig, public?}``; the signed bytes are
``b"edtech-sales/1\\n"`` + payload (the payload bytes exactly as sent, never re-serialised). Verified in this order:

0. **The flag** ``SALES_RECEIVER_ENABLED`` (off by default): off answers ``410 sales_disabled``, which makes the sender
   wait six hours (a 404 would make it retry every five minutes).
1. **Token and source**, **rate** (``SALES_BATCHES_PER_HOUR`` per server; ``429 too_many``), **size** (JSON, no
   encoding, a length, at most 32 KB: the monthly report's steps, the same code).
2. **The envelope**, then **the key**: ``signed_by`` must name a TRUSTED ``ReportSigningKey`` of the token's server
   (``422 key_pending``, ``unknown_key``, ``key_retired``, ``key_revoked``, ``key_limit``, ``key_mismatch``, as F2).
3. **The Ed25519 signature** over the prefix and the payload bytes (``422 bad_signature``). Nothing of the payload is
   parsed before this step passes.
4. **The payload** (strict JSON, exact keys, integers only, ``kind`` and ``order_status`` from the known values
   below), then ``server`` and ``client`` against the token's server and its client (``422 wrong_server``,
   ``wrong_client``).
5. **Which server may write**: ``seq`` belongs to the CLIENT, not to a server record, because it comes from the
   platform's database, which moves with the client: a new or re-registered server goes on from N. So only one server
   at a time adds to a client's stream: its business source (``Client.business_source``, design/observability.md §7.3),
   or, while there is none, a server that is the client's only one that could run the platform. Any other server gets
   ``403 not_business_source`` and a warning alert; nothing is kept, and its sender keeps the events and asks again in
   ten minutes. A stale old server therefore cannot take sequence numbers from the current one.
6. **The events**, in one transaction under the client's and then the server's row lock. A new ``stream`` is not a
   reset. For each event in order, with ``head`` the last contiguous ``seq`` held for the client (events and
   candidates):

   - ``seq`` more than ``head + 1``: a gap: this and every later event of the batch are not kept, and a warning
     alert says so (the sender only resends what it was not told was accepted, so a gap does not heal by itself);
   - ``seq`` held (or ``event_id`` held) with identical content: a no-op, counted as accepted;
   - ``seq`` or ``event_id`` held with different content: a ``SalesEventCandidate`` and a CRITICAL alert; the event
     counts as handled, nothing is applied (the first one stays);
   - else it is stored (``SalesEvent``) and ``head`` moves on.

**A restored or recreated platform database** gives out numbers the panel already holds, with other event ids: they
are kept as candidates with the critical alert, never applied and never refused, so nothing is overwritten and the
sender does not get stuck; once its ``seq`` passes ``head`` events are stored normally. The contract carries no database
identity, so the panel cannot tell a new database from a forgery: a person compares.

**Known values** (``KINDS``, ``ORDER_STATUSES``): another one refuses the whole batch with ``422 unknown_value``, and
the sender then STOPS until its agent restarts (nothing is lost: the events stay in its outbox). So a new value is added
here and the panel deployed FIRST, and only then the platform that sends it.

The answer is ``200 {"accepted_through": head}``: the last contiguous ``seq``. Events are append-only: no update or
delete path exists in the API, the models or the database. Other refusals keep nothing of the body (a code only); a
key refusal and a conflict go to the audit log, ordinary accepted events do not (they are their own log), and no
amount is ever in the audit log, an alert or a log line.

Lock order: the ``Client`` row, the ``Server`` row (step 2b), then the alerts and the audit events (``audit.batch``).
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import pairwise

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import OuterRef, Subquery
from django.db.models.functions import Coalesce, Greatest
from django.utils import timezone

from audit import services as audit
from core.security import constant_time_equals
from fleet.models import DELIVERY_STATUSES, Client, Server
from monitoring import services as monitoring
from notifications import services as alerts
from notifications.models import Severity, Subject

from . import monthly, report_signature
from . import monthly_schema as schema
from .models import MAX_SALES_CANDIDATES, VIEW, SalesEvent, SalesEventCandidate

PATH = "sales"  # the counters of this path of the agent's channel
SCHEMA = "edtech-sales/1"
BATCH_MAX = 50  # events in one batch (the sender's BATCH_MAX)
MAX_BYTES = 32 * 1024  # the whole request body (the sender's BODY_MAX; the edge refuses more too)
CONFLICT = "finance.sales_conflict"
GAP = "finance.sales_gap"
OTHER_SERVER = "finance.sales_other_server"
# What the platform sends (payments.SaleEvent.KIND_CHOICES, payments/choices.py ORDER_STATUS_CHOICES), and the planned
# "adjusted" kind (a signed correction: a partial refund or an edited total). See the module note before adding one.
KINDS = frozenset({"paid", "reversed", "adjusted"})
ORDER_STATUSES = frozenset({"PENDING", "PAID", "CANCELLED"})
KEY_REFUSALS = frozenset(
    {"unknown_key", "key_pending", "key_retired", "key_revoked", "key_limit", "key_mismatch", "test_key"}
)
PAYLOAD_KEYS = ("schema", "server", "client", "stream", "events")
EVENT_KEYS = (
    "event_id",
    "seq",
    "order_ref",
    "kind",
    "amount_minor",
    "currency",
    "exponent",
    "occurred_at",
    "order_status",
)
_STREAM = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_STAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
MAX_SEQ = 2**62
MAX_AMOUNT = 10**15  # a bound, not a rule of money: a signed event beyond it is a bug on the sender's side
MAX_EXPONENT = 9


@dataclass(frozen=True)
class Answer:
    status: int
    code: str = ""
    accepted_through: int | None = None


def content_sha256(event: dict) -> str:
    """The SHA-256 of an event's fields as one canonical text: two events have the same content when these match."""
    canonical = json.dumps({key: event[key] for key in EVENT_KEYS}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


# --- receiving ----------------------------------------------------------------------------------------------------


def receive(request) -> Answer:
    if not settings.SALES_RECEIVER_ENABLED:
        return Answer(410, "sales_disabled")
    now = timezone.now()
    token, refusal = monitoring.report_sender(request, now, PATH)
    if refusal is not None:
        return Answer(refusal.status, refusal.code)
    server = token.server
    if _count(f"{PATH}:server:{server.pk}:{int(now.timestamp() // 3600)}", 7200) > settings.SALES_BATCHES_PER_HOUR:
        return Answer(429, "too_many")
    problem = monitoring.report_body_problem(request, MAX_BYTES)
    if problem is not None:
        return Answer(problem.status, problem.code)
    try:
        envelope = schema.parse_envelope(request.body)
    except schema.Invalid as exc:
        return Answer(422, exc.code)
    signer, refused = monthly._signer(server, envelope, now, _refuse)
    if refused is not None:
        return refused
    prefix = report_signature.SALES_PREFIX
    if not report_signature.verify(bytes(signer.public_bytes), envelope["signature"], envelope["payload"], prefix):
        return Answer(422, "bad_signature")
    try:
        batch = parse(envelope["payload"])
    except schema.Invalid as exc:
        return Answer(422, exc.code)
    return _accept(server, signer, batch, now)


def _accept(token_server: Server, signer, batch: dict, now: datetime) -> Answer:
    with transaction.atomic(), audit.batch():
        # guard: unscoped-ok: re-reads the token's own server's client id, to lock the client first
        client_id = Server.objects.filter(pk=token_server.pk).values_list("client_id", flat=True).first()
        # Two of the client's servers sending at once take turns here, and a change of its business source waits or is
        # seen (step 2b).
        # guard: unscoped-ok: the client of the token's server, locked
        client = Client.objects.select_for_update(no_key=True).filter(pk=client_id).first()
        # guard: unscoped-ok: the token's own server, locked
        server = Server.objects.select_for_update(no_key=True).get(pk=token_server.pk)
        if batch["server"] != str(server.pk):
            return Answer(422, "wrong_server")
        if server.client_id != client_id:  # moved between the read and the lock: the sender backs off and resends
            return Answer(429, "busy")
        if client is None or batch["client"] != client.slug:
            return Answer(422, "wrong_client")
        if not _may_write(server, client):
            _other_server(server, client)
            return Answer(403, "not_business_source")
        return Answer(200, accepted_through=_store(server, client, signer, batch, now))


def _may_write(server: Server, client: Client) -> bool:
    """Whether ``server`` is the one that adds to ``client``'s stream (module note, step 5). Both rows are locked."""
    if client.business_source_id is not None:
        return client.business_source_id == server.pk
    # guard: unscoped-ok: the ingest, only the ids of the locked client's servers
    others = Server.objects.filter(client_id=client.pk, status__in=DELIVERY_STATUSES, archived_at__isnull=True)
    return not others.exclude(pk=server.pk).exists()


def _other_server(server: Server, client: Client) -> None:
    alerts.open_alert(
        OTHER_SERVER,
        Severity.WARNING,
        subject_type=Subject.CLIENT,
        subject_id=client.pk,
        dedupe=f"{OTHER_SERVER}:{server.pk}",
        audience=VIEW,
        text=f"Server {server.label} sends sales events of client {client.name} but is not its business source: "
        "nothing from it is kept. If it is the client's server now, choose it as the business source.",
    )


def _count(key: str, timeout: int) -> int:
    cache.add(key, 0, timeout)
    try:
        return cache.incr(key)
    except ValueError:  # expired between add and incr
        cache.set(key, 1, timeout)
        return 1


def _refuse(server: Server, code: str, now: datetime) -> Answer:
    """A refusal keeps nothing of the body: the code only. A key refusal is audited (a person may have to act)."""
    if code in KEY_REFUSALS:
        with transaction.atomic(), audit.batch():
            audit.record(
                "finance.sales_key_refused",
                actor=audit.SYSTEM,
                target_type="server",
                target_id=server.pk,
                outcome=audit.REFUSED,
                details={"server_id": str(server.pk), "refusal": code},
            )
    return Answer(422, code)


# --- the payload, strictly ------------------------------------------------------------------------------------------


def _int(value, low: int, high: int) -> int:
    if type(value) is not int:  # a bool, a float or a string is refused, never converted
        raise schema.Invalid("bad_number")
    if not low <= value <= high:
        raise schema.Invalid("out_of_range")
    return value


def _known(value, values: frozenset) -> str:
    text = _text(value)
    if text not in values:
        raise schema.Invalid("unknown_value")
    return text


def _text(value, maximum: int = 40) -> str:
    if not isinstance(value, str) or not 0 < len(value) <= maximum or not value.isascii() or not value.isprintable():
        raise schema.Invalid("bad_text")
    return value


def _event(raw) -> dict:
    if not isinstance(raw, dict):
        raise schema.Invalid("bad_shape")
    if set(raw) - set(EVENT_KEYS):
        raise schema.Invalid("unknown_field")
    if set(EVENT_KEYS) - set(raw):
        raise schema.Invalid("missing_field")
    event_id = raw["event_id"]
    if not isinstance(event_id, str) or not _UUID.fullmatch(event_id):
        raise schema.Invalid("bad_text")
    stamp = raw["occurred_at"]
    if not isinstance(stamp, str) or not _STAMP.fullmatch(stamp):
        raise schema.Invalid("bad_text")
    try:
        datetime.strptime(stamp, _STAMP_FORMAT)
    except ValueError:
        raise schema.Invalid("bad_text") from None
    return {
        "event_id": event_id,
        "seq": _int(raw["seq"], 1, MAX_SEQ),
        "order_ref": _text(raw["order_ref"]),
        "kind": _known(raw["kind"], KINDS),
        "amount_minor": _int(raw["amount_minor"], -MAX_AMOUNT, MAX_AMOUNT),
        "currency": _text(raw["currency"]),
        "exponent": _int(raw["exponent"], 0, MAX_EXPONENT),
        "occurred_at": stamp,
        "order_status": _known(raw["order_status"], ORDER_STATUSES),
    }


def parse(payload: bytes) -> dict:
    """The verified payload as a dict, or ``schema.Invalid`` with one fixed code (the input is never echoed)."""
    data = schema._load(payload)
    if not isinstance(data, dict):
        raise schema.Invalid("bad_shape")
    if set(data) - set(PAYLOAD_KEYS):
        raise schema.Invalid("unknown_field")
    if set(PAYLOAD_KEYS) - set(data):
        raise schema.Invalid("missing_field")
    if data["schema"] != SCHEMA:
        raise schema.Invalid("bad_schema")
    for key in ("server", "client"):
        _text(data[key], 64)
    stream = data["stream"]
    if not isinstance(stream, str) or not _STREAM.fullmatch(stream):
        raise schema.Invalid("bad_text")
    events = data["events"]
    if not isinstance(events, list) or not 0 < len(events) <= BATCH_MAX:
        raise schema.Invalid("bad_list")
    parsed = [_event(raw) for raw in events]
    if any(later["seq"] <= earlier["seq"] for earlier, later in pairwise(parsed)):
        raise schema.Invalid("seq_order")  # the sender sends strictly increasing seq; anything else is a bug
    return {"server": data["server"], "client": data["client"], "stream": stream, "events": parsed}


# --- storing ------------------------------------------------------------------------------------------------------


def heads(client_ids) -> dict:
    """Per client, the last contiguous ``seq`` held: events and conflict candidates (only ever stored in order)."""

    def top(model):
        # guard: unscoped-ok: the newest number of each client the caller named
        rows = model.objects.filter(client_id=OuterRef("pk")).order_by("-seq")
        return Coalesce(Subquery(rows.values("seq")[:1]), 0)

    # guard: unscoped-ok: the clients the caller named
    rows = Client.objects.filter(pk__in=client_ids).order_by()
    return dict(rows.values_list("pk", Greatest(top(SalesEvent), top(SalesEventCandidate))))


def _head(client: Client) -> int:
    return heads([client.pk]).get(client.pk, 0)


def _row(server, client, signer, stream, event, digest, now) -> dict:
    return {
        "client": client,
        "server": server,
        "signer": signer,
        "stream": stream,
        "seq": event["seq"],
        "event_id": uuid.UUID(event["event_id"]),
        "order_ref": event["order_ref"],
        "kind": event["kind"],
        "amount_minor": event["amount_minor"],
        "currency": event["currency"],
        "exponent": event["exponent"],
        "occurred_at": datetime.strptime(event["occurred_at"], _STAMP_FORMAT).replace(tzinfo=UTC),
        "order_status": event["order_status"],
        "content_sha256": digest,
        "received_at": now,
    }


def _is_candidate(client: Client, seq: int, digest: str) -> bool:
    # guard: unscoped-ok: the ingest, only the reporting server's client's rows
    return SalesEventCandidate.objects.filter(client=client, seq=seq, content_sha256=digest).exists()


def _store(server: Server, client: Client, signer, batch: dict, now: datetime) -> int:
    head = _head(client)
    for event in batch["events"]:
        seq = event["seq"]
        if seq > head + 1:
            _gap(server, client, head)  # nothing at or after a gap is kept, the sender sends it again
            break
        digest = content_sha256(event)
        event_id = uuid.UUID(event["event_id"])
        # guard: unscoped-ok: the ingest, only the reporting server's client's rows
        by_seq = SalesEvent.objects.filter(client=client, seq=seq).first()
        # guard: unscoped-ok: the ingest, only the reporting server's client's rows
        by_id = SalesEvent.objects.filter(client=client, event_id=event_id).first()
        held = by_seq or by_id
        if held is not None and by_seq == by_id and constant_time_equals(held.content_sha256, digest):
            continue  # a resend of an event already held: nothing changes
        # the seq may be held by a conflict candidate only (an event_id that clashed): the same content is a resend
        if held is None and seq <= head and _is_candidate(client, seq, digest):
            continue
        if held is None:
            # guard: unscoped-ok: system write by the ingest
            SalesEvent.objects.create(**_row(server, client, signer, batch["stream"], event, digest, now))
            head = max(head, seq)
            continue
        clash = "seq" if by_seq is not None else "event_id"
        _keep_candidate(server, client, signer, batch["stream"], event, digest, held, clash, now)
        head = max(head, seq)
    return head


def _gap(server: Server, client: Client, head: int) -> None:
    """A warning for finance readers and Owners: the server sends events past what the panel holds (the platform
    marked them delivered but the panel does not have them, for example the panel was restored to an earlier copy, or
    the sender is broken)."""
    alerts.open_alert(
        GAP,
        Severity.WARNING,
        subject_type=Subject.CLIENT,
        subject_id=client.pk,
        dedupe=f"{GAP}:{client.pk}:{head + 1}",
        audience=VIEW,
        text=f"Sales events of client {client.name} are missing from sequence {head + 1}: nothing after it is kept. "
        f"Check server {server.label}.",
    )


def _keep_candidate(server, client, signer, stream, event, digest, held, clash, now) -> None:
    """Different content under a ``seq`` or an ``event_id`` already held: kept as sent, never applied, with its own
    critical alert (a broken sender or a forgery). Handled: the sender's answer moves past it."""
    seq = event["seq"]
    # guard: unscoped-ok: the ingest, only the reporting server's client's rows
    candidates = list(SalesEventCandidate.objects.filter(client=client, seq=seq))
    known = next((row for row in candidates if constant_time_equals(row.content_sha256, digest)), None)
    if known is not None:
        _conflict(server, client, event, str(known.pk))  # seen again: the same alert
        return
    if len(candidates) >= MAX_SALES_CANDIDATES:
        _conflict(server, client, event, "more", over=True)
        return
    row = _row(server, client, signer, stream, event, digest, now)
    # guard: unscoped-ok: system write by the ingest
    candidate = SalesEventCandidate.objects.create(kept=held, clash=clash, **row)
    audit.record(
        "finance.sales_candidate_kept",
        actor=audit.SYSTEM,
        target_type="client",
        target_id=client.pk,
        details={
            "client_id": str(client.pk),
            "server_id": str(server.pk),
            "candidate_id": str(candidate.pk),
            "seq": seq,
            "event_id": event["event_id"],
            "clash": clash,
            "content_sha256": digest,
            "kept_content_sha256": held.content_sha256,
        },
    )
    _conflict(server, client, event, str(candidate.pk))


def _conflict(server: Server, client: Client, event: dict, key: str, *, over: bool = False) -> None:
    """Critical, for finance readers and Owners only (the audience of the monthly conflict); no amount in the text."""
    what = (
        f"More than {MAX_SALES_CANDIDATES} different sales events of client {client.name} claim sequence "
        f"{event['seq']}: the ones past {MAX_SALES_CANDIDATES} are not kept."
        if over
        else f"Two different sales events of client {client.name} claim sequence {event['seq']} or the same event "
        "id: the first one counts and the other is kept for a person."
    )
    alerts.open_alert(
        CONFLICT,
        Severity.CRITICAL,
        subject_type=Subject.CLIENT,
        subject_id=client.pk,
        dedupe=f"{CONFLICT}:{client.pk}:{event['seq']}:{key}",
        audience=VIEW,
        text=f"{what} A platform database restored or recreated, a broken sender or a forged event; check server "
        f"{server.label}.",
    )
