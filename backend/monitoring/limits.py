"""Alert limits (design/observability.md §6.2, §7.3; PR O3): the effective limit of every rule for a server, changing
them with ``monitoring.limits`` inside the hard bounds, and evaluating the rules on a live report.

Changing a limit: ``monitoring.limits``, plus a server reader for a server's override; the version of the row (0 when
there is none yet); every value inside the rule's bounds (``rules.Bounds``), warning before critical; audited
``alert_rule.updated`` (rule, scope, values before and after) or ``alert_rule.cleared`` (an override removed). Fixed
rules cannot be changed (409 ``rule_fixed``).

Lock order: the actor (step 1), the ``Server`` row for an override (step 2b), then the ``AlertRule`` row (step 2e), the
session (step 3), the audit event.
"""

from __future__ import annotations

from datetime import datetime

from django.db import IntegrityError, transaction

from audit import services as audit
from fleet.models import Server
from rbac import services as rbac

from . import rules
from .exceptions import Conflict, Forbidden, Invalid
from .models import AlertRule, BackupRun, ServerHealth
from .services import _clear, _label, _open

PERMISSION = "monitoring.limits"
GIB = 2**30
DRIFT = 0.10


# --- effective limits ------------------------------------------------------------------------------------------------


def effective(server_id) -> dict[str, rules.Limit]:
    """Every rule's limit for one server: its override, else the fleet value, else the default."""
    # guard: unscoped-ok: system read of the fleet values and the server's overrides
    rows = AlertRule.objects.filter(server__isnull=True) | AlertRule.objects.filter(server_id=server_id)
    fleet = {row.rule: row for row in rows if row.server_id is None and row.active}
    own = {row.rule: row for row in rows if row.server_id is not None and row.active}
    limits = {}
    for key, rule in rules.RULES.items():
        row = own.get(key) or fleet.get(key)
        limits[key] = rules.Limit(row.warning, row.critical, row.sustained) if row else rules.default(rule)
    return limits


def describe(rows, server_id=None) -> list[dict]:
    """The rule table for the API: defaults, fleet values, the server's overrides and the bounds."""
    fleet = {row.rule: row for row in rows if row.server_id is None}
    own = {row.rule: row for row in rows if row.server_id is not None and row.server_id == server_id}
    table = []
    for key, rule in rules.RULES.items():
        base = fleet.get(key)
        kept = own.get(key)  # an override, or a removed one kept for its version
        mine = kept if kept is not None and kept.active else None
        used = mine or base
        table.append(
            {
                "key": key,
                "label": rule.label,
                "unit": rule.unit,
                "lower_is_worse": rule.low,
                "editable": rule.editable,
                "default": _values(rules.default(rule)),
                "fleet": _row(base),
                "override": _row(mine) if server_id is not None else None,
                # the version a change of this server's override names: 0 when it never had one
                "override_version": (kept.version if kept else 0) if server_id is not None else None,
                "effective": _values(rules.Limit(used.warning, used.critical, used.sustained))
                if used
                else _values(rules.default(rule)),
                "bounds": {
                    "warning": rule.bounds.warning,
                    "critical": rule.bounds.critical,
                    "sustained": rule.bounds.sustained,
                },
            }
        )
    return table


def _values(limit: rules.Limit) -> dict:
    return {"warning": limit.warning, "critical": limit.critical, "sustained": limit.sustained}


def _row(row: AlertRule | None) -> dict | None:
    if row is None:
        return None
    return {"warning": row.warning, "critical": row.critical, "sustained": row.sustained, "version": row.version}


# --- changing a limit ------------------------------------------------------------------------------------------------


def _change(before: dict | None, after: dict | None) -> dict:
    """The audit's flat view of a change: each value before and after, as text (None: no row)."""

    def text(values, name):
        value = values.get(name) if values else None
        return None if value is None else f"{value:g}"

    return {
        f"{name}_{when}": text(values, name)
        for name in ("warning", "critical", "sustained")
        for when, values in (("before", before), ("after", after))
    }


def _require(permissions: dict, key: str) -> None:
    if key not in permissions:
        raise Forbidden(f"You need the {key} permission.", "permission_denied")


def _rule(key: str) -> rules.Rule:
    rule = rules.RULES.get(key)
    if rule is None:
        raise Invalid("No such rule.", "unknown_rule")
    if not rule.editable:
        raise Conflict("This rule cannot be changed (design/observability.md §6.2).", "rule_fixed")
    return rule


def _inside(name: str, value, bounds: tuple | None, current) -> None:
    if bounds is None:
        if value != current:
            raise Invalid(f"The {name} of this rule cannot be changed.", "out_of_bounds")
        return
    if value is None or not bounds[0] <= value <= bounds[1]:
        raise Invalid(f"The {name} must be between {bounds[0]:g} and {bounds[1]:g}.", "out_of_bounds")


def check(rule: rules.Rule, warning, critical, sustained) -> None:
    default = rules.default(rule)
    _inside("warning", warning, rule.bounds.warning, default.warning)
    _inside("critical", critical, rule.bounds.critical, default.critical)
    _inside("sustained time", sustained, rule.bounds.sustained, default.sustained)
    if warning is not None and critical is not None:
        wrong = warning <= critical if rule.low else warning >= critical  # strictly ordered: equal levels are refused
        if wrong:
            raise Invalid("The warning level must come before the critical level.", "warning_after_critical")


def _lock_server(server_id) -> Server:
    # guard: unscoped-ok: the server the caller found through for_user, locked (step 2b)
    server = Server.objects.select_for_update(no_key=True).filter(pk=server_id).first()
    if server is None:
        raise Conflict("The server no longer exists.", "not_found")
    return server


def _lock_row(key: str, server_id) -> AlertRule | None:
    # guard: unscoped-ok: the one row of this rule and scope, locked (step 2e)
    rows = AlertRule.objects.select_for_update().filter(rule=key)
    rows = rows.filter(server_id=server_id) if server_id else rows.filter(server__isnull=True)
    return rows.first()


def _check_version(seen, row: AlertRule | None) -> None:
    current = row.version if row else 0
    if seen is None:
        raise Conflict("Name the version this change was made on.", "version_required")
    if seen != current:
        raise Conflict("Someone changed this limit meanwhile. Reload and try again.", "stale_version")


@audit.refusals("alert_rule.updated", target_type="alert_rule", target_arg="key")
def set_limit(
    actor, key: str, *, server: Server | None, warning, critical, sustained, version, request=None
) -> AlertRule:
    """Sets the fleet value of a rule (``server`` None) or a server's override."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, PERMISSION)
        rule = _rule(key)
        server_id = _lock_server(server.pk).pk if server is not None else None
        row = _lock_row(key, server_id)
        _check_version(version, row)
        check(rule, warning, critical, sustained)
        rbac.require_session(actor, request)
        before = _row(row)
        try:
            with transaction.atomic():
                if row is not None and not row.active:  # a removed override set again: the version goes on
                    row.warning, row.critical, row.sustained, row.active = warning, critical, sustained, True
                    row.version += 1
                    row.updated_by = actor
                    row.save(
                        update_fields=[
                            "warning",
                            "critical",
                            "sustained",
                            "active",
                            "version",
                            "updated_by",
                            "updated_at",
                        ]
                    )
                elif row is None:
                    row = AlertRule.objects.create(  # guard: unscoped-ok: system write under the locks above
                        rule=key,
                        server_id=server_id,
                        warning=warning,
                        critical=critical,
                        sustained=sustained,
                        updated_by=actor,
                    )
                else:
                    row.warning, row.critical, row.sustained = warning, critical, sustained
                    row.version += 1
                    row.updated_by = actor
                    row.save(update_fields=["warning", "critical", "sustained", "version", "updated_by", "updated_at"])
        except IntegrityError:  # created by someone else since the read: their version is newer
            raise Conflict("Someone changed this limit meanwhile. Reload and try again.", "stale_version") from None
        audit.record(
            "alert_rule.updated",
            actor=actor,
            target_type="alert_rule",
            target_id=key,
            request=request,
            details={
                "rule": key,
                "server_id": str(server_id) if server_id else None,
                **_change(before, _row(row)),
            },
        )
    return row


@audit.refusals("alert_rule.cleared", target_type="alert_rule", target_arg="key")
def clear_override(actor, key: str, *, server: Server, version, request=None) -> None:
    """Removes a server's override: the fleet value applies again."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, PERMISSION)
        _rule(key)
        server = _lock_server(server.pk)
        row = _lock_row(key, server.pk)
        if row is None or not row.active:
            raise Conflict("This server has no override of that rule.", "no_override")
        _check_version(version, row)
        rbac.require_session(actor, request)
        before = _row(row)
        row.active = False  # kept, not deleted: the version never repeats (stale writes stay refused)
        row.version += 1
        row.updated_by = actor
        row.save(update_fields=["active", "version", "updated_by", "updated_at"])
        audit.record(
            "alert_rule.cleared",
            actor=actor,
            target_type="alert_rule",
            target_id=key,
            request=request,
            details={"rule": key, "server_id": str(server.pk), **_change(before, None)},
        )


# --- evaluating a live report ----------------------------------------------------------------------------------------


def evaluate(
    health: ServerHealth, server: Server, report: dict, values: dict, detail: dict, now: datetime, muted: bool
):
    """Every rule on one live report, under the caller's ``ServerHealth`` lock. Updates ``health.rules`` and
    ``health.drift`` (the caller saves), and opens or clears the alerts."""
    limits = effective(server.pk)
    label = _label(server)
    states = dict(health.rules or {})
    for key, rule in rules.RULES.items():
        state, severity, clear = rules.step(rule, limits[key], states.get(key, {}), rule.value(values, detail), now)
        state["muted"] = bool(muted and rule.muted_in_maintenance and state.get("level") not in (None, rules.OK))
        states[key] = state
        if severity is not None:
            text = rules.text(rule, limits[key], state["value"], severity, label)
            _open(rule.kind, severity, server, text, muted and rule.muted_in_maintenance)
        elif clear:
            _clear(rule.kind, server.pk)
    health.rules = states
    _backups(health, server, report, now, muted, label)
    health.drift = drift(server, values, detail)


def _backups(health: ServerHealth, server: Server, report: dict, now: datetime, muted: bool, label: str) -> None:
    # The newest stored run of each kind (this report's runs are stored before): a report that leaves a failed kind
    # out does not clear it; only a newer ok run of that kind does.
    # guard: unscoped-ok: system read of the server's backup runs, newest first per kind
    runs = BackupRun.objects.filter(server=server).order_by("kind", "-stamp").distinct("kind")
    failed = sorted(run.kind for run in runs if not run.ok)
    if failed:
        text = f"The {', '.join(failed)} backup of server {label} failed."
        _open(rules.BACKUP_FAILED, rules.CRITICAL, server, text, muted=False)  # never muted (§6.2)
    else:
        _clear(rules.BACKUP_FAILED, server.pk)
    started = health.first_report_at or now
    for kind, alert, limit in (
        ("nightly", rules.BACKUP_STALE, rules.NIGHTLY_LIMIT),
        ("offsite", rules.BACKUP_OFFSITE, rules.OFFSITE_LIMIT),
    ):
        # guard: unscoped-ok: system read of the server's newest successful run of this kind
        newest = BackupRun.objects.filter(server=server, kind=kind, ok=True).order_by("-stamp").first()
        last = newest.stamp if newest else None
        if now - started < limit or (last is not None and now - last < limit):
            _clear(alert, server.pk)
            continue
        hours = int(limit.total_seconds() // 3600)
        text = f"Server {label} has no successful {kind} backup in the last {hours} hours."
        _open(alert, rules.CRITICAL, server, text, muted)


def drift(server: Server, values: dict, detail: dict) -> dict:
    """Entered inventory against the reported one (§1): differences above 10 %."""
    root = next((mount for mount in detail.get("mounts") or [] if mount.get("path") == "/"), None)
    pairs = {
        "vcpu": (server.vcpu, values.get("cores")),
        "ram_mb": (server.ram_mb, values["mem_total"] / 2**20 if values.get("mem_total") else None),
        "disk_gb": (server.disk_gb, root["total"] / GIB if root and root.get("total") else None),
    }
    marks = {}
    for name, (entered, reported) in pairs.items():
        if entered and reported is not None and abs(reported - entered) / entered > DRIFT:
            marks[name] = {"entered": entered, "reported": round(reported, 1)}
    return marks


def clear_all(server_id) -> None:
    """Every rule alert of a server that left service (the cycle's sweep)."""
    for kind in rules.KINDS:
        _clear(kind, server_id)
