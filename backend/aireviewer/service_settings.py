"""The AI service's own runtime settings (decision 57): read, changed and their history. The service keeps the values
and the history; the panel keeps neither.

- **Who.** Read with ``aireviewer.view``. Change with ``aireviewer.manage`` and a step-up; a setting the service marks
  ``owner_only``, by an Owner alone. The service trusts the panel for that, so the mark is read from the service in the
  same request, on the version being changed. A setting it does not name, or that the panel cannot read, is refused.
- **Prices** are our costs: hidden from who holds neither ``aireviewer.costs`` nor ``aireviewer.manage``, as the
  service's rates in the Providers tab (whoever changes a price must see it).
- **Audit:** the names of the settings and the versions, never a value. The service is given the person's opaque id.

The write: the read, then one short transaction (the actor, step 1 of the lock order; the session and the step-up, step
3; the ``started`` event), then the call with no lock held, then a ``done`` or ``failed`` event."""

from __future__ import annotations

import uuid

from django.db import transaction
from rest_framework.exceptions import ValidationError

from accounts import services as accounts
from accounts.models import StaffUser
from audit import services as audit
from rbac import services as rbac

from . import client as service
from .exceptions import Conflict, SettingsConflict, SettingsForbidden, StaleVersion, VersionRequired
from .models import COSTS, MANAGE, VIEW
from .services import TENANT_PURPOSE, _failed, _require, _require_enabled

TARGET = "ai_service"
HISTORY_PAGE, HISTORY_MAX = 50, 200  # the service's own

_REFUSED = {
    service.PROVIDER_NOT_CONFIGURED: "A provider this needs has no key on the AI server yet.",
    service.MODEL_NOT_WORKING: "The new model did not answer a test call. Nothing was changed.",
    service.TOO_MANY_CHECKS: "Too many new models were tried in the last hour. Try again later.",
}


def _not_supported() -> Conflict:
    return Conflict("The AI server does not have this option yet. Update it first.", "service_settings_not_supported")


def _is_missing(exc: service.ServiceError) -> bool:
    # guard: not-a-secret: compares the service client's fixed error code
    return exc.code == service.NOT_FOUND


# --- reads ----------------------------------------------------------------------------------------------------------


def _now() -> service.ServiceSettings | None:
    """The settings as the service has them; None: an older service without them."""
    try:
        return service.get_settings()
    except service.ServiceError as exc:
        if _is_missing(exc):
            return None
        raise _failed(exc) from None


def _names(ids) -> dict[str, str]:
    """The names of the people behind the ids the service gives back; one the panel does not know has none."""
    known = {}
    for value in {i for i in ids if i}:
        try:
            known[uuid.UUID(value)] = value
        except ValueError:
            continue
    # guard: unscoped-ok: only the names of who changed these settings, for a reader of this history
    people = StaffUser.objects.filter(pk__in=list(known)).values_list("pk", "name")
    return {known[pk]: name for pk, name in people}


def _sees_prices(actor) -> bool:
    held = rbac.effective_permissions(actor)
    return COSTS in held or MANAGE in held


def _hidden(name: str, sees_prices: bool) -> bool:
    return name in service.PRICE_SETTINGS and not sees_prices


def _shown(value):
    return list(value) if isinstance(value, tuple) else value


def _data(actor, now: service.ServiceSettings) -> dict:
    sees_prices = _sees_prices(actor)
    rows = []
    for name, row in now.settings.items():
        hidden = _hidden(name, sees_prices)
        rows.append(
            {
                "name": name,
                "value": None if hidden else _shown(row.value),
                "default": None if hidden else _shown(row.default),
                "hidden": hidden,
                "source": row.source,
                "problem": row.problem,
                "owner_only": row.owner_only,
                "type": row.type,
                "unit": row.unit,
                "min": row.min,
                "max": row.max,
                "choices": _shown(row.choices),
            }
        )
    return {
        "supported": True,
        "version": now.version,
        "changed_at": now.changed_at,
        "changed_by_name": _names([now.changed_by]).get(now.changed_by),
        "settings": rows,
        "incomplete": now.incomplete,
    }


NOT_SUPPORTED = {
    "supported": False,
    "version": None,
    "changed_at": None,
    "changed_by_name": None,
    "settings": [],
    "incomplete": False,
}


def read(actor) -> dict:
    _require(actor, VIEW)
    _require_enabled()
    now = _now()
    return dict(NOT_SUPPORTED) if now is None else _data(actor, now)


def history(actor, *, before: int | None = None, limit: int = HISTORY_PAGE) -> dict:
    """The changes, newest first. ``next_before`` asks for the page after this one; null: this is the last."""
    _require(actor, VIEW)
    _require_enabled()
    try:
        rows = service.settings_history(before, limit)
    except service.ServiceError as exc:
        if _is_missing(exc):
            return {"supported": False, "results": [], "next_before": None}
        raise _failed(exc) from None
    sees_prices, names = _sees_prices(actor), _names(row.changed_by for row in rows)
    results = []
    for row in rows:
        changes = []
        for change in row.changes:
            hidden = _hidden(change.name, sees_prices)
            was, after = (None, None) if hidden else (_shown(change.before), _shown(change.after))
            changes.append({"name": change.name, "before": was, "after": after, "hidden": hidden})
        results.append(
            {
                "version": row.version,
                "changed_at": row.changed_at,
                "changed_by_name": names.get(row.changed_by),
                "changes": changes,
                "incomplete": row.incomplete,
            }
        )
    more = len(rows) == limit and rows[-1].version > 1
    return {"supported": True, "results": results, "next_before": rows[-1].version if more else None}


# --- the change -----------------------------------------------------------------------------------------------------


# Checked by the view before it reads the request: a refused caller gets 403 (audited).
@audit.refusals("aireviewer.service_settings_changed", target_type=TARGET)
def may_change(actor, *, request=None) -> None:
    _require(actor, MANAGE)


def _event(actor, request, phase: str, details: dict, *, refusal: str = "") -> None:
    details = {**details, "phase": phase}
    audit.record(
        "aireviewer.service_settings_changed",
        actor=actor,
        target_type=TARGET,
        outcome=audit.REFUSED if refusal else audit.SUCCESS,
        request=request,
        details={**details, "refusal": refusal} if refusal else details,
    )


def _require_owner_for(actor, names) -> None:
    if names and not rbac.is_owner(actor):
        raise SettingsForbidden("Only an Owner can change this.", "owner_only", names)


@audit.refusals("aireviewer.service_settings_changed", target_type=TARGET)
def _authorise(actor, *, version: int | None, changes: dict, details: dict, request=None) -> None:
    """Everything that is checked before the change is sent, and the ``started`` event."""
    _require(actor, MANAGE)
    _require_enabled()
    if version is None:
        raise VersionRequired("Name the version this change was made on.", "version_required")
    now = _now()
    if now is None:
        raise _not_supported()
    if now.version != version:
        raise StaleVersion(now.version)
    unreadable = [name for name in changes if name not in now.settings]
    if unreadable:  # nobody can say whether it is for Owners alone
        raise SettingsConflict("The AI server does not offer this setting.", "setting_not_available", unreadable)
    owner_only = [name for name in changes if now.settings[name].owner_only]
    _require_owner_for(actor, owner_only)
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        if MANAGE not in permissions:
            _require(actor, MANAGE)
        _require_owner_for(actor, owner_only)
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), TENANT_PURPOSE)
        _event(actor, request, "started", details)


def _holds(after: service.ServiceSettings, version: int, changes: dict) -> bool:
    """Whether the answer of a change shows it. A later version is someone else's newer change: nothing to compare."""
    if after.version > version + 1:
        return True
    if after.version < version:
        return False
    for name, value in changes.items():
        row = after.settings.get(name)
        if row is None or (row.source != "env" if value is None else _shown(row.value) != value):
            return False
    return True


def _refused(exc: service.ServiceError):
    """The API error of a change that was not made, or whose outcome is unknown, and its code for the log."""
    if isinstance(exc, service.SettingsRefused):
        if exc.errors:
            return ValidationError({name: [code] for name, code in exc.errors.items()}), exc.code
        # guard: not-a-secret: compares the service's fixed error code
        if exc.code == service.STALE_VERSION:
            message = "Changed by someone else meanwhile: reload, review and save again."
            return Conflict(message, service.STALE_VERSION), exc.code
        return SettingsConflict(_REFUSED[exc.code], exc.code, exc.settings), exc.code
    error = _not_supported() if _is_missing(exc) else _failed(exc, write=True)
    return error, error.code


def change(actor, *, version: int | None, changes: dict, request=None) -> dict:
    """Saves all of ``changes`` on ``version``, or none; null puts a setting back to the service's default. An answer
    that is lost, or does not show the change, is ``outcome_unknown``: read again and compare the version."""
    details = {"from_version": version, "changed": sorted(changes)}
    _authorise(actor, version=version, changes=changes, details=details, request=request)
    try:
        after = service.update_settings(version, changes, changed_by=str(actor.pk))
        if not _holds(after, version, changes):
            raise service.ServiceError(service.BAD_RESPONSE)
    except service.ServiceError as exc:
        error, code = _refused(exc)
        _event(actor, request, "failed", details, refusal=code)
        raise error from None
    _event(actor, request, "done", {**details, "settings_version": after.version})
    return _data(actor, after)
