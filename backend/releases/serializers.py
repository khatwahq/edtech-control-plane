"""Explicit serializers for the releases API. Nothing from GitHub but the fields below is stored or shown; there are
no release notes. Inputs are closed (an unknown field answers 400)."""

from __future__ import annotations

from rest_framework import serializers

from core.serializers import StrictModelSerializer

from . import readiness
from .models import Release, ReleasePollState, ReleaseRebuild


class ClosedSerializer(serializers.Serializer):
    def validate(self, attrs):
        unknown = sorted(set(getattr(self, "initial_data", {}) or {}) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({key: ["Unknown field."] for key in unknown})
        return attrs


class ReleaseSerializer(StrictModelSerializer):
    """``ready`` and ``not_ready_reason`` (a fixed code of ``releases.readiness``, null when ready) come from the rule
    the deploy pre-checks enforce. ``clients_count``: the clients with a server in service that runs the release; only
    where the view counted them (the list and one release, for a reader who also reads servers), else left out."""

    ready = serializers.SerializerMethodField()
    not_ready_reason = serializers.SerializerMethodField()
    clients_count = serializers.SerializerMethodField()

    class Meta:
        model = Release
        fields = (
            "id",
            "tag",
            "commit_sha",
            "published_at",
            "prerelease",
            "html_url",
            "ready",
            "not_ready_reason",
            "clients_count",
            "withdrawn",
            "integrity_alert",
            "first_seen_at",
            "version",
            "mirror_state",
            "mirrored_at",
            # R2: what the Releases page shows of a run while it is queued or under way, and how it ended (fixed codes)
            "release_signature",
            "mirror_queued_at",
            "mirror_started_at",
            "mirror_images_done",
            "mirror_images_total",
            "mirror_error",
        )
        read_only_fields = fields

    def get_fields(self):
        fields = super().get_fields()
        if "clients" not in self.context:
            del fields["clients_count"]
        return fields

    def _reason(self, row) -> str:
        reasons = self.context.get("not_ready")  # the list reads every row's at once
        return (readiness.not_ready_reasons([row]) if reasons is None else reasons)[row.pk]

    def get_ready(self, row) -> bool:
        return not self._reason(row)

    def get_not_ready_reason(self, row) -> str | None:
        return self._reason(row) or None

    def get_clients_count(self, row) -> int:
        return self.context["clients"].get(row.pk, 0)


class ReleaseRebuildSerializer(StrictModelSerializer):
    """A client's rebuild under the release's version (GAP 8b): the client's slug, the derived tag, the old and new
    digests and the state. Never the pair itself."""

    accepted_by = serializers.SerializerMethodField()

    class Meta:
        model = ReleaseRebuild
        fields = (
            "id",
            "slug",
            "number",
            "tag",
            "state",
            "old_frontend_digest",
            "old_dashboard_digest",
            "new_frontend_digest",
            "new_dashboard_digest",
            "created_at",
            "accepted_by",
            "accepted_at",
            "superseded_at",
            "version",
        )
        read_only_fields = fields

    def get_accepted_by(self, row) -> str | None:
        return row.accepted_by.email if row.accepted_by_id else None


class PollStateSerializer(StrictModelSerializer):
    class Meta:
        model = ReleasePollState
        fields = ("last_attempt_at", "last_success_at", "last_error_code", "consecutive_failures", "releases_seen")
        read_only_fields = fields


class VersionSerializer(ClosedSerializer):
    version = serializers.IntegerField(min_value=1, required=False)  # missing: 428 version_required (the service)


class EmptySerializer(ClosedSerializer):
    pass
