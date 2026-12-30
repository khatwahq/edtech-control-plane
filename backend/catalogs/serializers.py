"""The catalogs' inputs (closed: an unknown field answers 400) and their one output."""

from __future__ import annotations

from rest_framework import serializers

from .models import CURRENCY, PRICE_MAX, SIZE_MAX, VCPU_MAX
from .services import CURRENCIES, LIST_MAX, OS_IMAGES, PLANS, PRICE_FIELDS, PROVIDERS, REGIONS


class Closed(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = sorted(set(data) - set(self.fields))
            if unknown:
                raise serializers.ValidationError({key: ["Unknown field."] for key in unknown})
        return super().to_internal_value(data)


class StrictBoolean(serializers.BooleanField):
    """A JSON true or false only."""

    def to_internal_value(self, data):
        if type(data) is not bool:
            self.fail("invalid", input=data)
        return data


def _version():
    return serializers.IntegerField(min_value=1, required=False)  # missing: 428 version_required (the service)


class _Entry(Closed):
    name = serializers.CharField(max_length=200)  # the service evens out its spaces, then checks its length
    is_active = StrictBoolean(required=False)
    is_default = StrictBoolean(required=False)


class _Plan(_Entry):
    vcpu = serializers.IntegerField(min_value=1, max_value=VCPU_MAX)
    ram_mb = serializers.IntegerField(min_value=1, max_value=SIZE_MAX)
    disk_gb = serializers.IntegerField(min_value=1, max_value=SIZE_MAX)
    monthly_price_minor = serializers.IntegerField(min_value=0, max_value=PRICE_MAX, required=False, allow_null=True)
    currency = serializers.RegexField(CURRENCY, required=False, allow_null=True)

    def validate_currency(self, value):
        return value or ""


class ProviderCreate(_Entry):
    pass


class OSImageCreate(_Entry):
    pass


class CurrencyCreate(_Entry):
    pass


class RegionCreate(_Entry):
    provider = serializers.UUIDField()


class PlanCreate(_Plan):
    provider = serializers.UUIDField()


class EntryUpdate(_Entry):
    version = _version()


class PlanUpdate(_Plan):
    version = _version()


class OrderItem(Closed):
    id = serializers.UUIDField()
    version = _version()


class Order(Closed):
    items = OrderItem(many=True, allow_empty=False, max_length=LIST_MAX)


INPUTS = {  # list: (create, update)
    PROVIDERS.name: (ProviderCreate, EntryUpdate),
    REGIONS.name: (RegionCreate, EntryUpdate),
    PLANS.name: (PlanCreate, PlanUpdate),
    OS_IMAGES.name: (OSImageCreate, EntryUpdate),
    CURRENCIES.name: (CurrencyCreate, EntryUpdate),
}


def entry_data(kind, row, uses=None, *, prices: bool = False) -> dict:
    """An entry with its use count (``servers``; null: not counted), left out without ``uses``. A plan's price is left
    out unless ``prices`` (servers.costs)."""
    data = {"id": str(row.pk)}
    if kind.of_provider:
        data["provider"] = str(row.provider_id)
    data["name"] = row.name
    for field in kind.fields:
        if field not in PRICE_FIELDS:
            data[field] = getattr(row, field)
        elif prices:
            data[field] = None if getattr(row, field) == "" else getattr(row, field)
    data |= {
        "order": row.order,
        "is_active": row.is_active,
        "is_default": row.is_default,
        "version": row.version,
    }
    return data if uses is None else {**data, "servers": uses.of(row)}
