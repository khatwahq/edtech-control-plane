"""Known-bad: serializers that expose the removed Owner flag. The guard must flag both."""

from rest_framework import serializers

from accounts.models import StaffUser
from core.serializers import StrictModelSerializer


class Declared(serializers.Serializer):
    is_owner = serializers.BooleanField()


class Listed(StrictModelSerializer):
    is_owner = serializers.BooleanField(read_only=True)

    class Meta:
        model = StaffUser
        fields = ["id", "is_owner"]
