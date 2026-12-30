"""The audit API's output: explicit, read-only fields (SECURITY_AND_PERMISSIONS.md §2). There is no input serializer:
the API has no write."""

from __future__ import annotations

from rest_framework import serializers

from core.serializers import StrictModelSerializer

from . import catalog
from .models import AuditEvent


class AuditEventSerializer(StrictModelSerializer):
    actor_id = serializers.UUIDField(read_only=True, allow_null=True)
    # The catalog's own words for the action (English; the panel translates by key): what a feed line says.
    action_label = serializers.SerializerMethodField()

    # Looked up now, not stored: the person's name today (null for the host, the system or nobody signed in), and the
    # target's, only when the view found that the reader may see it (audit.targets), else null.
    actor_name = serializers.CharField(read_only=True, allow_null=True)  # the view's annotation
    target_name = serializers.SerializerMethodField()

    def get_target_name(self, event: AuditEvent) -> str | None:
        return self.context.get("target_names", {}).get((event.target_type, event.target_id))

    def get_action_label(self, event: AuditEvent) -> str:
        try:
            return catalog.get(event.action).label
        except KeyError:  # an event of a name no longer in the catalog: the key itself
            return event.action

    class Meta:
        model = AuditEvent
        fields = [
            "seq",
            "created_at",
            "actor_id",
            "actor_label",
            "actor_name",
            "action",
            "action_label",
            "target_type",
            "target_id",
            "target_name",
            "outcome",
            "request_id",
            "ip",
            "details",
            "hash",
        ]
        read_only_fields = fields
