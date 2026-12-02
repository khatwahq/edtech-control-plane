"""Base serializer: explicit fields only (SECURITY_AND_PERMISSIONS.md §2).

Every ModelSerializer in the project subclasses StrictModelSerializer (a guard test checks this). The Meta is checked
when the class is defined and again whenever the serializer builds its fields, so changing Meta after the class body
is caught too.
"""

from django.core.exceptions import ImproperlyConfigured
from rest_framework import serializers


def _check_meta(cls) -> None:
    meta = getattr(cls, "Meta", None)
    if meta is None:
        return
    if hasattr(meta, "exclude"):
        raise ImproperlyConfigured(f"{cls.__name__}: Meta.exclude is not allowed; list the fields")
    fields = getattr(meta, "fields", None)
    if not isinstance(fields, (list, tuple)) or not fields or serializers.ALL_FIELDS in fields:
        raise ImproperlyConfigured(f"{cls.__name__}: Meta.fields must be an explicit, non-empty list")
    if getattr(meta, "depth", 0):
        raise ImproperlyConfigured(f"{cls.__name__}: Meta.depth is not allowed; declare nested StrictModelSerializers")


def _check_nested(cls) -> None:
    for name, field in getattr(cls, "_declared_fields", {}).items():
        nested = field.child if isinstance(field, serializers.ListSerializer) else field
        if isinstance(nested, serializers.ModelSerializer) and not isinstance(nested, StrictModelSerializer):
            raise ImproperlyConfigured(
                f"{cls.__name__}.{name}: nested {type(nested).__name__} must subclass StrictModelSerializer"
            )


class StrictModelSerializer(serializers.ModelSerializer):
    """A ModelSerializer that refuses implicit fields: no ``'__all__'``, no ``exclude``, no ``depth``, and nested
    model serializers must be StrictModelSerializers too."""

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        _check_meta(cls)
        _check_nested(cls)

    def get_field_names(self, declared_fields, info):
        _check_meta(type(self))  # Meta may have been changed after the class body
        _check_nested(type(self))
        return super().get_field_names(declared_fields, info)
