"""Settings, Catalogs: what a form may offer (SECURITY_AND_PERMISSIONS.md §6.2zk).

**Who.** Reading needs a server reader (the currencies alone: any signed-in staff member, ``currencies()``); every
write needs ``servers.manage``. A plan's price is a server cost: it is read and written only by someone who also holds
``servers.costs``. No step-up, like the pipeline's lists (``crm.pipeline``) and a server's own cost
(``fleet.services.set_cost``).

**The rules.** Nothing is deleted: an entry is hidden (``is_active`` false) and stays readable. A region or a plan
belongs to one provider for good. A name is used once in its list, whatever its case (the regions of one provider are
one list, and so are its plans). At most one default per list, never a hidden one (409 ``default_hidden``); choosing a
new default clears the old one, which gets a new version and its own event. A reorder names the whole list.

**Currencies.** A name is an ISO 4217 code with two decimals (``catalogs.currencies`` says why). Money a
person records in ``fleet``, ``finance``, ``expenses``, ``crm`` or a plan here must use a currency that is on the list
and not hidden (400 ``currency_not_listed``, through ``core.currencies``, which says what is asked and when). A row that
already holds a currency keeps it: hiding one never stops its edit, correction or reversal, nor a read.

**Use count.** Servers keep free text. An entry counts the servers, archived ones left out, whose text equals its name
once case and spaces are evened out: the provider for a provider; the OS for an OS image; provider and region, or
provider and plan, for the other two. Nothing is stored, so renaming an entry stops it matching servers that hold the
old name. A currency is not counted (null, never 0): contracts, payments, invoices, rates, expenses and leads each hold
their own code. Most are in ``finance``, which this app may not import, and behind permissions its readers may not
hold.

**Locks** (DEVELOPMENT.md, "Lock order"): the actor (step 1), one advisory lock for all the catalogs (their lists may
hold no row to lock), the session (step 3), the rows, and the audit events last.
"""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass

from django.db import IntegrityError, connection, transaction

from audit import services as audit
from core.currencies import TOTALS, require_listed
from core.querysets import ALL
from fleet.models import SERVER_READERS, Server
from rbac import services as rbac

from .currencies import OTHER_DECIMALS, TWO_DECIMALS
from .exceptions import Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .models import NAME_MAX, Currency, OSImage, Plan, Provider, Region

MANAGE = "servers.manage"
COSTS = "servers.costs"
PRICE_FIELDS = ("monthly_price_minor", "currency")
LIST_MAX = 100  # entries in one list
NAME_ONCE = (
    "catalogs_provider_name_once", "catalogs_region_name_once",
    "catalogs_plan_name_once", "catalogs_os_image_name_once", "catalogs_currency_name_once",
)  # fmt: skip
LOCK = 734_601  # pg advisory lock: one change of the catalogs at a time


@dataclass(frozen=True)
class Kind:
    name: str
    model: type
    fields: tuple[str, ...] = ()  # what an entry holds besides its name and flags

    @property
    def of_provider(self) -> bool:
        return self.model in (Region, Plan)


PROVIDERS = Kind("providers", Provider)
REGIONS = Kind("regions", Region)
PLANS = Kind("plans", Plan, ("vcpu", "ram_mb", "disk_gb", *PRICE_FIELDS))
OS_IMAGES = Kind("os_images", OSImage)
CURRENCIES = Kind("currencies", Currency)
KINDS = {kind.name: kind for kind in (PROVIDERS, REGIONS, PLANS, OS_IMAGES, CURRENCIES)}


# --- reads ------------------------------------------------------------------------------------------------------------


def reader_key(user) -> str:
    held = rbac.effective_permissions(user)
    return next((key for key in SERVER_READERS if key in held), SERVER_READERS[0])


def sees_prices(user) -> bool:
    return COSTS in rbac.effective_permissions(user)


def entries(user, kind: Kind):
    """The entries in the order a page shows them: regions and plans together under their provider."""
    rows = kind.model.objects.for_user(user, reader_key(user))
    if not kind.of_provider:
        return rows
    return rows.select_related("provider").order_by("provider__order", "provider_id", "order", "id")


def currencies():
    """The currencies in their order, hidden ones included, for any signed-in staff member (the view checks that)."""
    # guard: unscoped-ok: a list of ISO codes, no secret; finance people read it without a server permission
    return Currency.objects.all()


def offered(code: str) -> bool:
    """Whether the list has this currency and it is not hidden: the answer behind ``core.currencies``. Read only, with
    no lock: a write of money never waits for an edit of the lists."""
    # guard: unscoped-ok: a yes or no about one ISO code; the caller checked its own permission
    return Currency.objects.filter(name=code, is_active=True).exists()


def tidy(value: str) -> str:
    return " ".join(value.split())


def _same(value: str) -> str:
    return tidy(value).casefold()


class UseCount:
    """How many of the servers ``user`` may read use an entry; read once for a whole answer."""

    def __init__(self, user):
        servers = Server.objects.for_user(user, reader_key(user)).filter(archived_at__isnull=True)
        self.providers, self.regions, self.plans, self.os_images = Counter(), Counter(), Counter(), Counter()
        for provider, region, plan, os_name in servers.values_list("provider", "region", "plan", "os"):
            self.os_images[_same(os_name)] += 1
            provider = _same(provider)
            self.providers[provider] += 1
            self.regions[provider, _same(region)] += 1
            self.plans[provider, _same(plan)] += 1

    def of(self, row) -> int | None:
        if isinstance(row, Currency):
            return None  # not counted: see "Use count" above
        if isinstance(row, Provider):
            return self.providers[_same(row.name)]
        if isinstance(row, OSImage):
            return self.os_images[_same(row.name)]
        counts = self.regions if isinstance(row, Region) else self.plans
        return counts[_same(row.provider.name), _same(row.name)]


# --- writes -----------------------------------------------------------------------------------------------------------


def _require_manage(permissions: dict) -> None:
    if permissions.get(MANAGE) != ALL:
        raise Forbidden(f"You need the {MANAGE} permission.", "permission_denied")


def _require_costs(permissions: dict, values: dict) -> None:
    if any(field in values for field in PRICE_FIELDS) and permissions.get(COSTS) != ALL:
        raise Forbidden(f"You need the {COSTS} permission to set a price.", "permission_denied")


# Checked by the view before it reads the request or looks anything up: a refused caller gets 403 (audited), never a
# 400 or a 404. The service checks again under its locks.
@audit.refusals("catalogs.entry_saved", target_type="catalog_entry")
def may_write(actor, *, request=None) -> None:
    _require_manage(rbac.effective_permissions(actor))


def _begin(actor, values: dict | None = None):
    actor, permissions = rbac.lock_actor(actor)
    _require_manage(permissions)
    _require_costs(permissions, values or {})
    # guard: unscoped-ok: an advisory lock, no rows read
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK])
    return actor


def _list_of(kind: Kind, provider_id=None) -> list:
    """The one list a change is about: every provider, or one provider's regions or plans."""
    # guard: unscoped-ok: a list edited by holders of servers.manage (scope all), checked by the caller
    rows = kind.model.objects.all()
    return list(rows.filter(provider_id=provider_id) if kind.of_provider else rows)


def _check_version(seen: int | None, current: int) -> None:
    if seen is None:
        raise VersionRequired("Name the version this change was made on.", "version_required")
    if seen != current:
        raise StaleVersion()


def _check_currency(code: str) -> None:
    if code in OTHER_DECIMALS:
        raise Invalid(
            f"{code} does not have two decimals. Parts of the panel still write every amount with two, so an amount in "
            "it could be recorded or shown wrongly.",
            "currency_not_two_decimals",
        )
    if code not in TWO_DECIMALS:
        raise Invalid("Give an ISO 4217 currency code, three capital letters, like EGP.", "invalid_currency")


def _checked_name(kind: Kind, rows: list, value: str, row=None) -> str:
    name = tidy(value)
    if kind is CURRENCIES:
        _check_currency(name)
    if not name or len(name) > NAME_MAX:
        raise Invalid(f"A name of 1 to {NAME_MAX} characters.", "invalid_name")
    if any(_same(other.name) == _same(name) for other in rows if other is not row):
        raise Conflict("This name is already used.", "name_taken")
    return name


@contextmanager
def _name_once():
    """The database has the last word on a name: it folds a few letters unlike Python (the dotted capital I), so a name
    ``_checked_name`` let through may still be taken there. In a savepoint, so the transaction can still be used."""
    try:
        with transaction.atomic():
            yield
    except IntegrityError as exc:
        name = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)
        if name not in NAME_ONCE:
            raise
        raise Conflict("This name is already used.", "name_taken") from exc


def _check_entry(row) -> None:
    if row.is_default and not row.is_active:
        raise Conflict("The default cannot be hidden: choose another default first.", "default_hidden")
    if isinstance(row, Plan) and (row.monthly_price_minor is None) != (not row.currency):
        raise Invalid("Give the price and its currency together, or neither.", "price_incomplete")


def _record(kind: Kind, request, actor, row, fields, *, created: bool = False) -> None:
    """The list and the NAMES of the fields changed: never an entry's name or a price."""
    audit.record(
        "catalogs.entry_saved",
        actor=actor,
        target_type="catalog_entry",
        target_id=row.pk,
        request=request,
        details={"list": kind.name, "fields": sorted(fields), "created": created},
    )


def _save(kind: Kind, request, actor, row, fields: list[str]) -> None:
    row.version += 1
    with _name_once():
        row.save(update_fields=[*fields, "version", "updated_at"])
    _record(kind, request, actor, row, fields)


def _clear_default(kind: Kind, request, actor, rows: list, row) -> None:
    for other in rows:
        if other.is_default and other is not row:
            other.is_default = False
            _save(kind, request, actor, other, ["is_default"])


@audit.refusals("catalogs.entry_saved", target_type="catalog_entry")
def create(actor, kind: Kind, *, values: dict, request=None):
    """A new entry at the end of its list."""
    values = dict(values)
    with transaction.atomic(), audit.batch():
        actor = _begin(actor, values)
        if kind.of_provider:
            pk = values.pop("provider")
            # guard: unscoped-ok: the provider the caller named; the caller holds servers.manage (scope all)
            provider = Provider.objects.filter(pk=pk).first()
            if provider is None:
                raise Invalid("This provider does not exist.", "unknown_provider")
            rows, row = _list_of(kind, pk), kind.model(provider=provider)
        else:
            rows, row = _list_of(kind), kind.model()
        if len(rows) >= LIST_MAX:
            raise Conflict(f"A list holds at most {LIST_MAX} entries.", "list_full")
        values["name"] = _checked_name(kind, rows, values["name"])
        require_listed(values.get("currency"), "currency")
        for field, value in values.items():
            setattr(row, field, value)
        row.order = max((other.order for other in rows), default=0) + 10
        _check_entry(row)
        rbac.require_session(actor, request)
        if row.is_default:
            _clear_default(kind, request, actor, rows, row)
        with _name_once():
            row.save(force_insert=True)
        _record(kind, request, actor, row, values, created=True)
    return row


@audit.refusals("catalogs.entry_saved", target_type="catalog_entry", target_arg="row")
def update(actor, kind: Kind, row, *, changes: dict, version: int | None, request=None):
    """Renames, hides, shows or makes default, and changes a plan's specs or price. Nothing changed: no new version
    and no event."""
    with transaction.atomic(), audit.batch():
        actor = _begin(actor, changes)
        rows = _list_of(kind, getattr(row, "provider_id", None))
        row = next((other for other in rows if other.pk == row.pk), None)
        if row is None:
            raise NotFound("This entry does not exist.", "not_found")
        _check_version(version, row.version)
        changes = dict(changes)
        if "name" in changes:
            changes["name"] = _checked_name(kind, rows, changes["name"], row)
        if "currency" in changes:
            require_listed(changes["currency"], "currency", kept=row.currency)
        fields = [field for field, value in changes.items() if getattr(row, field) != value]
        if isinstance(row, Currency) and row.name == TOTALS:
            if "name" in fields or ("is_active" in fields and not changes["is_active"]):
                raise Conflict(
                    f"Every total is in {TOTALS}: it stays on the list, with its code.", "currency_of_totals"
                )
        for field in fields:
            setattr(row, field, changes[field])
        _check_entry(row)
        rbac.require_session(actor, request)
        if fields:
            if "is_default" in fields and row.is_default:
                _clear_default(kind, request, actor, rows, row)
            _save(kind, request, actor, row, fields)
    return row


@audit.refusals("catalogs.entry_saved", target_type="catalog_entry")
def reorder(actor, kind: Kind, *, items: list[tuple], request=None) -> None:
    """``items``: ``(id, version)`` of EVERY entry of one list, hidden ones included, in the new order. All or
    nothing."""
    with transaction.atomic(), audit.batch():
        actor = _begin(actor)
        ids = [pk for pk, _ in items]
        # guard: unscoped-ok: the entry the caller named; the caller holds servers.manage (scope all)
        first = kind.model.objects.filter(pk=ids[0]).first()
        rows = {row.pk: row for row in _list_of(kind, getattr(first, "provider_id", None))}
        if len(set(ids)) != len(ids) or set(ids) != set(rows):
            raise Invalid("Name every entry of the list once, in the new order.", "order_mismatch")
        for pk, version in items:
            _check_version(version, rows[pk].version)
        rbac.require_session(actor, request)
        for place, pk in enumerate(ids, start=1):
            row = rows[pk]
            if row.order != place * 10:
                row.order = place * 10
                _save(kind, request, actor, row, ["order"])
