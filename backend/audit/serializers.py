"""The audit API's output: explicit, read-only fields (SECURITY_AND_PERMISSIONS.md §2). There is no input serializer:
the API has no write."""

from __future__ import annotations

from rest_framework import serializers

from core.serializers import StrictModelSerializer

from .models import AuditEvent


class AuditEventSerializer(StrictModelSerializer):
    actor_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = AuditEvent
        fields = [
            "seq",
            "created_at",
            "actor_id",
            "actor_label",
            "action",
            "target_type",
            "target_id",
            "outcome",
            "request_id",
            "ip",
            "details",
            "hash",
        ]
        read_only_fields = fields
