"""Explicit serializers of the deploy API. Inputs are closed (an unknown field answers 400). No answer carries
deploy.sh's output, a raw line, stdin or a password: only the parsed step status (``DeploymentStep``)."""

from __future__ import annotations

from rest_framework import serializers

from core.serializers import StrictModelSerializer
from releases.models import Release

from .models import DeployJob, Deployment, DeploymentStep, FeatureDelivery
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
    # GAP 11b: an Owner's first deploy of a fresh server with the client's features file, the client's slug typed
    first_gated_file = serializers.UUIDField(required=False)
    # an Owner's first deploy of an adopted server: its Mac-signed features file is installed; the slug typed too
    mac_features_file = serializers.BooleanField(required=False)
    confirm = serializers.CharField(max_length=63, required=False, allow_blank=True)


class ConfirmSerializer(ClosedSerializer):
    confirm = serializers.CharField(max_length=63)  # the client's slug, typed
    # a live client only: an Owner's reason to deploy without a second person (rule 11)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)


class ApproveSerializer(ClosedSerializer):
    confirm = serializers.CharField(max_length=63)  # the client's slug, typed
    dry_run_digest = serializers.CharField(max_length=64)  # the dry-run the approver saw


class EmptySerializer(ClosedSerializer):
    pass


class StepSerializer(StrictModelSerializer):
    class Meta:
        model = DeploymentStep
        fields = ["phase", "seq", "step", "status", "exit_status", "duration_ms"]
        read_only_fields = fields


class DeploymentSerializer(StrictModelSerializer):
    """One deployment. ``client_name``, ``client_slug``, ``requested_by`` and ``reason`` (PR 3g) let the deploy screen
    name the client and its job without a client read per row: the slug is what the requester types to confirm."""

    server_label = serializers.CharField(source="server.label", read_only=True)
    tag = serializers.CharField(source="release.tag", read_only=True)
    client_name = serializers.CharField(source="client.name", read_only=True)
    client_slug = serializers.CharField(source="client.slug", read_only=True)
    requested_by = serializers.CharField(source="job.requested_by.email", read_only=True)
    requested_by_name = serializers.CharField(source="job.requested_by.name", read_only=True)
    reason = serializers.CharField(source="job.reason", read_only=True)
    confirm_until = serializers.SerializerMethodField()
    approved_by = serializers.SerializerMethodField()

    class Meta:
        model = Deployment
        fields = [
            "id", "job", "client", "client_name", "client_slug", "server", "server_label", "release", "tag", "kind",
            "reconciles", "stage", "state", "requested_by", "requested_by_name", "reason",
            "approval_rule", "from_version", "expected_version", "dry_run_at", "dry_run_result", "confirm_until",
            "confirmed_at", "exit_status", "lost", "result", "running_version", "refusal", "started_at",
            "finished_at", "verify_until", "settled_at", "pull_access_revoked", "backup_unverified_no_agent",
            "first_gated_file", "mac_features_file",
            "created_at", "approved_by", "approved_at", "dry_run_digest", "server_verified",
        ]  # fmt: skip
        read_only_fields = fields

    def get_approved_by(self, row) -> str | None:
        return None if row.approved_by_id is None else row.approved_by.email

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


class DeliverySerializer(StrictModelSerializer):
    """A features delivery (PR 3h): its state and the installer's parsed result. Never the file, stdin or output."""

    server_label = serializers.SerializerMethodField()
    requested_by = serializers.SerializerMethodField()

    class Meta:
        model = FeatureDelivery
        fields = [
            "id",
            "file",
            "server",
            "server_label",
            "trigger",
            "requested_by",
            "state",
            "result",
            "installer_reason",
            "reported_status",
            "reported_version",
            "confirmed_via",
            "exit_status",
            "lost",
            "created_at",
            "started_at",
            "finished_at",
        ]
        read_only_fields = fields

    def get_server_label(self, row) -> str:
        return row.server.label

    def get_requested_by(self, row) -> str | None:
        return row.requested_by.email if row.requested_by_id else None


class EligibleReleaseSerializer(StrictModelSerializer):
    """A release the client may receive (``prechecks.eligible_releases``), for the deploy screen's picker (PR 3g)."""

    class Meta:
        model = Release
        fields = ["id", "tag", "published_at"]
        read_only_fields = fields
