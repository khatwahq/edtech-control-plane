"""Explicit serializers for the features API. Inputs are closed (an unknown field answers 400); ``version`` bumps,
``archived_at`` and who made a change are never written through them."""

from __future__ import annotations

from rest_framework import serializers

from core.serializers import StrictModelSerializer

from .models import FeatureFile, Package, SigningRequest


class ClosedSerializer(serializers.Serializer):
    def validate(self, attrs):
        unknown = sorted(set(getattr(self, "initial_data", {}) or {}) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({key: ["Unknown field."] for key in unknown})
        return attrs


def _features(**kwargs):
    return serializers.ListField(child=serializers.CharField(max_length=63), max_length=64, **kwargs)


def _version(minimum: int = 1):
    return serializers.IntegerField(min_value=minimum, required=False)  # missing: 428 version_required (the service)


class PackageCreateSerializer(ClosedSerializer):
    name = serializers.CharField(max_length=100)
    description = serializers.CharField(max_length=500, required=False, allow_blank=True)
    features = _features()


class PackageEditSerializer(ClosedSerializer):
    name = serializers.CharField(max_length=100, required=False)
    description = serializers.CharField(max_length=500, required=False, allow_blank=True)
    features = _features(required=False)
    version = _version()


class VersionSerializer(ClosedSerializer):
    version = _version()


class ChooseSerializer(ClosedSerializer):
    """A package (its current version) or a custom set, with a written reason, on the choice's version (0: none yet)."""

    package = serializers.UUIDField(required=False)
    features = _features(required=False)
    reason = serializers.CharField(max_length=500)
    version = _version(minimum=0)


class ReapplySerializer(ClosedSerializer):
    reason = serializers.CharField(max_length=500)
    version = _version()


class PackageSerializer(StrictModelSerializer):
    archived = serializers.SerializerMethodField()

    class Meta:
        model = Package
        fields = ["id", "name", "description", "features", "archived", "archived_at", "version", "updated_at"]
        read_only_fields = fields

    def get_archived(self, package) -> bool:
        return package.archived_at is not None


# --- the signer (decision 36): requests and files, read only; never a file's bytes (decision 22: no download) ---------


class SignSerializer(ClosedSerializer):
    """Sign the client's chosen set: a written reason, on the chosen package's version."""

    reason = serializers.CharField(max_length=500)
    version = _version()


class CancelSerializer(ClosedSerializer):
    pass


class SigningRequestSerializer(StrictModelSerializer):
    requested_by = serializers.SerializerMethodField()

    class Meta:
        model = SigningRequest
        fields = [
            "id",
            "client",
            "kind",
            "features",
            "package",
            "package_version",
            "reason",
            "requested_by",
            "state",
            "risky",
            "hold_started_at",
            "refusal",
            "decided_at",
            "created_at",
        ]
        read_only_fields = fields

    def get_requested_by(self, row) -> str | None:
        return row.requested_by.email if row.requested_by_id else None


class FeatureFileSerializer(StrictModelSerializer):
    class Meta:
        model = FeatureFile
        fields = [
            "id",
            "client",
            "version",
            "issued_at",
            "expires_at",
            "enabled",
            "package",
            "package_version",
            "request",
            "sha256",
            "state",
            "signer_fingerprint",
            "created_at",
        ]
        read_only_fields = fields
