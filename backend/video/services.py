"""Which video library is whose, what the service costs us, our selling prices, and what each client pays. No server
is called here: a library is created and set up at the service by jobs (``library_requests``, ``library_jobs``), and its
use is read by a command (``usage_reader``).

**Who.** Reading needs ``video.view``; linking a library and setting a plan need ``video.manage`` and a step-up. The
cost list and the selling price list need ``video.costs``, and an Owner with a step-up to change them. What a client
pays (a markup or a package price) is shown to a holder of ``video.costs``, and to a holder of ``video.manage``, who
types it; the rule of the AI service's plans (decision 57).

**The use.** An hourly command in ``web`` reads it (``usage_reader``), ``usage`` works out a month, and GPU minutes are
typed (``record_extra``: ``video.manage``, without a step-up).

**No margin is an Owner's explicit choice.** A plan at our cost (``pass_through``), a package at or below what its two
limits cost us, and a selling price at or below our cost, on any day it counts: each needs an Owner and a reason from a
closed list. A price list names the items the reason is for, so a mistyped price is never excused by the reason of
another. The reason goes into the audit log; the optional note stays on the row. Any other plan or price list refuses a
reason. A cost list recorded later can still reach a selling price: the cost is a fact and is taken, ``prices`` names
the items, and no plan is put on that price list until an Owner records another.

**The rules.** Nothing is deleted or overwritten. A plan or a list counts from its ``starts_on`` until the next
one's, and of one day's the highest version counts. It may start in the past (a correction) or up to a year ahead (an
agreed change). Every write names the version it was made on: the newest one read, 0 when there is none.

**Locks** (DEVELOPMENT.md, "Lock order"): the actor (step 1), the client (step 2b) or, for the cost list and the
selling price list, one advisory lock (step 2i), the session (step 3), and the audit event last."""

from __future__ import annotations

from collections.abc import Iterable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from core.periods import EARLIEST, month_of
from fleet.models import Client
from rbac import services as rbac

from . import library_jobs as library_jobs  # the ssh-worker's way in, remote.video_jobs
from . import library_setup as library_setup  # and remote.video_setup_jobs
from . import usage
from .exceptions import Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .models import (
    COSTS,
    MANAGE,
    PRICED_ITEMS,
    VIEW,
    VideoExtraUsage,
    VideoLibrary,
    VideoPlan,
    VideoPrice,
    VideoRate,
    VideoUsageReading,
)

CLIENT_PURPOSE = "video.client"
RATES_PURPOSE = "video.rates"
RATES_LOCK = 734_611  # pg advisory lock: one new cost or price list at a time (a table may hold no row to lock)
AHEAD = timedelta(days=366)
GB = 10**9  # bytes, as the service writes it; if it counts 2^30, a package is judged a little too strictly


def enabled() -> bool:
    return settings.VIDEO_BILLING_ENABLED


def may_see_prices(user) -> bool:
    return bool({COSTS, MANAGE} & set(rbac.effective_permissions(user)))


def _require(permissions, key: str) -> None:
    if key not in permissions:
        raise Forbidden("You do not have permission to do this.", "permission_denied")


def _owner_only(user, message: str) -> None:
    if not rbac.is_owner(user):
        raise Forbidden(message, "owner_required")


def _require_owner(user, permissions) -> None:
    _require(permissions, COSTS)
    _owner_only(user, "Only an Owner can change the cost list or the selling prices.")


def _check_reason(no_margin: bool, values: dict) -> None:
    if no_margin and not values.get("reason"):
        raise Invalid("This leaves no margin. Say why.", "reason_required")
    if not no_margin and (values.get("reason") or values.get("note")):
        raise Invalid("This has a margin: a reason is not used.", "reason_not_used")


def _check_items(low: list[str], named: list[str]) -> None:
    """The Owner names exactly the items sold with no margin: a price nobody meant to be that low is not let through by
    the reason given for another."""
    if set(low) - set(named):
        missing = ", ".join(name for name in low if name not in named)
        raise Invalid(f"These are at or below our cost and are not named: {missing}.", "no_margin_items_missing")
    if set(named) - set(low):
        raise Invalid("Only an item at or below our cost is named.", "no_margin_items_unused")


# Checked by the view before it reads the request or looks anything up: a refused caller gets 403 (audited), never a
# 400 or a 404. The service checks again under its locks.
@audit.refusals("video.library_linked", target_type="client")
def may_link(actor, *, request=None) -> None:
    _require(rbac.effective_permissions(actor), MANAGE)


@audit.refusals("video.library_unlinked", target_type="client")
def may_unlink(actor, *, request=None) -> None:
    _require(rbac.effective_permissions(actor), MANAGE)


@audit.refusals("video.plan_recorded", target_type="client")
def may_set_plan(actor, *, request=None) -> None:
    _require(rbac.effective_permissions(actor), MANAGE)


@audit.refusals("video.extra_usage_recorded", target_type="client")
def may_record_extra(actor, *, request=None) -> None:
    _require(rbac.effective_permissions(actor), MANAGE)


@audit.refusals("video.rates_recorded", target_type="video_rate")
def may_change_rates(actor, *, request=None) -> None:
    _require_owner(actor, rbac.effective_permissions(actor))


@audit.refusals("video.prices_recorded", target_type="video_price")
def may_change_prices(actor, *, request=None) -> None:
    _require_owner(actor, rbac.effective_permissions(actor))


def in_force(rows: Iterable, day: date):
    """Of plans, cost lists or price lists the one that counts on ``day``, or None."""
    begun = [row for row in rows if row.starts_on <= day]
    return max(begun, key=lambda row: (row.starts_on, row.version), default=None)


def _without_margin(price: VideoPrice, rates: Iterable[VideoRate], days: Iterable[date]) -> list[str]:
    """The items sold at or below our cost on any of ``days``, each with a cost list."""
    costs = [in_force(rates, day) for day in days]
    return [name for name in PRICED_ITEMS if any(getattr(price, name) <= getattr(cost, name) for cost in costs)]


def _newest(rows: Iterable) -> int:
    return max((row.version for row in rows), default=0)


def _check_version(seen: int | None, current: int) -> None:
    if seen is None:
        raise VersionRequired("Name the version this change was made on.", "version_required")
    if seen != current:
        raise StaleVersion(current)


def _check_day(starts_on: date) -> None:
    if not EARLIEST <= starts_on <= timezone.localdate() + AHEAD:
        raise Invalid("The first day is not before 2000, nor more than a year ahead.", "invalid_starts_on")


# --- reads ----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Line:
    client: Client
    library: VideoLibrary | None  # the one linked now
    plan: VideoPlan | None  # the one in force today


@dataclass(frozen=True)
class Detail(Line):
    library_version: int  # of the client's newest link, unlinked or not; 0: never linked
    plans: list[VideoPlan]  # newest first; one that starts later is here and not yet in force
    use: usage.Use


def overview(actor) -> list[Line]:
    """The clients that have, or once had, a library or a plan."""
    _require(rbac.effective_permissions(actor), VIEW)
    libraries = VideoLibrary.objects.for_user(actor, VIEW).filter(unlinked_at__isnull=True)
    begun = VideoPlan.objects.for_user(actor, VIEW).filter(starts_on__lte=timezone.localdate())
    plans = begun.order_by("client_id", "-starts_on", "-version").distinct("client_id")
    linked = {row.client_id: row for row in libraries}
    planned = {row.client_id: row for row in plans}
    # guard: unscoped-ok: names of clients with a video row; every video permission is scope all, checked above
    clients = Client.objects.filter(Q(video_libraries__isnull=False) | Q(video_plans__isnull=False)).distinct()
    return [Line(row, linked.get(row.pk), planned.get(row.pk)) for row in clients.order_by("name", "id")]


def _detail(actor, key: str, client: Client) -> Detail:
    links = list(VideoLibrary.objects.for_user(actor, key).filter(client=client))
    plans = list(VideoPlan.objects.for_user(actor, key).filter(client=client).order_by("-version"))
    return Detail(
        client=client,
        library=next((row for row in links if row.unlinked_at is None), None),
        plan=in_force(plans, timezone.localdate()),
        library_version=_newest(links),
        plans=plans,
        use=usage.of_client(
            client,
            VideoLibrary.objects.for_user(actor, key),
            VideoUsageReading.objects.for_user(actor, key),
            VideoExtraUsage.objects.for_user(actor, key),
        ),
    )


def detail(actor, client_id) -> Detail:
    _require(rbac.effective_permissions(actor), VIEW)
    # guard: unscoped-ok: the client the caller named; every video permission is scope all, checked above
    client = Client.objects.filter(pk=client_id).first()
    if client is None:
        raise NotFound("This client does not exist.", "not_found")
    return _detail(actor, VIEW, client)


def rates(actor) -> tuple[VideoRate | None, list[VideoRate]]:
    """The cost list in force today, and every one recorded, newest first."""
    _require(rbac.effective_permissions(actor), COSTS)
    rows = list(VideoRate.objects.for_user(actor, COSTS).order_by("-version"))
    return in_force(rows, timezone.localdate()), rows


def _prices(actor) -> tuple[VideoPrice | None, list[VideoPrice], list[str]]:
    today = timezone.localdate()
    rows = list(VideoPrice.objects.for_user(actor, COSTS).order_by("-version"))
    current = in_force(rows, today)
    # a price list is recorded only over a cost list, so one in force has one to compare with
    low = _without_margin(current, list(VideoRate.objects.for_user(actor, COSTS)), [today]) if current else []
    return current, rows, low


def prices(actor) -> tuple[VideoPrice | None, list[VideoPrice], list[str]]:
    """The selling price list in force today, every one recorded, newest first, and the items that today's list sells
    at or below today's cost."""
    _require(rbac.effective_permissions(actor), COSTS)
    return _prices(actor)


# --- a client's library and plan ------------------------------------------------------------------------------------


@contextmanager
def _changing(actor, client_id):
    """One change of one client: yields the actor and the client under their locks. The caller makes its own checks,
    then ``_confirm``, then the change."""
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, MANAGE)
        # guard: unscoped-ok: the client the caller named; video.manage is scope all, checked above
        client = Client.objects.select_for_update(no_key=True).filter(pk=client_id).first()
        if client is None:
            raise NotFound("This client does not exist.", "not_found")
        yield actor, client


def library_is_a_clients(library_id) -> bool:
    """Whether any client has this library now: for the host command that only ever touches the test library."""
    # guard: unscoped-ok: a yes or no about one library, for a person on the panel's own server
    return VideoLibrary.objects.filter(library_uuid=library_id, unlinked_at__isnull=True).exists()


def another_library(library_id):
    """A library linked to any other client now, or None: to prove that a key does not reach it."""
    # guard: unscoped-ok: one library's id, for the ssh-worker's test of a key; no client is told
    others = VideoLibrary.objects.filter(unlinked_at__isnull=True).exclude(library_uuid=library_id)
    return others.values_list("library_uuid", flat=True).first()


def _confirm(actor, request, purpose: str) -> None:
    rbac.require_session(actor, request)
    accounts.require_step_up(getattr(request, "staff_session", None), purpose)


def _writable(client: Client) -> None:
    if client.status == Client.Status.ARCHIVED:
        raise Conflict("This client is archived.", "client_archived")


def _why(row: VideoPlan | VideoPrice) -> dict:
    return {"reason": row.reason} if row.reason else {}  # a code of the closed list, never the note


def _record(action: str, actor, request, client: Client, **details) -> None:
    audit.record(action, actor=actor, target_type="client", target_id=client.pk, request=request, details=details)


@audit.refusals("video.library_linked", target_type="client")
def link_library(actor, client_id, *, library_id, version: int | None, request=None) -> Detail:
    """Links a library to a client that has none now. Another library is linked only after the first is unlinked, so
    a library is never swapped by one mistaken request."""
    with _changing(actor, client_id) as (actor, client):
        _writable(client)
        before = _detail(actor, MANAGE, client)
        _check_version(version, before.library_version)
        if before.library is not None:
            raise Conflict("This client has a library. Unlink it first.", "already_linked")
        library_jobs.refuse_if_active(client)
        library_jobs.settled(client)
        _confirm(actor, request, CLIENT_PURPOSE)
        row = library_jobs.link(client, library_id, actor)
        if row is None:
            raise Conflict("This library is another client's.", "library_taken")
        _record("video.library_linked", actor, request, client, library_ref=str(library_id), version=row.version)
        return _detail(actor, MANAGE, client)


@audit.refusals("video.library_unlinked", target_type="client")
def unlink_library(actor, client_id, *, version: int | None, request=None) -> Detail:
    """Dates the link; the row stays. Allowed for an archived client too: its library may be given to another."""
    with _changing(actor, client_id) as (actor, client):
        before = _detail(actor, MANAGE, client)
        _check_version(version, before.library_version)
        row = before.library
        if row is None:
            raise NotFound("This client has no library.", "not_linked")
        library_jobs.refuse_if_active(client)
        _confirm(actor, request, CLIENT_PURPOSE)
        library_jobs.settings_settled(client)
        row.unlinked_at, row.unlinked_by = timezone.now(), actor
        row.save(update_fields=sorted(VideoLibrary.UNLINKING))
        _record(
            "video.library_unlinked", actor, request, client, library_ref=str(row.library_uuid), version=row.version
        )
        return _detail(actor, MANAGE, client)


def _has_no_margin(values: dict, plans: Iterable[VideoPlan]) -> bool:
    """A package is judged as if the client used both limits whole, on every day it counts. GPU time has no limit in a
    package, so it is not in the comparison. A caller who may not see the costs is told only yes or no."""
    if values["mode"] != VideoPlan.Mode.PACKAGE:
        return values["mode"] == VideoPlan.Mode.PASS_THROUGH
    if values["package_price_micro"] == 0:
        return True
    # guard: unscoped-ok: the cost list, to judge the package by; nothing of it is answered
    costs = list(VideoRate.objects.all())
    if in_force(costs, values["starts_on"]) is None:
        raise Conflict(
            "No cost list counts on this day. An Owner records what the service costs first.", "no_cost_list"
        )
    enterprise = values["drm_tier"] == VideoPlan.DrmTier.ENTERPRISE
    delivery = "delivery_gb_enterprise_micro" if enterprise else "delivery_gb_basic_micro"
    days = _days_to_judge(values["starts_on"], plans, costs)
    return any(
        values["package_price_micro"] * GB
        <= values["storage_limit_bytes"] * cost.storage_gb_month_micro
        + values["delivery_limit_bytes"] * getattr(cost, delivery)
        for cost in (in_force(costs, day) for day in days)
    )


def _check_price_list(starts_on: date, plans: Iterable[VideoPlan]) -> None:
    """A plan on the price list needs one in force on its first day, and on every day it counts one with a margin on
    every item, unless an Owner named the item. No price is told: the caller may not see them."""
    # guard: unscoped-ok: the selling price lists, to judge a plan by; nothing of them is answered
    prices = list(VideoPrice.objects.all())
    if in_force(prices, starts_on) is None:
        raise Conflict("No selling price list counts on this day. An Owner records one first.", "no_price_list")
    # guard: unscoped-ok: the cost lists, to judge the price lists by; nothing of them is answered
    costs = list(VideoRate.objects.all())
    for day in _days_to_judge(starts_on, plans, [*prices, *costs]):
        price = in_force(prices, day)
        if set(_without_margin(price, costs, [day])) - set(price.no_margin_items):
            raise Conflict(
                "The selling prices no longer cover our cost. An Owner records new ones.", "price_list_too_low"
            )


@audit.refusals("video.plan_recorded", target_type="client")
def set_plan(actor, client_id, *, values: dict, version: int | None, request=None) -> Detail:
    """A new version of the client's plan. The client needs no library yet: a plan may be agreed first."""
    with _changing(actor, client_id) as (actor, client):
        _writable(client)
        before = _detail(actor, MANAGE, client)
        _check_version(version, _newest(before.plans))
        _check_day(values["starts_on"])
        if values["mode"] == VideoPlan.Mode.PRICE_LIST:
            _check_price_list(values["starts_on"], before.plans)
        # before the margin is judged: the answer says on which side of our cost a price is (a refusal is audited)
        _confirm(actor, request, CLIENT_PURPOSE)
        no_margin = _has_no_margin(values, before.plans)
        if no_margin:
            _owner_only(actor, "Only an Owner can give a plan with no margin.")
        _check_reason(no_margin, values)
        row = VideoPlan.objects.create(client=client, version=version + 1, created_by=actor, **values)
        _record(
            "video.plan_recorded",
            actor,
            request,
            client,
            version=row.version,
            mode=row.mode,
            drm_tier=row.drm_tier,
            gpu_allowed=row.gpu_allowed,
            starts_on=row.starts_on.isoformat(),
            **_why(row),
        )
        return _detail(actor, MANAGE, client)


@audit.refusals("video.extra_usage_recorded", target_type="client")
def record_extra(actor, client_id, month: date, *, gpu_minutes: int, version: int | None, request=None) -> Detail:
    """The GPU minutes of a client in a month, which the service gives by no API: typed by a person. A correction is a
    new row, made on the version it corrects. No step-up: it changes no plan, no price and no library."""
    with _changing(actor, client_id) as (actor, client):
        _writable(client)
        if not EARLIEST <= month <= month_of(timezone.localdate()):
            raise Invalid("The month is not before 2000, nor one that has not begun.", "invalid_month")
        _check_version(version, usage.typed_version(VideoExtraUsage.objects.for_user(actor, MANAGE), client, month))
        rbac.require_session(actor, request)
        row = usage.type_minutes(actor, client, month, version + 1, gpu_minutes)
        month_name = f"{month:%Y-%m}"
        _record("video.extra_usage_recorded", actor, request, client, month=month_name, version=row.version)
        return _detail(actor, MANAGE, client)


# --- the cost list and the selling price list -----------------------------------------------------------------------


@contextmanager
def _changing_lists(actor):
    """One change of either list: a price is judged against the cost list, so the two share one lock."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require_owner(actor, permissions)
        # guard: unscoped-ok: an advisory lock, no rows read
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [RATES_LOCK])
        yield actor


@audit.refusals("video.rates_recorded", target_type="video_rate")
def set_rates(actor, *, values: dict, version: int | None, request=None) -> tuple[VideoRate | None, list[VideoRate]]:
    with _changing_lists(actor) as actor:
        _check_version(version, _newest(VideoRate.objects.for_user(actor, COSTS)))
        _check_day(values["starts_on"])
        _confirm(actor, request, RATES_PURPOSE)
        row = VideoRate.objects.create(version=version + 1, created_by=actor, **values)
        audit.record(
            "video.rates_recorded",
            actor=actor,
            target_type="video_rate",
            target_id=row.pk,
            request=request,
            details={"version": row.version, "starts_on": row.starts_on.isoformat()},
        )
        return rates(actor)


def _days_to_judge(starts_on: date, others: Iterable, lists: Iterable) -> list[date]:
    """The days on which something new (a price list, or a client's plan) first meets one of ``lists``: its own first
    day, and the first day of each list that starts later, up to the first day of the next of ``others``, its kind."""
    later = [row.starts_on for row in others if row.starts_on > starts_on]
    end = min(later, default=date.max)
    return [starts_on, *sorted({row.starts_on for row in lists if starts_on < row.starts_on < end})]


@audit.refusals("video.prices_recorded", target_type="video_price")
def set_prices(
    actor, *, values: dict, version: int | None, request=None
) -> tuple[VideoPrice | None, list[VideoPrice], list[str]]:
    with _changing_lists(actor) as actor:
        rows = list(VideoPrice.objects.for_user(actor, COSTS))
        _check_version(version, _newest(rows))
        _check_day(values["starts_on"])
        costs = list(VideoRate.objects.for_user(actor, COSTS))
        if in_force(costs, values["starts_on"]) is None:
            raise Conflict("No cost list counts on this day. Record what the service costs first.", "no_cost_list")
        row = VideoPrice(version=version + 1, created_by=actor, **values)
        low = _without_margin(row, costs, _days_to_judge(row.starts_on, rows, costs))
        _check_reason(bool(low), values)
        _check_items(low, row.no_margin_items)
        _confirm(actor, request, RATES_PURPOSE)
        row.save()
        audit.record(
            "video.prices_recorded",
            actor=actor,
            target_type="video_price",
            target_id=row.pk,
            request=request,
            details={
                "version": row.version,
                "starts_on": row.starts_on.isoformat(),
                **_why(row),
                **({"no_margin_items": row.no_margin_items} if row.no_margin_items else {}),
            },
        )
        return _prices(actor)
