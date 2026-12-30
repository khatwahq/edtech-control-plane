"""Which video library is whose, what the service costs us, and what each client pays. No server is called here.

**Who.** Reading needs ``video.view``; linking a library and setting a plan need ``video.manage`` and a step-up. The
cost list needs ``video.costs``, and an Owner with a step-up to change it. What a client pays (a markup or a package
price) is shown to a holder of ``video.costs``, and to a holder of ``video.manage``, who types it; the rule of the AI
service's plans (decision 57).

**The rules.** Nothing is deleted or overwritten. A plan or a cost list counts from its ``starts_on`` until the next
one's, and of one day's the highest version counts. It may start in the past (a correction) or up to a year ahead (an
agreed change). Every write names the version it was made on: the newest one read, 0 when there is none.

**Locks** (DEVELOPMENT.md, "Lock order"): the actor (step 1), the client (step 2b) or, for the cost list, its advisory
lock (step 2i), the session (step 3), and the audit event last."""

from __future__ import annotations

from collections.abc import Iterable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from core.periods import EARLIEST
from fleet.models import Client
from rbac import services as rbac

from .exceptions import Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .models import COSTS, MANAGE, VIEW, VideoLibrary, VideoPlan, VideoRate

CLIENT_PURPOSE = "video.client"
RATES_PURPOSE = "video.rates"
RATES_LOCK = 734_611  # pg advisory lock: one new cost list at a time (the table may hold no row to lock)
AHEAD = timedelta(days=366)


def enabled() -> bool:
    return settings.VIDEO_BILLING_ENABLED


def may_see_prices(user) -> bool:
    return bool({COSTS, MANAGE} & set(rbac.effective_permissions(user)))


def _require(permissions, key: str) -> None:
    if key not in permissions:
        raise Forbidden("You do not have permission to do this.", "permission_denied")


def _require_owner(user, permissions) -> None:
    _require(permissions, COSTS)
    if not rbac.is_owner(user):
        raise Forbidden("Only an Owner can change the cost list.", "owner_required")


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


@audit.refusals("video.rates_recorded", target_type="video_rate")
def may_change_rates(actor, *, request=None) -> None:
    _require_owner(actor, rbac.effective_permissions(actor))


def in_force(rows: Iterable, day: date):
    """Of plans or cost lists the one that counts on ``day``, or None."""
    begun = [row for row in rows if row.starts_on <= day]
    return max(begun, key=lambda row: (row.starts_on, row.version), default=None)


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


# --- a client's library and plan ------------------------------------------------------------------------------------


@contextmanager
def _changing(actor, client_id):
    """One change of one client: yields the actor and the client under their locks. The caller makes its own checks,
    then ``_confirm``, then the change."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, MANAGE)
        # guard: unscoped-ok: the client the caller named; video.manage is scope all, checked above
        client = Client.objects.select_for_update(no_key=True).filter(pk=client_id).first()
        if client is None:
            raise NotFound("This client does not exist.", "not_found")
        yield actor, client


def _confirm(actor, request, purpose: str) -> None:
    rbac.require_session(actor, request)
    accounts.require_step_up(getattr(request, "staff_session", None), purpose)


def _writable(client: Client) -> None:
    if client.status == Client.Status.ARCHIVED:
        raise Conflict("This client is archived.", "client_archived")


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
        _confirm(actor, request, CLIENT_PURPOSE)
        try:
            with transaction.atomic():
                row = VideoLibrary.objects.create(
                    client=client, version=before.library_version + 1, library_uuid=library_id, linked_by=actor
                )
        except IntegrityError as exc:
            if getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None) != "video_library_one_client":
                raise
            raise Conflict("This library is another client's.", "library_taken") from None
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
        _confirm(actor, request, CLIENT_PURPOSE)
        row.unlinked_at, row.unlinked_by = timezone.now(), actor
        row.save(update_fields=sorted(VideoLibrary.UNLINKING))
        _record(
            "video.library_unlinked", actor, request, client, library_ref=str(row.library_uuid), version=row.version
        )
        return _detail(actor, MANAGE, client)


@audit.refusals("video.plan_recorded", target_type="client")
def set_plan(actor, client_id, *, values: dict, version: int | None, request=None) -> Detail:
    """A new version of the client's plan. The client needs no library yet: a plan may be agreed first."""
    with _changing(actor, client_id) as (actor, client):
        _writable(client)
        before = _detail(actor, MANAGE, client)
        _check_version(version, _newest(before.plans))
        _check_day(values["starts_on"])
        _confirm(actor, request, CLIENT_PURPOSE)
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
        )
        return _detail(actor, MANAGE, client)


# --- the cost list --------------------------------------------------------------------------------------------------


@audit.refusals("video.rates_recorded", target_type="video_rate")
def set_rates(actor, *, values: dict, version: int | None, request=None) -> tuple[VideoRate | None, list[VideoRate]]:
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require_owner(actor, permissions)
        # guard: unscoped-ok: an advisory lock, no rows read
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [RATES_LOCK])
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
