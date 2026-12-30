"""fleet migration 0016: the archive day of clients archived before the column."""

from __future__ import annotations

from datetime import timedelta
from importlib import import_module

import pytest
from django.apps import apps
from django.db import connection

from audit import services as audit
from audit.models import AuditEvent
from fleet.models import Client

from .conftest import make_client

pytestmark = pytest.mark.django_db
backfill = import_module("fleet.migrations.0016_backfill_archived_at").backfill


def event(client, action: str):
    audit.record(action, actor=audit.SYSTEM, target_type="client", target_id=client.pk)
    # guard: unscoped-ok: test
    return AuditEvent.objects.filter(action=action, target_id=str(client.pk)).latest("seq").created_at


def day(client):
    return Client.objects.values_list("archived_at", flat=True).get(pk=client.pk)


def test_the_day_comes_from_the_audit_log():
    told, silent, back, live, known = (make_client() for _ in range(5))
    event(told, "clients.archived")
    event(told, "clients.restored")
    archived = event(told, "clients.archived")
    event(back, "clients.archived")
    event(back, "clients.restored")  # archived since then in a way the log does not tell
    kept = archived - timedelta(days=9)
    pks = [row.pk for row in (told, silent, back)]
    Client.objects.filter(pk__in=pks).update(status="archived", archived_at=None)
    Client.objects.filter(pk=known.pk).update(status="archived", archived_at=kept)
    changed = dict(Client.objects.values_list("pk", "updated_at"))
    backfill(apps, connection.schema_editor())
    assert day(told) == archived
    assert (day(silent), day(back)) == (changed[silent.pk], changed[back.pk])
    assert (day(live), day(known)) == (None, kept)
