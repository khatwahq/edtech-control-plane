"""Explicit serializers for the alerts API. Read-only, except the closed input of an acknowledgement."""

from __future__ import annotations

from rest_framework import serializers

from core.serializers import StrictModelSerializer

from .models import Alert


class ClosedSerializer(serializers.Serializer):
    def validate(self, attrs):
        unknown = sorted(set(getattr(self, "initial_data", {}) or {}) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({key: ["Unknown field."] for key in unknown})
        return attrs


class AlertSerializer(StrictModelSerializer):
    acknowledged_by_name = serializers.CharField(source="acknowledged_by.name", read_only=True, default=None)
    state = serializers.SerializerMethodField()

    class Meta:
        model = Alert
        fields = (
            "id",
            "kind",
            "severity",
            "subject_type",
            "subject_id",
            "text",
            "link",
            "state",
            "opened_at",
            "last_seen_at",
            "times_seen",
            "resolved_at",
            "acknowledged_by",
            "acknowledged_by_name",
            "acknowledged_at",
            "version",
        )
        read_only_fields = fields

    def get_state(self, alert: Alert) -> str:
        if alert.resolved_at is not None:
            return "resolved"
        return "acknowledged" if alert.acknowledged_at is not None else "open"


class VersionSerializer(ClosedSerializer):
    version = serializers.IntegerField(min_value=1, required=False)  # missing: 428 version_required (the service)
