"""What the API shows of monitoring. A report token is shown by its key id and dates only; the bearer string is
returned once, by issue and rotate, outside any serializer (views.TokenIssueView)."""

from rest_framework import serializers

from core.serializers import StrictModelSerializer

from .models import ReportToken


class ReportTokenSerializer(StrictModelSerializer):
    replaces = serializers.SlugRelatedField(slug_field="key_id", read_only=True)

    class Meta:
        model = ReportToken
        fields = ["key_id", "created_at", "first_used_at", "last_used_at", "revoked_at", "ended", "replaces"]
        read_only_fields = fields
