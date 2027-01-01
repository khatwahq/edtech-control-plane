"""``audit.record()``: the ONE writer of the audit log (SECURITY_AND_PERMISSIONS.md §7, DEVELOPMENT.md "Audit log").

- **Where**: a success event is recorded INSIDE the transaction of the change it describes (a rolled-back change leaves
  no event, a committed one exactly one). A refused, security-relevant event is recorded after the refusal, outside the
  rolled-back transaction: ``record`` then runs its own short transaction.
- **Chain**: ``record`` locks the chain head row (``SELECT ... FOR NO KEY UPDATE``), takes the next ``seq`` and the
  previous hash, inserts the event and moves the head, all in the caller's transaction. Concurrent appends are
  serialised into one gapless chain. ``hash`` = HMAC-SHA256 over ``canonical(event)`` with a key derived (HKDF,
  ``audit-chain-v1``) from the DATA_KEK ring; ``key_id`` names the ring key, so older rows verify after a rotation.
- **Lock order**: the head lock is the LAST lock of a transaction. After it, the transaction may still read and insert,
  but a statement that locks or changes another row (``SELECT ... FOR ...``, ``UPDATE``, ``DELETE``) raises
  ``LockOrderViolation`` (``lock_guard``, installed on every connection). A path that records and then keeps working
  wraps its transaction body in ``batch()``: its events are appended together when the block ends.
- **Details**: only the fields the action declares (``audit.catalog``), JSON scalars or lists of scalars. Never a
  secret, a one-time value, a session or link id, or personal data: forbidden names are refused here too.

Every event is also written as one JSON line to the ``audit`` logger, after it is appended.
"""

from __future__ import annotations

import datetime as dt
import functools
import inspect
import json
import logging
import re
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from django.db import connection, transaction
from django.db.models import Max
from django.utils import timezone
from rest_framework.exceptions import APIException

from core.net import client_ip
from core.security import constant_time_equals
from vault import services as vault

from . import catalog
from .catalog import OUTCOMES, REFUSED, SUCCESS, label_of  # noqa: F401  (label_of: for the other apps)
from .models import GENESIS_HASH, HEAD_ID, AppendOnlyError, AuditChainHead, AuditEvent, _writer

__all__ = ["GENESIS_HASH", "REFUSED", "SUCCESS", "AppendOnlyError", "LockOrderViolation", "batch", "record"]

logger = logging.getLogger("audit")

PURPOSE = "audit-chain-v1"
HOST, SYSTEM, ANONYMOUS = "host", "system", "anonymous"
_MAX_TEXT = 500
_MAX_ITEMS = 200
_state = threading.local()


class LockOrderViolation(RuntimeError):
    """A row lock or row change after the audit head lock in the same transaction (DEVELOPMENT.md, "Lock order")."""


def visible_events(user):
    """The events ``user`` may read, as the audit page scopes them (``audit.view``; ``own``: the events they did), for
    another app's read-only view of one thing's history."""
    return AuditEvent.objects.for_user(user, "audit.view")


def recorded(action: str, *, outcome: str = SUCCESS, by=None, between=None, **details) -> bool:
    """Whether the log holds an event of ``action`` with ``outcome`` whose details carry each of ``details`` (compared
    as details are stored: a UUID as its text), done by the staff user whose id is ``by`` when it is given, and
    appended within ``between`` (two datetimes, both included) when it is given. A read only. The log is append-only
    for every database client of the application (the triggers of migration 0002), so code that can rewrite other rows
    (``web``: T5) cannot take a recorded event back, and a check made on one cannot be undone by rewriting those
    rows."""
    lookups = {f"details__{name}": _scalar(value) for name, value in details.items()}
    if by is not None:
        lookups["actor_id"] = by
    if between is not None:
        lookups["created_at__range"] = between
    # guard: unscoped-ok: a system check of the log for one recorded decision (no user, no listing)
    return AuditEvent.objects.filter(action=action, outcome=outcome, **lookups).exists()


def newest_by(action: str, name: str) -> dict[str, dt.datetime]:
    """When ``action`` last succeeded, for each value of its detail ``name``: a day beside a thing, and nothing of who
    did it."""
    key = f"details__{name}"
    # guard: unscoped-ok: the newest moments of one action by one of its codes (no user, no listing)
    rows = AuditEvent.objects.filter(action=action, outcome=SUCCESS).order_by().values_list(key)
    return {code: at for code, at in rows.annotate(at=Max("created_at")) if code}


# --- the canonical form and the MAC --------------------------------------------------------------------------------


def _timestamp(value: dt.datetime) -> str:
    return value.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def canonical(event: dict) -> bytes:
    """The bytes the hash covers: JSON with sorted keys, no spaces, ASCII only, so one event has one serialization."""
    body = {
        "v": 1,
        "seq": event["seq"],
        "created_at": _timestamp(event["created_at"]),
        "actor_id": str(event["actor_id"]) if event["actor_id"] is not None else None,
        "actor_label": event["actor_label"],
        "action": event["action"],
        "target_type": event["target_type"],
        "target_id": event["target_id"],
        "outcome": event["outcome"],
        "request_id": event["request_id"],
        "ip": event["ip"],
        "details": event["details"],
        "prev_hash": event["prev_hash"],
        "key_id": event["key_id"],
    }
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def compute_hash(event: dict) -> str:
    return vault.keyed_mac(PURPOSE, event["key_id"], canonical(event))


# --- validation ----------------------------------------------------------------------------------------------------


def _scalar(value: Any) -> Any:
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, dt.datetime):
        return _timestamp(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, str):
        return value[:_MAX_TEXT]
    raise TypeError(f"audit details hold strings, integers, booleans, null or lists of them, not {type(value)!r}")


def clean_details(action: str, details: dict | None, outcome: str) -> dict:
    """Refuses a field the action does not declare (``refusal`` is allowed on a refused event) and any field whose
    name could carry a secret or personal data."""
    allowed = catalog.get(action).details | ({"refusal"} if outcome == REFUSED else set())
    cleaned = {}
    for name, value in (details or {}).items():
        if catalog.forbidden_field(name):
            raise ValueError(f"audit details must not carry {name!r}")
        if name not in allowed:
            raise ValueError(f"{action!r} does not declare the detail field {name!r}")
        if isinstance(value, list | tuple | set | frozenset):
            items = sorted(value, key=str) if isinstance(value, set | frozenset) else list(value)
            cleaned[name] = [_scalar(item) for item in items[:_MAX_ITEMS]]
        else:
            cleaned[name] = _scalar(value)
    return cleaned


def _current(action: str) -> str:
    entry = catalog.get(action)
    if entry.legacy:
        raise ValueError(f"{action!r} is a legacy audit action: old events only")
    return entry.key


def _actor(actor) -> tuple[Any, str]:
    if actor is None:
        return None, ANONYMOUS
    if actor in (HOST, SYSTEM):
        return None, actor
    if isinstance(actor, str):
        raise ValueError(f"unknown actor {actor!r}: a staff user, 'host', 'system' or None")
    return actor.pk, (getattr(actor, "email", "") or str(actor.pk))[:254]


# --- the writer ----------------------------------------------------------------------------------------------------


def record(
    action: str,
    *,
    actor=None,
    target_type: str = "",
    target_id: Any = None,
    outcome: str = SUCCESS,
    request=None,
    details: dict | None = None,
) -> dict:
    """Records one event and returns it (without its chain fields when it waits in a ``batch``).

    ``actor``: the staff user who acted, ``"host"`` for a host command, ``"system"`` for a beat task, None when nobody
    is signed in. ``request`` gives the request id and the client address."""
    if outcome not in OUTCOMES:
        raise ValueError(f"unknown outcome {outcome!r}")
    actor_id, label = _actor(actor)
    event = {
        "actor_id": actor_id,
        "actor_label": label,
        "action": _current(action),
        "target_type": (target_type or "")[:32],
        "target_id": str(target_id)[:64] if target_id is not None else "",
        "outcome": outcome,
        # the server-generated id only: an X-Request-ID a client chose never reaches the table
        "request_id": str(getattr(request, "server_request_id", "") or "")[:64],
        "ip": (client_ip(request) or "") if request is not None else "",
        "details": clean_details(action, details, outcome),
    }
    pending = getattr(_state, "pending", None)
    if pending is not None:
        pending.append(event)
        return event
    _append([event])
    return event


@contextmanager
def batch():
    """Holds the events recorded inside the block and appends them, in order, when the block ends normally: the head
    lock is then the last lock of the transaction. Must run inside the transaction of the change; a block that raises
    appends nothing. Nested blocks join the outermost; a nested one that raises takes its own events back, so a caller
    that catches the error (its savepoint is undone) records nothing that did not happen."""
    joined = getattr(_state, "pending", None)
    if joined is not None:
        before = len(joined)
        try:
            yield
        except BaseException:
            del joined[before:]
            raise
        return
    if not connection.in_atomic_block:
        raise RuntimeError("audit.batch() runs inside the transaction of the change it records")
    _state.pending = []
    try:
        yield
    except BaseException:
        _state.pending = None
        raise
    events, _state.pending = _state.pending, None
    if events and not connection.needs_rollback:  # set_rollback(True): the change is undone, so is its record
        _append(events)


def _append(events: list[dict]) -> None:
    key_id = vault.current_key_id()
    with transaction.atomic():
        # guard: unscoped-ok: the chain head, locked to append (lock order: the last lock of the transaction)
        head = AuditChainHead.objects.select_for_update(no_key=True).get(pk=HEAD_ID)
        _mark_head_locked()
        seq, prev_hash = head.seq, head.hash
        now = timezone.now()
        token = _writer.set(True)
        try:
            for event in events:
                seq += 1
                event.update(seq=seq, created_at=now, prev_hash=prev_hash, key_id=key_id)
                event["hash"] = compute_hash(event)
                AuditEvent(**event).save()
                prev_hash = event["hash"]
        finally:
            _writer.reset(token)
        # guard: unscoped-ok: moves the chain head this transaction holds
        AuditChainHead.objects.filter(pk=HEAD_ID).update(seq=seq, hash=prev_hash, updated_at=now)
    lines = [json.dumps(event, sort_keys=True, default=str) for event in events]
    transaction.on_commit(lambda: [logger.info("audit %s", line) for line in lines])  # only what was committed


# --- refused privileged actions ------------------------------------------------------------------------------------


def security_refusal(exc: BaseException) -> str | None:
    """The refusal code of a security-relevant refusal, else None: a 403 (escalation, not a subset, own account or
    role, Owner-only, step-up required), a 401 (the session ended), a 409 ``stale_version`` (a version conflict), or
    any refusal its exception marks ``audited`` (e.g. crm's write on a lost prospect)."""
    if not isinstance(exc, APIException):
        return None
    code = str(getattr(exc, "code", "") or exc.default_code)
    # guard: not-a-secret: compares an API error code to a fixed literal
    if exc.status_code in (401, 403) or code == "stale_version" or getattr(exc, "audited", False) is True:
        return code
    return None


def refusals(action: str, *, target_type: str = "", target_arg: str | None = None):
    """Decorates a privileged service ``f(actor, ..., request=...)``: when it raises a security-relevant refusal, one
    ``refused`` event is recorded AFTER the refusal (its transaction is rolled back by then, so ``record`` runs its
    own short transaction), then the exception goes on. Other errors (400, 404, a name taken) are not recorded."""

    def decorate(function):
        signature = inspect.signature(function)

        @functools.wraps(function)
        def wrapper(*args, **kwargs):
            try:
                return function(*args, **kwargs)
            except Exception as exc:
                code = security_refusal(exc)
                if code is not None and connection.in_atomic_block and connection.needs_rollback:
                    logger.warning("refused %s not recorded: the enclosing transaction is being rolled back", action)
                elif code is not None:
                    bound = signature.bind_partial(*args, **kwargs).arguments
                    target = bound.get(target_arg) if target_arg else None
                    record(
                        action,
                        actor=bound.get("actor"),
                        target_type=target_type,
                        target_id=getattr(target, "pk", None),
                        outcome=REFUSED,
                        request=bound.get("request"),
                        details={"refusal": code},
                    )
                raise

        return wrapper

    return decorate


# --- the lock-order guard ------------------------------------------------------------------------------------------

_HEAD_TABLE = AuditChainHead._meta.db_table
_EVENT_TABLE = AuditEvent._meta.db_table
_ROW_LOCK = re.compile(r"\bFOR\s+(NO\s+KEY\s+UPDATE|UPDATE|KEY\s+SHARE|SHARE)\b|^\s*(UPDATE|DELETE)\b", re.I)


class _HeadMarker:
    """A no-op on-commit callback: Django drops it when the transaction (or the savepoint) that registered it commits
    or rolls back, so its presence says "this transaction still holds the head lock"."""

    def __call__(self) -> None:
        return None


def _mark_head_locked() -> None:
    """Remembers which transaction now holds the head lock: the outermost block that is not a test's own wrapping
    block, and that block's savepoint id when a test wraps it. An ``Atomic`` used as a decorator is one object reused
    by every call, so the block alone does not identify a transaction."""
    blocks = connection.atomic_blocks
    index = next((i for i, block in enumerate(blocks) if not getattr(block, "_from_testcase", False)), None)
    if index is None:
        connection.audit_head = None
        return
    marker = _HeadMarker()
    transaction.on_commit(marker)
    savepoint = connection.savepoint_ids[index - 1] if index > 0 else None
    connection.audit_head = (index, blocks[index], savepoint, marker)


def _holds_head(conn) -> bool:
    state = getattr(conn, "audit_head", None)
    if state is None:
        return False
    index, block, savepoint, marker = state
    if len(conn.atomic_blocks) <= index or conn.atomic_blocks[index] is not block:
        return False
    if index > 0 and savepoint is not None and conn.savepoint_ids[index - 1] != savepoint:
        return False
    return any(entry[1] is marker for entry in conn.run_on_commit)


def lock_guard(execute, sql, params, many, context):
    """A database execute wrapper: refuses a row lock or row change after the head lock in the same transaction."""
    conn = context["connection"]
    if (
        getattr(conn, "audit_head", None) is not None
        and _ROW_LOCK.search(sql or "")
        and _HEAD_TABLE not in sql
        and _EVENT_TABLE not in sql
        and _holds_head(conn)
    ):
        raise LockOrderViolation(
            "a row lock or row change after the audit head lock: record the event last, or wrap the transaction "
            "body in audit.batch() (DEVELOPMENT.md, 'Lock order')"
        )
    return execute(sql, params, many, context)


def install_lock_guard(sender=None, connection=None, **kwargs) -> None:
    if connection is not None and lock_guard not in connection.execute_wrappers:
        connection.execute_wrappers.append(lock_guard)


# --- verification and anchor ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Break:
    seq: int
    problem: str


@dataclass(frozen=True)
class Report:
    checked: int
    last_seq: int
    breaks: tuple[Break, ...]

    @property
    def ok(self) -> bool:
        return not self.breaks


def _row_event(row: AuditEvent) -> dict:
    return {
        "seq": row.seq,
        "created_at": row.created_at,
        "actor_id": row.actor_id,
        "actor_label": row.actor_label,
        "action": row.action,
        "target_type": row.target_type,
        "target_id": row.target_id,
        "outcome": row.outcome,
        "request_id": row.request_id,
        "ip": row.ip,
        "details": row.details,
        "prev_hash": row.prev_hash,
        "key_id": row.key_id,
    }


def verify_chain(from_seq: int = 1, prev_hash: str | None = None) -> Report:
    """Recomputes the chain from ``from_seq`` (1: the genesis) with every key of the ring. Reports the first break:
    a gap, a duplicate or out-of-order seq, a wrong ``prev_hash``, a wrong hash, an unknown key id, or a head row that
    does not name the last event. ``prev_hash`` is the trusted hash of event ``from_seq - 1`` (a stored anchor or a
    retention checkpoint); without it, that row's own hash is used.

    The events and the head row are read in one snapshot (a REPEATABLE READ, read-only transaction), so an append
    committed while the log is read cannot make the head look ahead of the log (a false break). Called inside a
    transaction, the caller's transaction is used as it is."""
    if connection.in_atomic_block:
        return _verify_chain(from_seq, prev_hash)
    with transaction.atomic():
        # guard: unscoped-ok: sets this transaction's isolation level; reads and writes no row
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        return _verify_chain(from_seq, prev_hash)


def _verify_chain(from_seq: int, prev_hash: str | None) -> Report:
    known = vault.key_ids()
    expected_seq = from_seq
    if prev_hash is None and from_seq == 1:
        prev_hash = GENESIS_HASH
    elif prev_hash is None:
        # guard: unscoped-ok: host-side verification reads the whole log
        anchor = AuditEvent.objects.filter(seq=from_seq - 1).order_by("id").first()
        if anchor is None:
            return Report(0, 0, (Break(from_seq - 1, "missing (the start of the range)"),))
        prev_hash = anchor.hash
    checked, last_seq = 0, from_seq - 1
    # guard: unscoped-ok: host-side verification reads the whole log
    rows = AuditEvent.objects.filter(seq__gte=from_seq).order_by("seq", "id").iterator(chunk_size=2000)
    for row in rows:
        checked += 1
        problem = None
        if row.seq == last_seq and checked > 1:
            problem = "duplicate seq"
        elif row.seq > expected_seq:
            return Report(checked, last_seq, (Break(expected_seq, f"gap: next row is seq {row.seq}"),))
        elif row.seq < expected_seq:
            problem = "out of order"
        elif row.key_id not in known:
            problem = f"unknown key id {row.key_id}"
        elif not constant_time_equals(row.prev_hash, prev_hash):
            problem = "wrong prev_hash"
        elif not constant_time_equals(row.hash, compute_hash(_row_event(row))):
            problem = "wrong hash"
        if problem:
            return Report(checked, last_seq, (Break(row.seq, problem),))
        expected_seq, prev_hash, last_seq = row.seq + 1, row.hash, row.seq
    # guard: unscoped-ok: host-side verification reads the chain head
    head = AuditChainHead.objects.filter(pk=HEAD_ID).first()
    if head is None:
        return Report(checked, last_seq, (Break(last_seq, "the chain head row is missing"),))
    if head.seq != last_seq or not constant_time_equals(head.hash, prev_hash):
        return Report(
            checked, last_seq, (Break(last_seq + 1, f"the head names seq {head.seq}, the log ends at {last_seq}"),)
        )
    return Report(checked, last_seq, ())


def anchor_line() -> str:
    """One line to store OFF the server: the head's seq, the time now (UTC) and the head hash."""
    # guard: unscoped-ok: host-side command reads the chain head
    head = AuditChainHead.objects.get(pk=HEAD_ID)
    return f"seq={head.seq} at={_timestamp(timezone.now())} head={head.hash}"
