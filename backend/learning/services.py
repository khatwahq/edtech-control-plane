"""Turning a client's collection on or off, and what has arrived."""

from __future__ import annotations

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Max

from audit import services as audit
from fleet.models import Client
from rbac import services as rbac

from .exceptions import Conflict, Forbidden, StaleVersion
from .models import VIEW, LearningCollection, LearningDocument

MANAGE = "clients.manage"
DAYS_SHOWN = 31


def status(user, client: Client) -> dict:
    """The two switches, and the last days that arrived with the revisions of each (§13.7). No figure of a document."""
    row = LearningCollection.objects.for_user(user, VIEW).filter(client=client).first()
    days = (
        LearningDocument.objects.for_user(user, VIEW)
        .filter(client=client)
        .order_by()
        .values("day")
        .annotate(revision=Max("revision"), documents=Count("id"), received_at=Max("received_at"))
        .order_by("-day")[:DAYS_SHOWN]
    )
    return {
        "panel_enabled": settings.LEARNING_RECEIVER_ENABLED,
        "enabled": row is not None and row.enabled,
        "version": row.version if row is not None else 0,  # 0: never switched
        "days": list(days),
    }


@audit.refusals("learning.collection_changed", target_type="client", target_arg="client")
def set_enabled(actor, client: Client, *, enabled: bool, version: int, request=None) -> None:
    """Needs both permissions: it changes the client, and it decides which of its business numbers are kept."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        if not {MANAGE, VIEW} <= set(permissions):
            raise Forbidden(f"You need the {MANAGE} and {VIEW} permissions.", "permission_denied")
        # guard: unscoped-ok: the client the view found through for_user, locked as the receiver locks it
        client = Client.objects.select_for_update(no_key=True).get(pk=client.pk)
        # guard: unscoped-ok: the locked client's own row
        row = LearningCollection.objects.filter(client=client).first()
        if version != (row.version if row is not None else 0):
            raise StaleVersion
        if enabled and client.status == Client.Status.ARCHIVED:
            raise Conflict("Restore the client before changing it.", "archived")
        rbac.require_session(actor, request)
        if enabled is (row is not None and row.enabled):
            return
        if row is None:
            # guard: unscoped-ok: the locked client's own row
            LearningCollection.objects.create(client=client, enabled=enabled)
        else:
            row.enabled, row.version = enabled, row.version + 1
            row.save(update_fields=["enabled", "version", "updated_at"])
        audit.record(
            "learning.collection_changed",
            actor=actor,
            target_type="client",
            target_id=client.pk,
            request=request,
            details={"enabled": enabled},
        )
