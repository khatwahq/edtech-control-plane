"""Explicit serializers for the features API. Inputs are closed (an unknown field answers 400); ``version`` bumps,
``archived_at`` and who made a change are never written through them."""

from __future__ import annotations

from datetime import timedelta

from rest_framework import serializers

from core.serializers import StrictModelSerializer

from .models import FeatureFile, MacRotation, Package, SigningRequest, hold_minutes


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


class PoweredBySerializer(ClosedSerializer):
    """The client's "Powered by Khatwa" switch: a written reason, on the client's version."""

    powered_by_khatwa = serializers.BooleanField()
    reason = serializers.CharField(max_length=500)
    version = _version()


class SuspendSerializer(ClosedSerializer):
    """Suspend or un-suspend a client (PR 3i): a written reason, on the client's version."""

    reason = serializers.CharField(max_length=500)
    version = _version()


class CancelSerializer(ClosedSerializer):
    pass


class ApproveSerializer(ClosedSerializer):
    """A second Owner approves a held suspend now (owner, 17 Dec): the request they saw, and an optional note."""

    request = serializers.UUIDField()
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)


class SigningRequestSerializer(StrictModelSerializer):
    """``removed`` (what a held request removes, from the signer's hold event; the view passes it in the context) and
    ``hold_ends_at`` (the hold's start plus its kind's length, ``models.hold_minutes``: 15 minutes for a suspend, else
    ``FEATURES_HOLD_MINUTES``; the signer signs at its next sweep after it) are for the held banner, with
    ``approved_by`` and ``approved_at`` (a suspend's early approval by a second Owner, while it stands). Never the
    hold's seal or the step-up session."""

    requested_by = serializers.SerializerMethodField()
    hold_ends_at = serializers.SerializerMethodField()
    removed = serializers.SerializerMethodField()
    approved_by = serializers.SerializerMethodField()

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
            "hold_ends_at",
            "removed",
            "approved_by",
            "approved_at",
            "refusal",
            "decided_at",
            "created_at",
        ]
        read_only_fields = fields

    def get_requested_by(self, row) -> str | None:
        return row.requested_by.email if row.requested_by_id else None

    def get_approved_by(self, row) -> str | None:
        return row.approved_by.email if row.approved_by_id else None

    def get_hold_ends_at(self, row):
        if row.state != SigningRequest.State.HELD or row.hold_started_at is None:
            return None
        ends = row.hold_started_at + timedelta(minutes=hold_minutes(row.kind))
        return serializers.DateTimeField().to_representation(ends)

    def get_removed(self, row) -> list[str] | None:
        return self.context.get("removed", {}).get(str(row.pk))


class FeatureFileSerializer(StrictModelSerializer):
    package_name = serializers.SerializerMethodField()  # the files list shows the package by name
    rotation = serializers.SerializerMethodField()  # a rotation's paired file: never delivered by the Deliver button
    mac_rotation = serializers.SerializerMethodField()  # GAP 7: the Mac rotation it goes with (Deliver sends both)
    # whether the signed payload carries the client's support WhatsApp link: yes or no, never the link
    support_link_included = serializers.BooleanField(read_only=True)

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
            "package_name",
            "package_version",
            "request",
            "sha256",
            "state",
            "signer_fingerprint",
            "rotation",
            "mac_rotation",
            "support_link_included",
            "created_at",
        ]
        read_only_fields = fields

    def get_package_name(self, row) -> str | None:
        return row.package.name if row.package_id else None

    def get_rotation(self, row) -> bool:
        return row.request.kind in (SigningRequest.Kind.ROTATION,)

    def get_mac_rotation(self, row) -> str | None:
        if row.request.kind not in (SigningRequest.Kind.MAC_ROTATION,):
            return None
        # guard: unscoped-ok: the rotation of a file the reader may already see (its id only)
        found = MacRotation.objects.filter(request_id=row.request_id).values_list("pk", flat=True).first()
        return str(found) if found else None


# --- GAP 7: a rotation the owner signed on his Mac (design/signer.md §6.6) -------------------------------------------

# The upload is the file's text, sent unchanged: never trimmed (its bytes are what the servers verify and hash).
_ROTATION_TEXT = {"trim_whitespace": False, "max_length": 262_144}  # the service refuses more than 65 536 bytes


class MacRotationCheckSerializer(ClosedSerializer):
    rotation = serializers.CharField(**_ROTATION_TEXT)


class MacRotationRequestSerializer(ClosedSerializer):
    rotation = serializers.CharField(**_ROTATION_TEXT)
    reason = serializers.CharField(max_length=500)


class MacRotationSerializer(StrictModelSerializer):
    """An uploaded Mac rotation: what it says, its state and its paired file. Never its bytes (decision 22)."""

    uploaded_by = serializers.SerializerMethodField()
    file = serializers.SerializerMethodField()

    class Meta:
        model = MacRotation
        fields = [
            "id",
            "client",
            "request",
            "file",
            "uploaded_by",
            "old_fingerprint",
            "new_fingerprint",
            "issued_at",
            "expires_at",
            "sha256",
            "state",
            "confirmed_at",
            "created_at",
        ]
        read_only_fields = fields

    def get_uploaded_by(self, row) -> str:
        return row.uploaded_by.email

    def get_file(self, row) -> str | None:
        # guard: unscoped-ok: the paired file of a rotation the reader may already see (its id only)
        found = FeatureFile.objects.filter(request_id=row.request_id).values_list("pk", flat=True).first()
        return str(found) if found else None
