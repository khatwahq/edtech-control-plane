"""Explicit serializers for the releases API. Nothing from GitHub but the fields below is stored or shown; there are
no release notes. Inputs are closed (an unknown field answers 400)."""

from __future__ import annotations

from rest_framework import serializers

from core.serializers import StrictModelSerializer

from .models import Release, ReleasePollState


class ClosedSerializer(serializers.Serializer):
    def validate(self, attrs):
        unknown = sorted(set(getattr(self, "initial_data", {}) or {}) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({key: ["Unknown field."] for key in unknown})
        return attrs


class ReleaseSerializer(StrictModelSerializer):
    class Meta:
        model = Release
        fields = (
            "id",
            "tag",
            "commit_sha",
            "published_at",
            "prerelease",
            "html_url",
            "withdrawn",
            "integrity_alert",
            "first_seen_at",
            "version",
            "mirror_state",
            "mirrored_at",
        )
        read_only_fields = fields


class PollStateSerializer(StrictModelSerializer):
    class Meta:
        model = ReleasePollState
        fields = ("last_attempt_at", "last_success_at", "last_error_code", "consecutive_failures", "releases_seen")
        read_only_fields = fields


class VersionSerializer(ClosedSerializer):
    version = serializers.IntegerField(min_value=1, required=False)  # missing: 428 version_required (the service)


class EmptySerializer(ClosedSerializer):
    pass
