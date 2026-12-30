"""Writes to onboardings (W-1: the wizard shell and the Brand step).

Every write runs in one transaction, in the global lock order (DEVELOPMENT.md, "Lock order"): the actor's account row
(``rbac.lock_actor``, permissions recomputed under it), then the ``Onboarding`` row (``FOR UPDATE``), then the actor's
session confirmed live, then the audit event, last. A write that changes the draft names the onboarding's ``version``
(missing: 428 ``version_required``; stale: 409 ``stale_version``, nothing changed).

Audit details: ids, the step name, field NAMES and the upload's role, suffix and size. Never a typed value or a file.

There is no network client, no GitHub call and no credential here: "Create brand request" is a switch that stays OFF
(``settings.ONBOARDING_BRAND_REQUEST``), with its reason shown, until the owner makes the token (see QUESTIONS).
"""

from __future__ import annotations

import io
import re
import zipfile

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from audit import services as audit
from core.querysets import ALL
from fleet.models import Client
from rbac import services as rbac

from . import brand_form, brand_rules
from .exceptions import Conflict, Forbidden, Invalid, NotFound, ProblemsFound, StaleVersion, VersionRequired
from .models import (
    BRAND_STEP,
    LIVE_STEPS,
    OPTIONAL_STEPS,
    STEP_KEYS,
    STEPS,
    AssetRole,
    BrandEdit,
    Onboarding,
    OnboardingAsset,
)
from .readiness import (
    progress_of,
    register_sealed,  # noqa: F401  (the same)
    step_keys,
    step_numbers,
)
from .readiness import register as register_check  # noqa: F401  (for the apps that answer a wizard step)

KEY = "clients.onboard"  # every route of the wizard, and the Today section, needs it at the ``all`` scope

STEP = BRAND_STEP
# One request may carry at most this many bytes of image: the platform's cap (1.5 MB), held under the panel's proxy
# limit (``client_max_body_size 1m``) so an upload is refused here with a sentence, not by the proxy with a 413.
MAX_UPLOAD = 900_000
REQUEST_OFF_REASON = (
    "Needs the owner's GitHub token to open the platform request. It stays off until the owner has made it."
)
SUFFIX_ALIASES = {".jpeg": ".jpg"}
ROLES = tuple(role.value for role in AssetRole)


def brand_request_enabled() -> bool:
    return bool(getattr(settings, "ONBOARDING_BRAND_REQUEST", False))


def _require(permissions: dict) -> None:
    if "clients.onboard" not in permissions:
        raise Forbidden("You need the clients.onboard permission to use the onboarding wizard.", "permission_denied")


def _check_version(seen: int | None, current: int) -> None:
    if seen is None:
        raise VersionRequired("Name the version this change was made on.", "version_required")
    if seen != current:
        raise StaleVersion()


def _record(action: str, request, actor, onboarding_id, details: dict | None = None) -> None:
    audit.record(
        action, actor=actor, target_type="onboarding", target_id=onboarding_id, request=request, details=details
    )


def _lock(pk) -> Onboarding:
    # guard: unscoped-ok: the actor's clients.onboard was checked under the account lock just before
    row = Onboarding.objects.select_for_update().select_related("client").filter(pk=pk).first()
    if row is None:
        raise NotFound("This onboarding does not exist.", "not_found")
    return row


def plain_reason(reason: str) -> str:
    """The platform's refusal reason (``brand_rules.asset_problem``) in words for the person."""
    if reason.startswith("larger than"):
        return "This file is too big. Logos and icons must be small."
    if reason.startswith("not a ") and reason.endswith(" file"):
        return "The file's content does not match its type. Export it again from your design tool."
    if "UTF-8" in reason or "well-formed" in reason or reason == "not an SVG":
        return "This is not a valid SVG image. Export it again, or use a PNG."
    return (
        "This SVG contains something that is not allowed (scripts, links to other sites or embedded data). "
        "Export a plain SVG, or use a PNG."
    )


def start(actor, client_id, *, request=None) -> Onboarding:
    """One wizard per client: a second start for the same client is 409 ``already_started``."""
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        # guard: unscoped-ok: clients.onboard decides which client may be onboarded, held under the account lock
        client = Client.objects.filter(pk=client_id, kind=Client.Kind.CUSTOMER).exclude(status="archived").first()
        if client is None:
            raise NotFound("This client does not exist or cannot be onboarded.", "client_not_found")
        rbac.require_session(actor, request)
        try:
            with transaction.atomic():
                row = Onboarding.objects.create(client=client, created_by=actor, brand=_initial(client))
        except IntegrityError:
            raise Conflict("This client already has an onboarding in progress.", "already_started") from None
        _record("onboarding.started", request, actor, row.pk, {"client_id": str(client.pk)})
    return row


def _initial(client: Client) -> dict:
    values = brand_form.defaults()
    values["name_primary"] = client.name[:40]
    return values


def files_of(onboarding: Onboarding) -> tuple[dict[str, str], dict[str, str | None], dict[str, OnboardingAsset]]:
    """role -> file name, role -> why the stored file is refused (None = fine), role -> row."""
    names, refused, rows = {}, {}, {}
    # guard: unscoped-ok: the assets of an onboarding the caller was already allowed to read
    for asset in OnboardingAsset.objects.filter(onboarding=onboarding):
        rows[asset.role] = asset
        names[asset.role] = brand_form.asset_name(asset.role, asset.suffix)
        refused[asset.role] = brand_rules.asset_problem(bytes(asset.content), asset.suffix)
    return names, refused, rows


def problems_of(onboarding: Onboarding) -> dict[str, list[str]]:
    names, refused, _ = files_of(onboarding)
    return brand_form.problems(onboarding.client.slug, onboarding.brand, names, refused)


def leave_at(actor, onboarding: Onboarding, step, *, version: int | None, request=None) -> Onboarding:
    """Keeps the step the person is on, for the next visit. It says nothing about what is done. The step already kept:
    nothing is written."""
    if not isinstance(step, str) or step not in step_keys():
        raise Invalid("Choose one of the wizard's steps.", "unknown_step")
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        row = _lock(onboarding.pk)
        _check_version(version, row.version)
        rbac.require_session(actor, request)
        if row.current_step != step:
            row.current_step = step
            row.version += 1
            row.save(update_fields=["current_step", "version", "updated_at"])
            _record("onboarding.step_kept", request, actor, row.pk, {"step": step})
    return row


def save_brand(actor, onboarding: Onboarding, values: dict, *, version: int | None, request=None) -> Onboarding:
    """Saves the typed values (any of the form's fields). The draft may be incomplete: problems are returned by
    ``problems_of``, and only "Finish" refuses them. Editing a finished step opens it again."""
    unknown = sorted(set(values) - set(brand_form.FIELDS))
    if unknown:
        raise Invalid("Some fields are not part of this form.", "unknown_field")
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        row = _lock(onboarding.pk)
        _check_version(version, row.version)
        rbac.require_session(actor, request)
        current = brand_form.clean(row.brand)
        merged = {**current, **{name: str(value) for name, value in values.items()}}
        changed = sorted(name for name in merged if merged[name] != current[name])
        row.brand = brand_form.clean(merged)
        row.brand_done_at = None
        row.current_step = STEP
        row.version += 1
        row.save(update_fields=["brand", "brand_done_at", "current_step", "version", "updated_at"])
        found = sorted(problems_of(row))
        _record(
            "onboarding.brand_saved", request, actor, row.pk, {"step": STEP, "fields": changed, "problem_fields": found}
        )
    return row


def finish_brand(actor, onboarding: Onboarding, *, version: int | None, request=None) -> Onboarding:
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        row = _lock(onboarding.pk)
        _check_version(version, row.version)
        found = problems_of(row)
        if found:
            raise ProblemsFound(found)
        rbac.require_session(actor, request)
        row.brand_done_at = timezone.now()
        row.version += 1
        row.save(update_fields=["brand_done_at", "version", "updated_at"])
        _record("onboarding.brand_completed", request, actor, row.pk, {"step": STEP})
    return row


def upload(
    actor, onboarding: Onboarding, role: str, filename: str, data: bytes, *, version: int | None, request=None
) -> OnboardingAsset:
    """Refuses a file at upload time, as the platform would refuse it later (``brand_rules``)."""
    if role not in ROLES:
        raise NotFound("Unknown file kind.", "not_found")
    suffix = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    suffix = SUFFIX_ALIASES.get(suffix, suffix)
    if suffix not in brand_rules.ALLOWED_SUFFIXES:
        raise Invalid("Use a PNG, JPG, WebP, ICO or SVG file.", "asset_type")
    if not data:
        raise Invalid("This file is empty.", "asset_empty")
    if len(data) > MAX_UPLOAD or (suffix == ".svg" and len(data) > brand_rules.MAX_SVG_BYTES):
        raise Invalid("This file is too big. Logos and icons must be small.", "asset_too_big")
    reason = brand_rules.asset_problem(data, suffix)
    if reason:
        raise Invalid(plain_reason(reason), "asset_refused")
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        row = _lock(onboarding.pk)
        _check_version(version, row.version)
        rbac.require_session(actor, request)
        # guard: unscoped-ok: the actor's clients.onboard was checked under the account lock just before
        OnboardingAsset.objects.filter(onboarding=row, role=role).delete()
        asset = OnboardingAsset.objects.create(onboarding=row, role=role, suffix=suffix, content=data, size=len(data))
        row.brand_done_at = None
        row.current_step = STEP
        row.version += 1
        row.save(update_fields=["brand_done_at", "current_step", "version", "updated_at"])
        _record(
            "onboarding.asset_uploaded",
            request,
            actor,
            row.pk,
            {"step": STEP, "role": role, "suffix": suffix.lstrip("."), "size": len(data)},
        )
    return asset


def remove_asset(actor, onboarding: Onboarding, role: str, *, version: int | None, request=None) -> None:
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        row = _lock(onboarding.pk)
        _check_version(version, row.version)
        rbac.require_session(actor, request)
        # guard: unscoped-ok: the actor's clients.onboard was checked under the account lock just before
        removed, _ = OnboardingAsset.objects.filter(onboarding=row, role=role).delete()
        if not removed:
            raise NotFound("There is no such file.", "not_found")
        row.brand_done_at = None
        row.current_step = STEP
        row.version += 1
        row.save(update_fields=["brand_done_at", "current_step", "version", "updated_at"])
        _record("onboarding.asset_removed", request, actor, row.pk, {"step": STEP, "role": role})


def brand_files(onboarding: Onboarding) -> tuple[dict, dict[str, bytes]]:
    """The brand.json and the files, laid out as ``scripts/new_client.py --from <dir>`` expects. 400 while a problem
    stands."""
    found = problems_of(onboarding)
    if found:
        raise ProblemsFound(found)
    names, _, rows = files_of(onboarding)
    brand = brand_form.build(onboarding.client.slug, onboarding.brand, names)
    files: dict[str, bytes] = {}
    for role, asset in rows.items():
        name = names[role]
        if role == AssetRole.FAVICON:
            files[f"public/dashboard/{name}"] = bytes(asset.content)
        files[f"public/student/{name}"] = bytes(asset.content)
    return brand, files


def export_zip(actor, onboarding: Onboarding, *, request=None) -> bytes:
    import json

    brand, files = brand_files(onboarding)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("brand.json", json.dumps(brand, ensure_ascii=False, indent=2) + "\n")
        for path in sorted(files):
            archive.writestr(path, files[path])
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        _record("onboarding.brand_downloaded", request, actor, onboarding.pk, {"step": STEP})
    return buffer.getvalue()


# --- for the other apps ---------------------------------------------------------------------------------------------


def player_colour(client_id) -> str | None:
    """The client's main brand colour, as a shade a video player can show (``brand_form.on_dark_bar``): from the last
    merged brand edit, else from the wizard's finished Brand step. None: the panel holds no finished brand (a client
    whose brand is code on the platform). The caller has checked its own right to the client; a colour is on the
    client's public site."""
    # guard: unscoped-ok: one public colour of a client the caller may already read
    brand = BrandEdit.objects.filter(client_id=client_id, state=BrandEdit.State.MERGED).order_by("-finished_at")
    draft = brand.values_list("brand", flat=True).first()
    if not draft:
        # guard: unscoped-ok: the same colour, from the wizard
        done = Onboarding.objects.filter(client_id=client_id, brand_done_at__isnull=False)
        draft = done.values_list("brand", flat=True).first()
    colour = brand_form.clean(draft)["color_primary"] if draft else ""
    return brand_form.on_dark_bar(colour) if re.fullmatch(r"#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})", colour) else None


# --- reading: the wizard's steps and the list's rows ---------------------------------------------------------------


def _needed(progress: dict) -> dict:
    """The progress of the steps a client cannot skip."""
    return {key: done for key, done in progress.items() if key not in OPTIONAL_STEPS}


def resume_step(row: Onboarding, progress: dict) -> str | None:
    """The step to open: where the person left, unless it is done meanwhile; then the first step not done. A step nobody
    checked, or that this person may not know about, is not called open, nor is an optional one. A saved step that the
    wizard does not have now (not in ``progress``) counts as none. None: nothing known is left to do."""
    if row.current_step in progress and progress[row.current_step] is not True:
        return row.current_step
    return next((key for key, done in _needed(progress).items() if done is False), None)


def steps_of(row: Onboarding, progress: dict) -> list[dict]:
    """The steps the wizard has now. ``state``: done (its check says ``ok`` now), current (``resume_step``) or next.
    ``checked`` false: whether it is done is not known (no check yet, or not for this person), so "next" is not "not
    done". ``number``: its place among the ``steps_total`` of ``summary_of``. ``optional``: it may be skipped, has no
    number, and is in neither number of ``summary_of``."""
    current = resume_step(row, progress)
    numbers = step_numbers(progress)
    out = []
    for key, title, hint, link in STEPS:
        if key not in progress:
            continue
        state = "done" if progress[key] is True else "current" if key == current else "next"
        out.append(
            {
                "key": key,
                "title": title,
                "hint": hint,
                "live": key in LIVE_STEPS,
                "state": state,
                "checked": progress[key] is not None,
                "link": link,
                "number": numbers.get(key),
                "optional": key in OPTIONAL_STEPS,
            }
        )
    return out


def summary_of(row: Onboarding, progress: dict) -> dict:
    needed = _needed(progress)
    return {
        "id": str(row.pk),
        "client": {"id": str(row.client_id), "name": row.client.name, "slug": row.client.slug},
        "brand_done": bool(row.brand_done_at),
        "steps_done": sum(1 for done in needed.values() if done is True),
        "steps_total": len(needed),
        "resume_step": resume_step(row, progress),
        "updated_at": row.updated_at,
        "created_at": row.created_at,
    }


def today_onboardings(user, held, limit: int) -> dict | None:
    """The "Today" page's onboarding section (``GET /api/today/``): the onboardings in progress, the latest saved
    first, each with the step the wizard is on; ``None`` without ``clients.onboard`` (at the ``all`` scope, as the
    wizard's own routes ask). The number of queries does not depend on the number of rows."""
    if held.get(KEY) != ALL:
        return None
    rows = Onboarding.objects.for_user(user, KEY).order_by("-updated_at", "id")
    page = list(rows.select_related("client")[:limit])
    progress = progress_of(user, page, held)
    titles = {key: title for key, title, *_ in STEPS}
    results = []
    for row in page:
        done = progress[row.pk]
        # nothing known is left: the first step nobody could check, else the last one
        unknown = (key for key, known in _needed(done).items() if known is None)
        current = resume_step(row, done) or next(unknown, STEP_KEYS[-1])
        results.append({**summary_of(row, done), "current_step": titles[current]})
    return {"count": rows.count(), "results": results, "can_act": True}


# --- W-2, a client's brand edit: what the bot's task (releases.tasks.brand_edit_tick) calls --------------------------


def brand_edit_enabled() -> bool:
    """Whether brand edits are switched on (``CLIENT_BRAND_EDIT``). Off: nothing is asked of GitHub."""
    from . import brand_edits

    return brand_edits.enabled()


def brand_edit_tick(repo) -> None:
    """One run of the brand-edit bot (onboarding.brand_edits.tick) with the platform repository's client."""
    from . import brand_edits

    brand_edits.tick(repo)
