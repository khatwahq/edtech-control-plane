"""Explicit serializers of the deploy API. Inputs are closed (an unknown field answers 400). No answer carries
deploy.sh's output, a raw line, stdin or a password: only the parsed step status (``DeploymentStep``)."""

from __future__ import annotations

from rest_framework import serializers

from core.serializers import StrictModelSerializer

from .models import DeployJob, Deployment, DeploymentStep
from .services import CONFIRM_WINDOW


class ClosedSerializer(serializers.Serializer):
    def validate(self, attrs):
        unknown = sorted(set(getattr(self, "initial_data", {}) or {}) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({key: ["Unknown field."] for key in unknown})
        return attrs


class RequestSerializer(ClosedSerializer):
    release = serializers.UUIDField()
    servers = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=10)
    reason = serializers.CharField(max_length=500)


class ConfirmSerializer(ClosedSerializer):
    confirm = serializers.CharField(max_length=63)  # the client's slug, typed


class EmptySerializer(ClosedSerializer):
    pass


class StepSerializer(StrictModelSerializer):
    class Meta:
        model = DeploymentStep
        fields = ["phase", "seq", "step", "status", "exit_status", "duration_ms"]
        read_only_fields = fields


class DeploymentSerializer(StrictModelSerializer):
    server_label = serializers.CharField(source="server.label", read_only=True)
    tag = serializers.CharField(source="release.tag", read_only=True)
    confirm_until = serializers.SerializerMethodField()

    class Meta:
        model = Deployment
        fields = [
            "id", "job", "client", "server", "server_label", "release", "tag", "kind", "reconciles", "stage", "state",
            "approval_rule", "from_version", "expected_version", "dry_run_at", "dry_run_result", "confirm_until",
            "confirmed_at", "exit_status", "lost", "result", "running_version", "refusal", "started_at",
            "finished_at", "verify_until", "settled_at", "pull_access_revoked", "created_at",
        ]  # fmt: skip
        read_only_fields = fields

    def get_confirm_until(self, row):
        waiting = row.state in (Deployment.State.AWAITING_CONFIRMATION, Deployment.State.APPROVED)
        return row.dry_run_at + CONFIRM_WINDOW if waiting and row.dry_run_at else None


class JobSerializer(StrictModelSerializer):
    tag = serializers.CharField(source="release.tag", read_only=True)
    requested_by = serializers.SerializerMethodField()

    class Meta:
        model = DeployJob
        fields = ["id", "client", "release", "tag", "requested_by", "reason", "state", "created_at"]
        read_only_fields = fields

    def get_requested_by(self, row) -> str:
        return row.requested_by.email
