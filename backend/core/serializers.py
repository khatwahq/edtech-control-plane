"""Base serializer: explicit fields only (SECURITY_AND_PERMISSIONS.md §2)."""

from django.core.exceptions import ImproperlyConfigured
from rest_framework import serializers


class StrictModelSerializer(serializers.ModelSerializer):
    """A ModelSerializer that refuses ``fields = '__all__'`` and ``exclude`` when the class is defined."""

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        meta = getattr(cls, "Meta", None)
        if meta is None:
            return
        if hasattr(meta, "exclude"):
            raise ImproperlyConfigured(f"{cls.__name__}: Meta.exclude is not allowed; list the fields")
        fields = getattr(meta, "fields", None)
        if not isinstance(fields, (list, tuple)) or not fields:
            raise ImproperlyConfigured(f"{cls.__name__}: Meta.fields must be an explicit, non-empty list")
