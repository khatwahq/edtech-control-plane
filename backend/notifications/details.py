"""Typed fields of an alert, so no screen has to read them out of its English text: the client, the server, the
invoice, the vendor, the month.

``notifications`` sits below the apps that own those objects and imports none of them. An app that has something to say
about alerts puts a ``RESOLVERS`` list in its ``alert_details`` module, discovered at startup like its
``permission_catalog``: each entry names the ``kinds`` it knows (None: any) and a function

    ``resolve(user, held, alerts) -> {alert id: {field: value}}``

called once with all the alerts of a page, so the number of queries never depends on the number of alerts. It reads the
objects now, through ``for_user`` with a permission ``user`` holds (``held``: their effective permissions): what the
reader may not read is left out and shows as null, whatever the alert's text says. Nothing here is stored.

The fields (all null when unknown, not relevant, or not allowed):

- ``client``: ``{id, name}``; ``server``: ``{id, name}``
- ``invoice``: see ``finance.alert_details``; ``vendor``: see ``expenses.alert_details``
- ``period``: the month (``YYYY-MM``) a report or an invoice is about

The first resolver that knows a field wins; resolvers run in the order of ``INSTALLED_APPS``.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from django.core.exceptions import ImproperlyConfigured

from .models import Alert, Subject

DISCOVERY_MODULE = "alert_details"
FIELDS = ("client", "server", "invoice", "vendor", "period")


@dataclass(frozen=True)
class Resolver:
    app: str
    resolve: Callable
    kinds: frozenset[str] | None


_resolvers: list[Resolver] = []


def discover(app_configs) -> None:
    """Imports ``<app>.alert_details`` of every installed app that has one."""
    found = []
    for config in app_configs:
        name = f"{config.name}.{DISCOVERY_MODULE}"
        try:
            module = importlib.import_module(name)
        except ModuleNotFoundError as exc:
            if exc.name == name:
                continue
            raise
        for entry in module.RESOLVERS:
            kinds = entry["kinds"]
            found.append(Resolver(config.label, entry["resolve"], None if kinds is None else frozenset(kinds)))
    _resolvers[:] = found


def of(user, held, alerts: Iterable[Alert]) -> dict:
    """``{alert id: {every field of FIELDS}}`` for a page of alerts ``user`` may see."""
    alerts = list(alerts)
    details = {alert.pk: dict.fromkeys(FIELDS) for alert in alerts}
    for resolver in _resolvers:
        mine = [alert for alert in alerts if resolver.kinds is None or alert.kind in resolver.kinds]
        if not mine:
            continue
        for pk, values in resolver.resolve(user, held, mine).items():
            if unknown := set(values) - set(FIELDS):
                raise ImproperlyConfigured(f"{resolver.app}.{DISCOVERY_MODULE} gives unknown fields {sorted(unknown)}")
            row = details[pk]
            row.update({name: value for name, value in values.items() if row[name] is None})
    return details


def subject_name(alert: Alert, details: dict) -> str | None:
    """The name of the alert's own server or client, or None (the panel, or not the reader's to see)."""
    named = {Subject.SERVER: details["server"], Subject.CLIENT: details["client"]}.get(alert.subject_type)
    return named["name"] if named else None
