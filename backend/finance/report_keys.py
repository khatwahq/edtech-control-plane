"""A server's monthly report keys (design/finance.md §2.3, §7.1, §7.2): trust, retire, revoke. API only; the screen is
F7's.

Each needs an Owner or a holder of ``servers.secrets`` (dangerous), and a **fresh step-up** (purpose
``finance.report_key``, single use), and is audited with the server and the fingerprints, never anything else.

- **trust** a ``pending`` key, naming its fingerprint as the platform's installer printed it on the server (a typed or
  pasted value that differs is refused, ``fingerprint_mismatch``): the person compares, the panel never trusts on
  first sight. The server's trusted key, if any, is retired in the same transaction (a rotation): its old reports stay
  verifiable with it.
- **retire** the ``trusted`` key: the server's reports are refused until another key is trusted.
- **revoke** a pending, trusted or retired key (a suspected leak), final: the reports it signed are **marked**
  (``signer_revoked``), never deleted.

**From the server's own prepare** (GAP 4c; owner 16 Dec 14:12, the installer route): when the panel's "Prepare
server" ends ``ok`` and the setup's result line named its report key, ``pin_from_prepare`` records that fingerprint
for the server (``ReportKeyPin``). The monthly ingest then trusts that key on first sight, as the system, audited
(``finance.report_key_trusted``, reason ``prepare_pinned``), only under :func:`pinned_prepare`'s rule. Every other
key stays ``pending`` for a person.

Every change names the key's ``version`` (missing: 428; stale: 409). Lock order: the actor (step 1), the ``Server`` row
(step 2b), the server's key rows, the session (step 3), the step-up, the writes, the audit event (last).
"""

from __future__ import annotations

import re

from django.db import transaction
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from fleet.models import Server
from rbac import services as rbac

from .exceptions import Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .models import FINGERPRINT, MonthlyReport, ReportKeyPin, ReportSigningKey

PURPOSE = "finance.report_key"  # the step-up purpose (accounts.services.STEP_UP_PURPOSES)
PERMISSION = "servers.secrets"
State = ReportSigningKey.State


PREPARE_PINNED = "prepare_pinned"  # the audit reason of a trust from the server's own prepare
_FINGERPRINT = re.compile(FINGERPRINT)


def pin_from_prepare(server_id, prepare_id, fingerprint: str) -> bool:
    """Called by ``deployments.provisioning`` when a prepare of ``server_id`` ends ``ok`` and its setup's result line
    named the server's report key. Records (or replaces) the server's pin; False, recording nothing, for anything but
    exactly ``sha256:<64 lowercase hex>``. In the caller's transaction; no audit event of its own (the prepare's
    ``server.prepare_finished`` carries the fingerprint)."""
    if not isinstance(fingerprint, str) or not _FINGERPRINT.fullmatch(fingerprint):
        return False
    # guard: unscoped-ok: system write by the prepare that read the fingerprint over pinned SSH
    ReportKeyPin.objects.update_or_create(
        server_id=server_id,
        defaults={"fingerprint": fingerprint, "prepare_id": prepare_id, "pinned_at": timezone.now()},
    )
    return True


def pinned_prepare(server: Server, fingerprint: str):
    """The id of the prepare whose pin lets the system trust ``fingerprint`` for ``server`` on first sight, or None.

    Only when all hold: the server's pin (recorded by a prepare that ended ``ok``) is exactly this fingerprint; the
    server has no trusted key (a rotation candidate always waits for a person); and no server has this fingerprint
    revoked. The caller has already checked that the presented public key hashes to ``fingerprint`` and that this
    server has never seen it."""
    # guard: unscoped-ok: the reporting server's own pin (system read by the ingest)
    pin = ReportKeyPin.objects.filter(server=server).first()
    if pin is None or pin.fingerprint not in (fingerprint,):
        return None
    # guard: unscoped-ok: system read by the ingest; states only
    keys = ReportSigningKey.objects.all()
    if keys.filter(server=server, state=State.TRUSTED).exists():
        return None
    if keys.filter(fingerprint=fingerprint, state=State.REVOKED).exists():
        return None
    return pin.prepare_id


def _require(actor, permissions: dict) -> None:
    if PERMISSION not in permissions and not rbac.is_owner(actor):
        raise Forbidden("You need the servers.secrets permission, or to be an Owner.", "permission_denied")


def _gate(actor) -> None:
    _require(actor, rbac.effective_permissions(actor))


# Checked by the view before it reads the request or looks anything up, so a refused caller learns nothing.
@audit.refusals("finance.report_key_trusted", target_type="server")
def may_trust(actor, *, request=None) -> None:
    _gate(actor)


@audit.refusals("finance.report_key_retired", target_type="server")
def may_retire(actor, *, request=None) -> None:
    _gate(actor)


@audit.refusals("finance.report_key_revoked", target_type="server")
def may_revoke(actor, *, request=None) -> None:
    _gate(actor)


def _locked(key_id) -> tuple[Server, ReportSigningKey, list[ReportSigningKey]]:
    # guard: unscoped-ok: the key the caller named; the caller holds servers.secrets or is an Owner (checked first)
    found = ReportSigningKey.objects.filter(pk=key_id).values_list("server_id", flat=True).first()
    if found is None:
        raise NotFound("This key does not exist.", "not_found")
    # guard: unscoped-ok: the key's server, locked (step 2b)
    server = Server.objects.select_for_update(no_key=True).get(pk=found)
    # guard: unscoped-ok: the locked server's keys, locked
    keys = list(ReportSigningKey.objects.select_for_update().filter(server=server).order_by("first_seen_at", "id"))
    key = next(row for row in keys if row.pk == key_id or str(row.pk) == str(key_id))
    return server, key, keys


def _check_version(seen: int | None, current: int) -> None:
    if seen is None:
        raise VersionRequired("Name the version this change was made on.", "version_required")
    if seen != current:
        raise StaleVersion()


def _step_up(actor, request) -> None:
    rbac.require_session(actor, request)
    accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)


def _save(key: ReportSigningKey, *fields: str) -> None:
    key.version += 1
    key.save(update_fields=[*fields, "version", "updated_at"])


@audit.refusals("finance.report_key_trusted", target_type="server")
def trust(actor, key_id, *, fingerprint: str, version: int | None, request=None) -> ReportSigningKey:
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(actor, permissions)
        server, key, keys = _locked(key_id)
        _check_version(version, key.version)
        if key.state != State.PENDING:
            raise Conflict("Only a pending key can be trusted.", "not_pending")
        if (fingerprint or "").strip().lower() not in (key.fingerprint,):
            raise Invalid(
                "This is not the key's fingerprint: compare it with the one printed on the server.",
                "fingerprint_mismatch",
            )
        _step_up(actor, request)
        now = timezone.now()
        retired = []
        for old in keys:
            if old.state == State.TRUSTED:
                old.state, old.retired_at = State.RETIRED, now
                _save(old, "state", "retired_at")
                retired.append(old.fingerprint)
        key.state, key.trusted_by, key.trusted_at = State.TRUSTED, actor, now
        _save(key, "state", "trusted_by", "trusted_at")
        audit.record(
            "finance.report_key_trusted",
            actor=actor,
            target_type="server",
            target_id=server.pk,
            request=request,
            details={"server_id": str(server.pk), "fingerprint": key.fingerprint, "retired_fingerprints": retired},
        )
    return key


@audit.refusals("finance.report_key_retired", target_type="server")
def retire(actor, key_id, *, version: int | None, request=None) -> ReportSigningKey:
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(actor, permissions)
        server, key, _keys = _locked(key_id)
        _check_version(version, key.version)
        if key.state != State.TRUSTED:
            raise Conflict("Only the trusted key can be retired.", "not_trusted")
        _step_up(actor, request)
        key.state, key.retired_at = State.RETIRED, timezone.now()
        _save(key, "state", "retired_at")
        audit.record(
            "finance.report_key_retired",
            actor=actor,
            target_type="server",
            target_id=server.pk,
            request=request,
            details={"server_id": str(server.pk), "fingerprint": key.fingerprint},
        )
    return key


@audit.refusals("finance.report_key_revoked", target_type="server")
def revoke(actor, key_id, *, version: int | None, request=None) -> ReportSigningKey:
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(actor, permissions)
        server, key, _keys = _locked(key_id)
        _check_version(version, key.version)
        if key.state == State.REVOKED:
            raise Conflict("This key is already revoked.", "already_revoked")
        _step_up(actor, request)
        key.state, key.revoked_by, key.revoked_at = State.REVOKED, actor, timezone.now()
        _save(key, "state", "revoked_by", "revoked_at")
        # guard: unscoped-ok: the reports the revoked key signed: marked, never deleted
        marked = MonthlyReport.objects.filter(signer=key, signer_revoked=False)
        count = marked.update(signer_revoked=True, updated_at=timezone.now())
        audit.record(
            "finance.report_key_revoked",
            actor=actor,
            target_type="server",
            target_id=server.pk,
            request=request,
            details={"server_id": str(server.pk), "fingerprint": key.fingerprint, "reports_marked": count},
        )
    return key
