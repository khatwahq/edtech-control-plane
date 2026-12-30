"""Packages and a client's chosen package (design/phase-3.md §3.3, §3.4). **Record only**: nothing here signs, writes
or sends a features file, and nothing reaches a server. Signing (PR 3d's signer) and delivery (PR 3h) are not built;
a client's chosen package is what it is *meant* to have, never what its server runs.

Every write needs ``features.manage`` (dangerous, decision 32 B) and a **fresh step-up** (purpose ``features.manage``,
single use, spent only on a change that would happen), names the version it was made on (missing: 428
``version_required``; stale: 409 ``stale_version``) and is audited with flat details (ids, versions, key lists; never
a name, a description or a reason as text: only ``reason_given``). Choosing a client's package also needs a client
reader (``clients.view`` or ``clients.manage``) and a written reason (§3.3).

A set (a package's keys, or a client's custom set) is valid when every key is in the catalog (``features.catalog``),
is a released product feature (never a control switch: ``suspended_mode`` follows ``Client.status`` only, §3.5), has
its requirements in the set, and includes every core key; and the set is not empty. A set that becomes a client's is
also refused when it turns on a feature whose screens are not on there (``features.screens``); a package on its own is
about no client, and an edit of one reaches a client only through ``choose`` or ``reapply``.

The one setting here that does reach a server is the client's "Powered by Khatwa" switch (``set_powered_by``): the
signer writes it into the next file it signs. It needs ``features.sign`` and its step-up instead.

Lock order: the actor (step 1), the ``Client`` row, the ``Package`` row, the ``ChosenPackage`` row (step 2), the
session (step 3), the step-up, then the audit event.
"""

from __future__ import annotations

from datetime import timedelta
from typing import NamedTuple

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounts import services as accounts
from audit import services as audit
from fleet.models import CLIENT_READERS, Client
from rbac import services as rbac

from . import catalog, screens
from .exceptions import Conflict, Forbidden, Invalid, StaleVersion, VersionRequired
from .models import PERMISSION, SIGN, ChosenPackage, FeatureFile, Package, had_features

PURPOSE = "features.manage"  # the step-up purpose (accounts.services.STEP_UP_PURPOSES)
PACKAGE_FIELDS = ("name", "description", "features")


# --- the set rules ---------------------------------------------------------------------------------------------------


def check_set(features) -> list[str]:
    """The set in catalog order, or ``Invalid`` with the first rule it breaks."""
    if not isinstance(features, list) or not all(isinstance(key, str) for key in features):
        raise Invalid("Give the features as a list of catalog keys.", "invalid_features")
    known = catalog.by_key()
    if len(set(features)) != len(features):
        raise Invalid("A feature is named twice.", "duplicate_feature")
    if not features:
        raise Invalid("Choose at least one feature.", "no_features")
    unknown = [key for key in features if key not in known]
    if unknown:
        raise Invalid(f"Not in the feature catalog: {', '.join(sorted(unknown))}.", "unknown_feature")
    control = [key for key in features if known[key].control]
    if control:
        raise Invalid(
            f"{', '.join(control)} is a control switch: it follows the client's status, never a package.",
            "control_feature",
        )
    unreleased = [key for key in features if not known[key].released]
    if unreleased:
        raise Invalid(f"Not released yet: {', '.join(catalog.ordered(unreleased))}.", "unreleased_feature")
    have = set(features)
    missing = sorted({need for key in features for need in known[key].requires if need not in have})
    if missing:
        raise Invalid(f"Also needed by the features chosen: {', '.join(missing)}.", "missing_requirement")
    core = [feature.key for feature in catalog.FEATURES if feature.core and feature.key not in have]
    if core:
        raise Invalid(f"Every package includes the core features: {', '.join(core)}.", "core_missing")
    return catalog.ordered(features)


class Current(NamedTuple):
    features: list[str]
    package_id: object | None
    package_version: int | None
    left_out: list[str]  # what a suspension's file does not turn on (``screens.without``)


def current_features(client: Client) -> Current | None:
    """The product keys a suspend or un-suspend asks for, and the package (id and version) they came from: the client's
    newest signed file's set without ``suspended_mode`` (the latest intent: signed, delivered, confirmed or failed;
    never one a confirmed file superseded), else the chosen package's; None when the client has neither. The signer
    reads the same source again under its locks (``signer.intent_of``).

    A feature that needs screens is left out when no server of the client may hold it and the newest confirmed file does
    not have it (``models.had_features``): a suspension never turns it on, and never takes away what the client has.
    The set is then not the package's any more, so it names none (the file shows as a custom set)."""
    # guard: unscoped-ok: the client's newest file, read under its lock (system read for the request)
    files = FeatureFile.objects.filter(client=client).exclude(state=FeatureFile.State.SUPERSEDED)
    newest = files.order_by("-version").first()
    if newest is not None:
        keys = [key for key in newest.enabled if key != "suspended_mode"]
        if keys:
            return _current(client, keys, newest)
    # guard: unscoped-ok: the client's chosen package, read under the client's lock
    choice = ChosenPackage.objects.filter(client=client).first()
    if choice is not None and choice.features:
        return _current(client, list(choice.features), choice)
    return None


def still_left_out(client: Client, features: list[str]) -> list[str]:
    """What the client's chosen package has and ``features`` (an un-suspend's set) does not, because it needs screens:
    the un-suspend's notice names it, so that somebody asks for it."""
    # guard: unscoped-ok: the client's chosen package, read under the client's lock
    chosen = ChosenPackage.objects.filter(client=client).values_list("features", flat=True).first() or []
    kept = screens.without(chosen, features)
    return [key for key in chosen if key not in kept]


def _current(client: Client, keys: list[str], source: FeatureFile | ChosenPackage) -> Current:
    kept = screens.without(keys, had_features(client.pk))
    if left_out := [key for key in keys if key not in kept]:
        return Current(kept, None, None, left_out)
    return Current(kept, source.package_id, source.package_version, [])


# --- helpers ---------------------------------------------------------------------------------------------------------


def _session(request):
    return getattr(request, "staff_session", None)


def _require(permissions: dict, key: str) -> None:
    if key not in permissions:
        raise Forbidden(f"You need the {key} permission.", "permission_denied")


def _require_client_reader(permissions: dict) -> None:
    if not any(key in permissions for key in CLIENT_READERS):
        raise Forbidden("You need to be able to see clients to choose a client's package.", "client_reader_required")


def _check_version(seen: int | None, current: int) -> None:
    if seen is None:
        raise VersionRequired("Name the version this change was made on.", "version_required")
    if seen != current:
        raise StaleVersion()


def _step_up(actor, request) -> None:
    rbac.require_session(actor, request)
    accounts.require_step_up(_session(request), PURPOSE)


def _lock_package(package_id) -> Package | None:
    # guard: unscoped-ok: the package the caller named, locked (step 2); the caller holds features.manage
    return Package.objects.select_for_update(no_key=True).filter(pk=package_id).first()


def _name_taken(name: str, exclude=None) -> bool:
    # guard: unscoped-ok: a uniqueness check on a package name
    rows = Package.objects.filter(name__iexact=name)
    return rows.exclude(pk=exclude).exists() if exclude else rows.exists()


def _clean_name(name: str) -> str:
    name = (name or "").strip()
    if not name:
        raise ValidationError({"name": ["Give the package a name."]})
    return name


# --- packages --------------------------------------------------------------------------------------------------------


@audit.refusals("features.package_created", target_type="package")
def create_package(actor, *, name: str, description: str = "", features, request=None) -> Package:
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, PERMISSION)
        name = _clean_name(name)
        features = check_set(features)
        if _name_taken(name):
            raise Conflict("Another package has this name.", "name_taken")
        _step_up(actor, request)
        try:
            with transaction.atomic():
                package = Package.objects.create(  # guard: unscoped-ok: system write under the actor lock
                    name=name,
                    description=(description or "").strip(),
                    features=features,
                    created_by=actor,
                    updated_by=actor,
                )
        except IntegrityError:
            raise Conflict("Another package has this name.", "name_taken") from None
        audit.record(
            "features.package_created",
            actor=actor,
            target_type="package",
            target_id=package.pk,
            request=request,
            details={"version": package.version, "features": list(package.features)},
        )
    return package


@audit.refusals("features.package_changed", target_type="package", target_arg="package")
def edit_package(actor, package: Package, *, changes: dict, version: int | None, request=None) -> Package:
    """Changes a package's name, description or keys. Re-signs nobody (§3.4): the clients that chose an older version
    are listed on the package, and each is re-applied by hand."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, PERMISSION)
        package = _lock_package(package.pk)
        if package is None:
            raise Conflict("The package no longer exists.", "not_found")
        _check_version(version, package.version)
        if package.archived_at is not None:
            raise Conflict("An archived package cannot be edited: restore it first.", "archived")
        wanted = {}
        if "name" in changes:
            wanted["name"] = _clean_name(changes["name"])
        if "description" in changes:
            wanted["description"] = (changes["description"] or "").strip()
        if "features" in changes:
            wanted["features"] = check_set(changes["features"])
        fields = [name for name in PACKAGE_FIELDS if name in wanted and wanted[name] != getattr(package, name)]
        if not fields:
            raise ValidationError({"non_field_errors": ["Nothing to change."]})
        if "name" in fields and _name_taken(wanted["name"], exclude=package.pk):
            raise Conflict("Another package has this name.", "name_taken")
        _step_up(actor, request)
        before = list(package.features)
        for name in fields:
            setattr(package, name, wanted[name])
        package.version += 1
        package.updated_by = actor
        try:
            with transaction.atomic():
                package.save(update_fields=[*fields, "version", "updated_by", "updated_at"])
        except IntegrityError:
            raise Conflict("Another package has this name.", "name_taken") from None
        audit.record(
            "features.package_changed",
            actor=actor,
            target_type="package",
            target_id=package.pk,
            request=request,
            details={
                "version": package.version,
                "fields": fields,
                "features_before": before,
                "features_after": list(package.features),
            },
        )
    return package


def _set_archived(actor, package: Package, *, archived: bool, version: int | None, request=None) -> Package:
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, PERMISSION)
        package = _lock_package(package.pk)
        if package is None:
            raise Conflict("The package no longer exists.", "not_found")
        _check_version(version, package.version)
        if (package.archived_at is not None) == archived:
            raise Conflict(
                "The package is already archived." if archived else "The package is not archived.",
                "already_archived" if archived else "not_archived",
            )
        # guard: unscoped-ok: whether any client chose this package, under the package lock
        if archived and ChosenPackage.objects.filter(package=package).exists():
            raise Conflict(
                "Clients are meant to have this package: choose another one for them first.", "package_in_use"
            )
        _step_up(actor, request)
        package.archived_at = timezone.now() if archived else None
        package.version += 1
        package.updated_by = actor
        package.save(update_fields=["archived_at", "version", "updated_by", "updated_at"])
        if archived:
            audit.record(
                "features.package_archived",
                actor=actor,
                target_type="package",
                target_id=package.pk,
                request=request,
                details={"version": package.version},
            )
        else:
            audit.record(
                "features.package_restored",
                actor=actor,
                target_type="package",
                target_id=package.pk,
                request=request,
                details={"version": package.version},
            )
    return package


@audit.refusals("features.package_archived", target_type="package", target_arg="package")
def archive_package(actor, package: Package, *, version: int | None, request=None) -> Package:
    """Archives a package (never deleted, §3.4). A package that a client is meant to have cannot be archived (409
    ``package_in_use``): choose another package for those clients first."""
    return _set_archived(actor, package, archived=True, version=version, request=request)


@audit.refusals("features.package_restored", target_type="package", target_arg="package")
def restore_package(actor, package: Package, *, version: int | None, request=None) -> Package:
    return _set_archived(actor, package, archived=False, version=version, request=request)


# --- a client's chosen package ---------------------------------------------------------------------------------------


def _lock_client(client_id) -> Client:
    # guard: unscoped-ok: the client the caller found through for_user, locked (step 2)
    client = Client.objects.select_for_update(no_key=True).filter(pk=client_id).first()
    if client is None:
        raise Conflict("The client no longer exists.", "not_found")
    if client.status == Client.Status.ARCHIVED:
        raise Conflict("An archived client's package cannot change.", "archived")
    return client


def _lock_choice(client_id) -> ChosenPackage | None:
    # guard: unscoped-ok: the one row of the client locked above (step 2)
    return ChosenPackage.objects.select_for_update(no_key=True).filter(client_id=client_id).first()


def _clean_reason(reason: str) -> str:
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": ["Give a reason."]})
    return reason


def _record_choice(actor, client, choice: ChosenPackage, before: dict, *, reapplied: bool, request) -> None:
    audit.record(
        "features.client_package_set",
        actor=actor,
        target_type="client",
        target_id=client.pk,
        request=request,
        details={
            "package_id": str(choice.package_id) if choice.package_id else None,
            "package_version": choice.package_version,
            "custom": choice.package_id is None,
            "features": list(choice.features),
            "previous_package_id": before["package_id"],
            "previous_package_version": before["package_version"],
            "previous_features": before["features"],
            "reapplied": reapplied,
            "reason_given": True,
            "delivered": False,
        },
    )


def _before(choice: ChosenPackage | None) -> dict:
    if choice is None:
        return {"package_id": None, "package_version": None, "features": []}
    return {
        "package_id": str(choice.package_id) if choice.package_id else None,
        "package_version": choice.package_version,
        "features": list(choice.features),
    }


def _save_choice(actor, client, choice, *, package, features, reason) -> ChosenPackage:
    now = timezone.now()
    values = {
        "package": package,
        "package_version": package.version if package else None,
        "features": features,
        "reason": reason,
        "chosen_by": actor,
        "chosen_at": now,
    }
    if choice is None:
        try:
            with transaction.atomic():
                return ChosenPackage.objects.create(client=client, **values)  # guard: unscoped-ok: under the locks
        except IntegrityError:  # chosen by someone else since the read: their version is newer
            raise StaleVersion() from None
    for name, value in values.items():
        setattr(choice, name, value)
    choice.version += 1
    choice.save(update_fields=[*values, "version", "updated_at"])
    return choice


@audit.refusals("features.client_package_set", target_type="client", target_arg="client")
def choose(
    actor, client: Client, *, package_id=None, features=None, reason: str, version: int | None, request=None
) -> ChosenPackage:
    """Records the package (at its current version), or the custom set, that ``client`` is meant to have. Nothing is
    signed or delivered: the client's server is not changed."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, PERMISSION)
        _require_client_reader(permissions)
        if (package_id is None) == (features is None):
            raise Invalid("Choose a package or a custom set, not both.", "package_or_features")
        client = _lock_client(client.pk)
        package = None
        if package_id is not None:
            package = _lock_package(package_id)
            if package is None:
                raise Invalid("No such package.", "unknown_package")
            if package.archived_at is not None:
                raise Conflict("This package is archived.", "package_archived")
            features = check_set(list(package.features))  # the catalog may have changed since it was saved
        else:
            features = check_set(features)
        choice = _lock_choice(client.pk)
        _check_version(version, choice.version if choice else 0)
        reason = _clean_reason(reason)
        if choice is not None and (choice.package_id, choice.package_version, choice.features) == (
            package.pk if package else None,
            package.version if package else None,
            features,
        ):
            raise ValidationError({"non_field_errors": ["Nothing to change."]})
        screens.check(client, features)
        _step_up(actor, request)
        before = _before(choice)
        choice = _save_choice(actor, client, choice, package=package, features=features, reason=reason)
        _record_choice(actor, client, choice, before, reapplied=False, request=request)
    return choice


@audit.refusals("features.client_package_set", target_type="client", target_arg="client")
def reapply(actor, client: Client, *, reason: str, version: int | None, request=None) -> ChosenPackage:
    """Moves a client that chose an older version of its package to the package's current version (§3.4: one client
    at a time). Still record only."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, PERMISSION)
        _require_client_reader(permissions)
        client = _lock_client(client.pk)
        # guard: unscoped-ok: the one row of the client locked above, read for its package id
        seen = ChosenPackage.objects.filter(client_id=client.pk).values_list("package_id", flat=True).first()
        package = _lock_package(seen) if seen else None
        choice = _lock_choice(client.pk)
        _check_version(version, choice.version if choice else 0)
        if choice is None or choice.package_id is None or package is None or package.pk != choice.package_id:
            raise Conflict("This client has no package to re-apply.", "no_package")
        if package.archived_at is not None:
            raise Conflict("This package is archived.", "package_archived")
        if choice.package_version == package.version:
            raise Conflict("This client already has the package's current version.", "not_outdated")
        reason = _clean_reason(reason)
        features = check_set(list(package.features))
        screens.check(client, features)
        _step_up(actor, request)
        before = _before(choice)
        choice = _save_choice(actor, client, choice, package=package, features=features, reason=reason)
        _record_choice(actor, client, choice, before, reapplied=True, request=request)
    return choice


# --- the platform's screens (features.screens), for monitoring --------------------------------------------------------


def register_screens_reader(reader: screens.Reader) -> None:
    """Who answers which screens a client's servers report on (``monitoring``, at startup: this app may not read it)."""
    screens.register_reader(reader)


# --- the "Powered by Khatwa" switch ---------------------------------------------------------------------------


@audit.refusals("features.powered_by_set", target_type="client", target_arg="client")
def set_powered_by(actor, client: Client, *, shown: bool, reason: str, version: int | None, request=None) -> Client:
    """Whether ``client``'s platform shows "Powered by Khatwa". It is part of the features file, so it needs
    ``features.sign`` (not ``features.manage``: the next file the signer writes, a renewal included, carries it without
    another approval), a client reader, the client's version, a written reason and a fresh step-up (purpose
    ``features.sign``). Signs and sends nothing by itself."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, SIGN)
        _require_client_reader(permissions)
        client = _lock_client(client.pk)
        _check_version(version, client.version)
        reason = _clean_reason(reason)
        if client.powered_by_khatwa == shown:
            raise ValidationError({"non_field_errors": ["Nothing to change."]})
        rbac.require_session(actor, request)
        accounts.require_step_up(_session(request), SIGN)
        client.powered_by_khatwa = shown
        client.version += 1
        client.save(update_fields=["powered_by_khatwa", "version", "updated_at"])
        audit.record(
            "features.powered_by_set",
            actor=actor,
            target_type="client",
            target_id=client.pk,
            request=request,
            details={"powered_by_khatwa": shown, "reason_given": True},
        )
    return client


# --- reads -----------------------------------------------------------------------------------------------------------


def outdated(package: Package, user, reader: str | None):
    """The choices of ``package`` made on an older version of it, for the clients ``user`` may read with ``reader``
    (none without a client reader)."""
    if reader is None:
        return []
    clients = Client.objects.for_user(user, reader).values("pk")
    return list(
        ChosenPackage.objects.for_user(user, PERMISSION)
        .filter(package=package, package_version__lt=package.version, client__in=clients)
        .select_related("client")
        .order_by("client__name", "client_id")
    )


# --- what the deploy engine reads (PR 3f; design/phase-3.md §3.8 item 5, §5.1) -----------------------------------


def _semver(tag: str) -> tuple[int, int, int] | None:
    parts = tag[1:].split(".") if tag.startswith("v") else []
    return tuple(int(p) for p in parts) if len(parts) == 3 and all(p.isdigit() for p in parts) else None


def gating_keys(tag: str) -> list[str]:
    """The catalog keys a platform release ``tag`` gates (a ``gated_since`` at or before it): deploying such a release
    needs a valid features file on the server. From the panel's copy of the catalog (updated by a PR until P10)."""
    target = _semver(tag)
    if target is None:
        return []
    return [f.key for f in catalog.FEATURES if f.gated_since and (_semver(f.gated_since) or target) <= target]


def confirmed_file_ok(client_id, *, min_days: int) -> bool:
    """True when the client's newest **confirmed** features file has at least ``min_days`` days left (§5.1 step 2).
    Nothing confirms a file before PR 3h, so this is False for every client until then."""
    # guard: unscoped-ok: a system read of one client's newest confirmed file, for the deploy pre-check
    newest = FeatureFile.objects.filter(client_id=client_id, state=FeatureFile.State.CONFIRMED).order_by("-version")
    expires = newest.values_list("expires_at", flat=True).first()
    return expires is not None and expires - timezone.now() >= timedelta(days=min_days)


# --- a client's chosen package, as the screens show it ---------------------------------------------------------------


def is_outdated(choice: ChosenPackage) -> bool:
    """The client is on an older version of its package."""
    return choice.package is not None and choice.package_version < choice.package.version


def matches_package(choice: ChosenPackage) -> bool:
    """The chosen set is exactly the package's current set."""
    package = choice.package
    return (
        package is not None
        and choice.package_version == package.version
        and sorted(choice.features) == sorted(package.features)
    )


def chosen_packages(user, client_ids) -> dict:
    """``{client id: {...}}`` for the clients list: the package each client is meant to have (``package`` null and
    ``custom`` true for a custom set). In one read for any number of clients; the caller holds ``features.manage`` and
    a client reader, as on ``/api/clients/<id>/package/``."""
    chosen = ChosenPackage.objects.for_user(user, PERMISSION).filter(client_id__in=client_ids)
    return {
        choice.client_id: {
            "package": {"id": str(choice.package_id), "name": choice.package.name} if choice.package_id else None,
            "custom": choice.package_id is None,
            "outdated": is_outdated(choice),
            "matches_package": matches_package(choice),
        }
        for choice in chosen.select_related("package")
    }
