"""W-2: editing an EXISTING client's brand (owner 16 Dec 17:11), the person's side and the bot's.

The person (``clients.brand.edit``, no role default, scope all) asks for an edit, gets the Brand form prefilled from
the client's CURRENT brand on the platform's main, changes what they need, sees the before/after preview and
confirms with a fresh step-up. Then the bot, here in ``tick``:

1. reads the client's folder at main's tip (``read_base``: the sha is recorded; a hand-made folder is refused);
2. on confirm, pushes ONE commit (rule 6) on a new branch ``panel/brand-<slug>-<n>`` of the platform repository itself
   and opens the pull request (``push``);
3. follows it (``follow``): trusts the guard's status ``client-onboard-guard/head`` only when its creator is
   ``github-actions[bot]`` (MUST a), its state is success and its description is the EDIT one for THIS pull request
   (MUST b) and its base sha12 is main's CURRENT tip, read right before merging (MUST c); every other check green; the
   PR's files all in the folder and exactly one commit (platform 17:10, 6). A stale base rebuilds the same commit on
   the new tip, on branch n+1 (never a force push), at most ``MAX_REBUILDS`` times. Merged with ``sha`` = the head the
   status is on, squash or merge (never rebase).
4. Anything else stops the edit: it waits for a person (the PR stays open) with the reason in plain words. Nothing
   retries forever: every wait has a deadline.

The bot gets its GitHub client from the caller (``repo``: releases.tasks hands it ``releases.github.PlatformRepo``,
the project's one GitHub client). This module has no network code and holds no credential; with
``CLIENT_BRAND_EDIT`` off nothing is asked of GitHub at all.

Audit: the request, the base read, each save (field NAMES), each upload (role, suffix, size), the preview, the confirm
(the actor), the push (branch, commit, base), the PR number, every status seen, the merge sha, a rebuild, any refusal
with its reason code. Never a brand value or a file.

Lock order (DEVELOPMENT.md): the actor's account (``rbac.lock_actor``), the edit row, the actor's session, the step-up
(last of the person's checks), then the audit event. The bot never holds a row lock while it talks to GitHub: it
claims the row (``busy_until``) and writes back only if the row is still where it left it.
"""

from __future__ import annotations

import base64
import logging
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Max, Q
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from core.security import constant_time_equals
from fleet.models import Client
from rbac import services as rbac

from . import brand_edit, brand_form, brand_rules
from .exceptions import Conflict, Forbidden, Invalid, NotFound, ProblemsFound, StaleVersion, VersionRequired
from .models import AssetRole, BrandEdit, BrandEditAsset

logger = logging.getLogger(__name__)

KEY = "clients.brand.edit"
PURPOSE = "clients.brand_edit"
SYSTEM = audit.SYSTEM
TICK_TASK = "releases.tasks.brand_edit_tick"
ROLES = tuple(role.value for role in AssetRole)
SUFFIX_ALIASES = {".jpeg": ".jpg"}
MAX_UPLOAD = 900_000  # as W-1 (services.MAX_UPLOAD): under the proxy's 1 MB
MAX_REBUILDS = 2
READ_DEADLINE = timedelta(minutes=10)
CLAIM = timedelta(minutes=5)
OFF_REASON = (
    "Editing a client's brand from the panel is not switched on yet. It needs the owner's GitHub setup for the "
    "panel's bot."
)
State = BrandEdit.State

# reason code -> the sentence the person reads (the client page and the edit page show it; no brand value in it)
REASONS = {
    "read_failed": "The panel could not read the client's brand from the platform. Try again later.",
    "push_failed": "The panel could not send the change to the platform. Nothing was merged.",
    "push_interrupted": "Sending the change to the platform was interrupted. Check the platform, then start again.",
    "branch_exists": "The platform already has a branch with this edit's name. Nothing was pushed.",
    "guard_refused": "The platform's guard refused this change. See the pull request for its reasons.",
    "guard_not_enforced": "The platform's guard did not check this change as a brand edit. A person must look.",
    "check_failed": "One of the platform's checks failed. A person must look at the pull request.",
    "timed_out": "The platform's checks did not finish in time. A person must look at the pull request.",
    "pr_changed": "Someone changed the pull request after the panel opened it, so the panel did not merge it.",
    "pr_closed": "The pull request was closed on the platform. Nothing was merged.",
    "files_unexpected": "The pull request holds other files than the panel sent, so the panel did not merge it.",
    "commits_unexpected": "The pull request is not exactly one commit, so the panel did not merge it.",
    "merge_refused": "The platform refused the merge (it changed meanwhile). A person must look at the pull request.",
    "no_merge_method": "The platform allows neither a squash nor a merge commit. A person must merge it.",
    "base_moved": "The client's brand changed on the platform meanwhile. Start a new edit from the current brand.",
    "too_many_rebuilds": "The platform's main kept moving while the checks ran. A person must merge it.",
    "rebuild_failed": "Rebuilding the change on the new main failed. A person must look at the pull request.",
    "error": "Something went wrong while talking to the platform. A person must look.",
}


def enabled() -> bool:
    return bool(getattr(settings, "CLIENT_BRAND_EDIT", False))


def _require(permissions: dict) -> None:
    if KEY not in permissions:
        raise Forbidden("You need the clients.brand.edit permission to edit a client's brand.", "permission_denied")


def _check_version(seen: int | None, current: int) -> None:
    if seen is None:
        raise VersionRequired("Name the version this change was made on.", "version_required")
    if seen != current:
        raise StaleVersion()


def _record(action: str, request, actor, edit_id, details: dict | None = None, *, outcome=audit.SUCCESS) -> None:
    audit.record(
        action,
        actor=actor,
        target_type="brand_edit",
        target_id=edit_id,
        request=request,
        details=details,
        outcome=outcome,
    )


def _lock(pk) -> BrandEdit:
    # guard: unscoped-ok: the actor's clients.brand.edit was checked under the account lock just before
    row = BrandEdit.objects.select_for_update().select_related("client").filter(pk=pk).first()
    if row is None:
        raise NotFound("This brand edit does not exist.", "not_found")
    return row


def _require_state(row: BrandEdit, *states) -> None:
    if row.state not in states:
        raise Conflict("This brand edit can no longer be changed.", "not_editable")


def _kick() -> None:
    """Asks the bot to run now (by name: onboarding never imports the GitHub side); beat runs it every minute too."""
    from celery import current_app

    try:
        current_app.send_task(TICK_TASK)
    except Exception:  # the broker is down: the next beat run picks the edit up
        logger.warning("could not queue %s", TICK_TASK)


# --- the person's side -----------------------------------------------------------------------------------------------


def start(actor, client_id, *, request=None) -> BrandEdit:
    """Asks for an edit of the client's brand: the bot reads the current one. One edit in progress per client."""
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        if not enabled():
            raise Conflict(OFF_REASON, "brand_edit_off")
        # guard: unscoped-ok: clients.brand.edit (scope all) decides which client's brand may be edited
        client = Client.objects.filter(pk=client_id, kind=Client.Kind.CUSTOMER).exclude(status="archived").first()
        if client is None:
            raise NotFound("This client does not exist or its brand cannot be edited.", "client_not_found")
        rbac.require_session(actor, request)
        # guard: unscoped-ok: the branch numbers this client's edits used (never reused: no force push)
        used = BrandEdit.objects.filter(client=client).aggregate(n=Max("attempt"))["n"] or 0
        try:
            with transaction.atomic():
                row = BrandEdit.objects.create(
                    client=client,
                    created_by=actor,
                    attempt=used,
                    wait_until=timezone.now() + READ_DEADLINE,
                )
        except IntegrityError:
            raise Conflict("This client's brand is already being edited.", "already_editing") from None
        _record("brand_edit.requested", request, actor, row.pk, {"client_id": str(client.pk)})
        transaction.on_commit(_kick)
    return row


def files_of(row: BrandEdit) -> dict[str, dict[str, BrandEditAsset]]:
    """side -> role -> picture."""
    out: dict[str, dict[str, BrandEditAsset]] = {"before": {}, "after": {}}
    # guard: unscoped-ok: the pictures of an edit the caller was already allowed to read
    for asset in BrandEditAsset.objects.filter(edit=row):
        out[asset.side][asset.role] = asset
    return out


def problems_of(row: BrandEdit) -> dict[str, list[str]]:
    """The form's problems, as W-1 shows them (the platform's checker, the header contrast), per field."""
    if row.state not in (State.DRAFT,):
        return {}
    pictures = files_of(row)
    names, refused = {}, {}
    for role in ROLES:
        asset = pictures["after"].get(role) or pictures["before"].get(role)
        if asset is not None:
            names[role] = brand_form.asset_name(role, asset.suffix)
            refused[role] = brand_rules.asset_problem(bytes(asset.content), asset.suffix)
        elif role in brand_edit.asset_paths(row.base.get("brand") or {}):
            names[role] = brand_edit.asset_paths(row.base["brand"])[role].lstrip("/")  # on the platform, not shown
            refused[role] = None
    return brand_form.problems(row.client.slug, row.brand, names, refused)


_LOCKED_KEYS = {
    "slug": ("slug_locked", "The client's short name (slug) cannot be changed here. Ask the owner."),
    "apiOrigin": ("api_origin_locked", "The address the client's apps call cannot be changed here. Ask the owner."),
    "api_origin": ("api_origin_locked", "The address the client's apps call cannot be changed here. Ask the owner."),
}


def save(actor, edit: BrandEdit, values: dict, *, version: int | None, request=None) -> BrandEdit:
    """Saves typed values. The slug and apiOrigin are not fields of the form: asking to change them is refused."""
    for name in values:
        if name in _LOCKED_KEYS:
            code, message = _LOCKED_KEYS[name]
            raise Invalid(message, code)
    unknown = sorted(set(values) - set(brand_form.FIELDS))
    if unknown:
        raise Invalid("Some fields are not part of this form.", "unknown_field")
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        row = _lock(edit.pk)
        _check_version(version, row.version)
        _require_state(row, State.DRAFT)
        rbac.require_session(actor, request)
        current = brand_form.clean(row.brand)
        merged = {**current, **{name: str(value) for name, value in values.items()}}
        changed = sorted(name for name in merged if merged[name] != current[name])
        row.brand = brand_form.clean(merged)
        row.version += 1
        row.previewed_version = None
        row.save(update_fields=["brand", "version", "previewed_version", "updated_at"])
        found = sorted(problems_of(row))
        _record("brand_edit.saved", request, actor, row.pk, {"fields": changed, "problem_fields": found})
    return row


def _suffix(filename: str) -> str:
    suffix = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return SUFFIX_ALIASES.get(suffix, suffix)


def upload(actor, edit: BrandEdit, role: str, filename: str, data: bytes, *, version: int | None, request=None):
    """A replacement picture, refused at upload time as the platform would refuse it (W-1's rules)."""
    from .services import plain_reason

    if role not in ROLES:
        raise NotFound("Unknown file kind.", "not_found")
    suffix = _suffix(filename)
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
        row = _lock(edit.pk)
        _check_version(version, row.version)
        _require_state(row, State.DRAFT)
        rbac.require_session(actor, request)
        # guard: unscoped-ok: the actor's clients.brand.edit was checked under the account lock just before
        BrandEditAsset.objects.filter(edit=row, side="after", role=role).delete()
        BrandEditAsset.objects.create(edit=row, side="after", role=role, suffix=suffix, content=data, size=len(data))
        row.version += 1
        row.previewed_version = None
        row.save(update_fields=["version", "previewed_version", "updated_at"])
        details = {"role": role, "suffix": suffix.lstrip("."), "size": len(data)}
        _record("brand_edit.asset_uploaded", request, actor, row.pk, details)
    return row


def revert_asset(actor, edit: BrandEdit, role: str, *, version: int | None, request=None) -> BrandEdit:
    """Drops a replacement: the client keeps its current picture."""
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        row = _lock(edit.pk)
        _check_version(version, row.version)
        _require_state(row, State.DRAFT)
        rbac.require_session(actor, request)
        # guard: unscoped-ok: the actor's clients.brand.edit was checked under the account lock just before
        removed, _ = BrandEditAsset.objects.filter(edit=row, side="after", role=role).delete()
        if not removed:
            raise NotFound("There is no replacement for this picture.", "not_found")
        row.version += 1
        row.previewed_version = None
        row.save(update_fields=["version", "previewed_version", "updated_at"])
        _record("brand_edit.asset_reverted", request, actor, row.pk, {"role": role})
    return row


def base_of(row: BrandEdit) -> brand_edit.Base:
    stored = row.base
    return brand_edit.Base(
        slug=row.client.slug,
        sha=row.base_sha,
        folder_tree=stored.get("folder_tree", ""),
        files={rel: (mode, sha) for rel, (mode, sha) in stored.get("files", {}).items()},
        texts={name: base64.b64decode(text) for name, text in stored.get("texts", {}).items()},
    )


def plan_of(row: BrandEdit) -> brand_edit.Plan:
    """The folder's changes of this edit; ``brand_edit.Refused`` for what the guard is known to refuse."""
    uploads = {role: (asset.suffix, bytes(asset.content)) for role, asset in files_of(row)["after"].items()}
    return brand_edit.plan(base_of(row), row.before, row.brand, uploads)


def _refused_early(exc: brand_edit.Refused) -> Invalid:
    return Invalid(exc.message, exc.code)


def _plan_or_refusal(row: BrandEdit, request, actor, stage: str) -> brand_edit.Refused | None:
    """The early refusal of this edit, audited (the caller raises it after its transaction commits), or None."""
    try:
        plan_of(row)
    except brand_edit.Refused as exc:
        details = {"reason": exc.code, "stage": stage}
        _record("brand_edit.refused", request, actor, row.pk, details, outcome=audit.REFUSED)
        return exc
    return None


def preview(actor, edit: BrandEdit, *, version: int | None, request=None) -> brand_edit.Plan:
    """The before/after: the person must see it, on the current version, before confirming. Refuses early (before
    any push) what the guard would refuse."""
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        row = _lock(edit.pk)
        _check_version(version, row.version)
        _require_state(row, State.DRAFT)
        found = problems_of(row)
        if found:
            raise ProblemsFound(found)
        refused = _plan_or_refusal(row, request, actor, "preview")
        if refused is not None:
            result = None
        else:
            result = plan_of(row)
            rbac.require_session(actor, request)
            row.previewed_version = row.version
            row.save(update_fields=["previewed_version", "updated_at"])
            details = {
                "fields": brand_edit.changed_fields(row.before, row.brand),
                "roles": sorted(files_of(row)["after"]),
                "files": len(result.changes),
            }
            _record("brand_edit.previewed", request, actor, row.pk, details)
    if refused is not None:  # raised once the refusal's audit event is committed
        raise _refused_early(refused)
    return result


def confirm(actor, edit: BrandEdit, *, version: int | None, request=None) -> BrandEdit:
    """Confirms the previewed edit: the bot sends it. ``clients.brand.edit`` and a fresh step-up, every time."""
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        if not enabled():
            raise Conflict(OFF_REASON, "brand_edit_off")
        row = _lock(edit.pk)
        _check_version(version, row.version)
        _require_state(row, State.DRAFT)
        if row.previewed_version != row.version:
            raise Conflict("Look at the before and after first, then confirm.", "preview_required")
        refused = _plan_or_refusal(row, request, actor, "confirm")
        if refused is None:
            result = plan_of(row)
            rbac.require_session(actor, request)
            accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)  # last
            _queue(actor, row, result, request)
    if refused is not None:  # raised once the refusal's audit event is committed
        raise _refused_early(refused)
    return row


def _queue(actor, row: BrandEdit, result: brand_edit.Plan, request) -> None:
    """The confirmed edit, queued for the bot (inside the confirm's transaction)."""
    row.state = State.QUEUED
    row.confirmed_by = actor
    row.confirmed_at = timezone.now()
    row.version += 1
    row.save(update_fields=["state", "confirmed_by", "confirmed_at", "version", "updated_at"])
    details = {"fields": brand_edit.changed_fields(row.before, row.brand), "files": len(result.changes)}
    _record("brand_edit.confirmed", request, actor, row.pk, details)
    transaction.on_commit(_kick)


def cancel(actor, edit: BrandEdit, *, version: int | None, request=None) -> BrandEdit:
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        row = _lock(edit.pk)
        _check_version(version, row.version)
        _require_state(row, State.READING, State.DRAFT)
        rbac.require_session(actor, request)
        row.state = State.CANCELLED
        row.finished_at = timezone.now()
        row.version += 1
        row.save(update_fields=["state", "finished_at", "version", "updated_at"])
        _record("brand_edit.cancelled", request, actor, row.pk)
    return row


# --- the bot's side --------------------------------------------------------------------------------------------------


def tick(repo) -> None:
    """One run of the bot over every edit in progress. ``repo``: the platform repository's GitHub client."""
    if not enabled():
        return
    # guard: unscoped-ok: the bot's sweep over the edits in progress (system, no user)
    ids = list(BrandEdit.objects.filter(state__in=BrandEdit.ACTIVE).values_list("pk", "state"))
    for pk, state in ids:
        if state == State.DRAFT:
            continue
        if not _claim(pk):
            continue
        try:
            if state == State.READING:
                read_base(repo, pk)
            elif state == State.QUEUED:
                push(repo, pk)
            elif state == State.PUSHING:
                _stop(pk, State.PUSHING, "push_interrupted")
            elif state == State.WAITING:
                follow(repo, pk)
        except Exception as exc:  # a GitHub client error carries a fixed code only; never its text
            logger.warning("brand edit %s: %s", pk, getattr(exc, "code", type(exc).__name__))
            _failed(pk, state)
        finally:
            _release(pk)


def _claim(pk) -> bool:
    now = timezone.now()
    free = Q(busy_until__isnull=True) | Q(busy_until__lt=now)
    # guard: unscoped-ok: the bot's claim on one edit (a conditional update)
    claimed = BrandEdit.objects.filter(free, pk=pk).update(busy_until=now + CLAIM)
    return bool(claimed)


def _release(pk) -> None:
    # guard: unscoped-ok: the bot's claim released
    BrandEdit.objects.filter(pk=pk).update(busy_until=None)


def _sys_lock(pk, state) -> BrandEdit | None:
    # guard: unscoped-ok: the bot's own row, locked to write back what it did, only if still in the state it left
    return BrandEdit.objects.select_for_update().select_related("client").filter(pk=pk, state=state).first()


def _stop(pk, state, code: str, *, refused: bool = False, details: dict | None = None) -> None:
    """The edit stops and waits for a person (or is refused before any push): the PR, if any, stays open."""
    with transaction.atomic(), audit.batch():
        row = _sys_lock(pk, state)
        if row is None:
            return
        row.state = State.REFUSED if refused else State.NEEDS_PERSON
        row.reason_code = code
        row.reason = REASONS.get(code, code)[:300]
        row.finished_at = timezone.now()
        row.version += 1
        row.save(update_fields=["state", "reason_code", "reason", "finished_at", "version", "updated_at"])
        details = {"reason": code, "stage": state, **(details or {})}
        _record("brand_edit.refused", None, SYSTEM, row.pk, details, outcome=audit.REFUSED)


def _failed(pk, state) -> None:
    """A GitHub error: a read or a wait goes on until its deadline; a push stops at once (never pushed twice)."""
    if state in (State.QUEUED, State.PUSHING):
        for where in (State.PUSHING, State.QUEUED):  # whichever it is in now
            _stop(pk, where, "push_failed")
        return
    # guard: unscoped-ok: the bot's read of its own row's deadline
    row = BrandEdit.objects.filter(pk=pk, state=state).values("wait_until").first()
    if row and row["wait_until"] and row["wait_until"] <= timezone.now():
        _stop(pk, state, "read_failed" if state == State.READING else "timed_out")


def read_base(repo, pk) -> None:
    """Reads the client's folder at main's tip; the edit opens prefilled from it, or is refused (hand-made folder)."""
    # guard: unscoped-ok: the bot's read of its own row
    row = BrandEdit.objects.select_related("client").get(pk=pk)
    slug = row.client.slug
    tip = repo.main_tip()
    folder_tree, files = repo.folder(tip, slug)
    texts = {}
    for name in ("brand.json", "brand.ts", "build.json", "landing.json"):
        if name in files:
            texts[name] = repo.blob(files[name][1])
    base = brand_edit.Base(slug, tip, folder_tree or "", files, texts)
    pictures: dict[str, tuple[str, bytes]] = {}
    try:
        if folder_tree is None:
            raise brand_edit.Refused("no_folder", "The platform has no folder for this client. Ask the owner.")
        brand_edit.check_base(base)
        brand = base.brand()
        for role, path in brand_edit.asset_paths(brand).items():
            rel = f"public/student{path}"
            suffix = "." + path.rsplit(".", 1)[-1].lower() if "." in path else ""
            if rel in files and suffix in brand_rules.ALLOWED_SUFFIXES:
                data = repo.blob(files[rel][1])
                if len(data) <= brand_edit.MAX_ASSET:
                    pictures[role] = (suffix, data)
    except brand_edit.Refused as exc:
        with transaction.atomic(), audit.batch():
            row = _sys_lock(pk, State.READING)
            if row is None:
                return
            row.state, row.reason_code, row.reason = State.REFUSED, exc.code, exc.message[:300]
            row.base_sha, row.finished_at = tip, timezone.now()
            row.version += 1
            row.save(
                update_fields=["state", "reason_code", "reason", "base_sha", "finished_at", "version", "updated_at"]
            )
            details = {"reason": exc.code, "stage": "reading"}
            _record("brand_edit.refused", None, SYSTEM, row.pk, details, outcome=audit.REFUSED)
        return
    with transaction.atomic(), audit.batch():
        row = _sys_lock(pk, State.READING)
        if row is None:
            return
        row.base_sha = tip
        row.base = {
            "folder_tree": folder_tree,
            "files": {rel: list(meta) for rel, meta in files.items()},
            "texts": {name: base64.b64encode(data).decode("ascii") for name, data in texts.items()},
            "brand": brand,
        }
        row.before = brand_edit.draft_of(brand)
        row.brand = dict(row.before)
        row.state = State.DRAFT
        row.wait_until = None
        row.version += 1
        row.save(update_fields=["base_sha", "base", "before", "brand", "state", "wait_until", "version", "updated_at"])
        # guard: unscoped-ok: the bot's own row's pictures
        BrandEditAsset.objects.filter(edit=row, side="before").delete()
        for role, (suffix, data) in pictures.items():
            BrandEditAsset.objects.create(
                edit=row, side="before", role=role, suffix=suffix, content=data, size=len(data)
            )
        _record("brand_edit.base_read", None, SYSTEM, row.pk, {"base": tip, "roles": sorted(pictures)})


def _message(slug: str, fields: list[str]) -> str:
    return (
        f"brand({slug}): edit from the panel\n\n"
        f"Changed: {', '.join(fields) or 'pictures only'}.\n"
        "Written by the control panel's brand edit (W-2), confirmed by a holder of clients.brand.edit with a step-up."
    )


def _open(repo, row: BrandEdit, entries: dict[str, str | None], parent: str, n: int, made: dict | None = None) -> dict:
    """ONE commit on ``parent`` with ``entries`` (full path -> blob sha, None removes it), its own new branch, and the
    pull request. Returns what was made; ``made`` is filled as it goes, so a failure part way knows what is the
    panel's own (the commit, and the branch only once creating it succeeded)."""
    made = {} if made is None else made
    slug = row.client.slug
    fields = brand_edit.changed_fields(row.before, row.brand)
    tree = repo.create_tree(repo.commit_tree(parent), entries)
    commit = repo.create_commit(_message(slug, fields), tree, parent)
    made["head"] = commit
    name = brand_edit.branch(slug, n)
    repo.create_branch(name, commit)
    made["branch"] = name
    body = (
        f"Brand edit of `clients/{slug}/` from the control panel (W-2), confirmed in the panel with a step-up.\n\n"
        f"Fields changed: {', '.join(fields) or 'none (pictures only)'}.\n\n"
        "Exactly one commit, only inside the client's folder. The panel merges it only once "
        "`client-onboard-guard/head` has passed it and every check is green."
    )
    number, url = repo.open_pull(name, f"brand({slug}): edit from the panel", body)
    made.update(number=number, url=url)
    return made


def _close_orphans(repo, pk, made: dict) -> list[int]:
    """Best effort after a failure part way: an open pull request whose head is the branch the panel itself created
    AND the commit it made is closed (GitHub may have opened it even though the answer was lost). Nothing else is
    touched: no branch is deleted, nothing is forced, a PR the panel cannot confirm as its own is left alone."""
    if "branch" not in made or "head" not in made:
        return []
    closed = []
    try:
        for number in repo.open_pulls_for(made["branch"]):
            pull = repo.pull(number)
            head = pull.get("head") or {}
            if head.get("sha") == made["head"] and head.get("ref") == made["branch"] and pull.get("state") == "open":
                repo.close_pull(number)
                closed.append(number)
    except Exception as exc:
        logger.warning("brand edit %s: could not tidy up: %s", pk, getattr(exc, "code", type(exc).__name__))
    return closed


def _error_code(exc: Exception) -> str:
    code = getattr(exc, "code", "")
    return code if isinstance(code, str) and code.isidentifier() and len(code) <= 40 else "error"


def push(repo, pk) -> None:
    """Pushes the confirmed edit: blobs, one tree, ONE commit on main's recorded base, a new branch, the PR."""
    with transaction.atomic():
        row = _sys_lock(pk, State.QUEUED)
        if row is None:
            return
        row.state = State.PUSHING
        row.attempt += 1
        row.save(update_fields=["state", "attempt", "updated_at"])
    # guard: unscoped-ok: the bot's own row
    row = BrandEdit.objects.select_related("client").get(pk=pk)
    try:
        result = plan_of(row)  # the early refusals, again, right before the push
    except brand_edit.Refused as exc:
        _stop(pk, State.PUSHING, exc.code, refused=True)
        return
    # on main's tip as it is now, only if the client's folder is still the one the person edited
    tip = repo.main_tip()
    folder_tree, _ = repo.folder(tip, row.client.slug)
    if folder_tree != row.base.get("folder_tree"):
        _stop(pk, State.PUSHING, "base_moved", refused=True)
        return
    entries: dict[str, str | None] = {}
    for rel, data in sorted(result.changes.items()):
        entries[result.full(rel)] = None if data is None else repo.create_blob(data)
    made: dict = {}
    try:
        _open(repo, row, entries, tip, row.attempt, made)
    except Exception as exc:  # never retried: stopped, with what the panel made tidied up as far as it can confirm
        code = _error_code(exc)
        closed = _close_orphans(repo, pk, made)
        reason = "branch_exists" if constant_time_equals(code, "branch_exists") else "push_failed"
        _stop(pk, State.PUSHING, reason, details={"branch": made.get("branch", ""), "error": code, "closed": closed})
        return
    with transaction.atomic(), audit.batch():
        row = _sys_lock(pk, State.PUSHING)
        if row is None:
            return
        row.entries, row.base_sha = entries, tip
        row.branch, row.head_sha = made["branch"], made["head"]
        row.pr_number, row.pr_url = made["number"], made["url"][:300]
        row.state = State.WAITING
        row.wait_until = timezone.now() + timedelta(minutes=settings.CLIENT_BRAND_EDIT_WAIT_MINUTES)
        row.version += 1
        row.save(
            update_fields=[
                "entries", "base_sha", "branch", "head_sha", "pr_number", "pr_url", "state", "wait_until", "version",
                "updated_at",
            ]
        )  # fmt: skip
        details = {"branch": made["branch"], "commit": made["head"], "base": tip, "files": len(entries)}
        _record("brand_edit.pushed", None, SYSTEM, row.pk, details)
        _record("brand_edit.pr_opened", None, SYSTEM, row.pk, {"pr": made["number"]})


def _checks_state(repo, sha: str) -> str:
    """'green', 'pending' or 'failed' for every other check on the head: the check runs and the latest status of
    each other context."""
    state = "green"
    for run in repo.check_runs(sha):
        if run.get("status") != "completed":
            state = "pending"
        elif run.get("conclusion") not in ("success", "neutral", "skipped"):
            return "failed"
    latest: dict[str, str] = {}
    for status in repo.statuses(sha):  # newest first
        latest.setdefault(str(status.get("context")), str(status.get("state")))
    for context, value in latest.items():
        if context == brand_edit.GUARD_CONTEXT:
            continue
        if value == "pending":
            state = "pending"
        elif value != "success":
            return "failed"
    return state


def _saw(row: BrandEdit, status: dict | None) -> None:
    seen = "" if status is None else f"{status.get('state')}: {status.get('description')}"[:200]
    if seen and seen != row.status_seen:
        with transaction.atomic(), audit.batch():
            locked = _sys_lock(row.pk, State.WAITING)
            if locked is None:
                return
            locked.status_seen = seen
            locked.save(update_fields=["status_seen", "updated_at"])
            creator = (status.get("creator") or {}).get("login", "") if isinstance(status.get("creator"), dict) else ""
            details = {
                "pr": row.pr_number,
                "head": row.head_sha,
                "state": str(status.get("state")),
                "description": str(status.get("description") or ""),
                "creator": str(creator),
            }
            _record("brand_edit.status_seen", None, SYSTEM, row.pk, details)
        row.status_seen = seen


def _waiting(pk) -> None:
    # guard: unscoped-ok: the bot's read of its own row's deadline
    row = BrandEdit.objects.filter(pk=pk, state=State.WAITING).values("wait_until").first()
    if row and row["wait_until"] and row["wait_until"] <= timezone.now():
        _stop(pk, State.WAITING, "timed_out")


def follow(repo, pk) -> None:
    """Follows the pull request: merges it only when every rule holds; otherwise waits (until the deadline) or stops."""
    # guard: unscoped-ok: the bot's own row
    row = BrandEdit.objects.select_related("client").get(pk=pk)
    slug, number = row.client.slug, row.pr_number
    pull = repo.pull(number)
    if pull.get("merged"):
        return _merged(pk, str(pull.get("merge_commit_sha") or ""), by_person=True)
    if pull.get("state") != "open":
        return _stop(pk, State.WAITING, "pr_closed")
    head = pull.get("head") or {}
    if (
        head.get("sha") != row.head_sha
        or head.get("ref") != row.branch
        or (head.get("repo") or {}).get("full_name") != repo.name
    ):
        return _stop(pk, State.WAITING, "pr_changed")
    status = brand_edit.trusted_status(repo.statuses(row.head_sha))  # MUST a: only the platform's own workflow
    _saw(row, status)
    if status is None or status.get("state") == "pending":
        return _waiting(pk)
    if status.get("state") != "success":
        return _stop(pk, State.WAITING, "guard_refused")
    base12 = brand_edit.guard_base(status, number)  # MUST b: the edit wording, for THIS pull request
    if base12 is None:
        return _stop(pk, State.WAITING, "guard_not_enforced")
    checks = _checks_state(repo, row.head_sha)
    if checks == "failed":
        return _stop(pk, State.WAITING, "check_failed")
    if checks == "pending":
        return _waiting(pk)
    files = repo.pull_files(number)
    prefix = f"clients/{slug}/"
    expected = set(row.entries)
    if {f.get("filename") for f in files} != expected or any(
        not str(f.get("filename", "")).startswith(prefix) or f.get("status") not in ("added", "modified", "removed")
        for f in files
    ):
        return _stop(pk, State.WAITING, "files_unexpected")
    commits = repo.pull_commits(number)
    if len(commits) != 1 or commits[0].get("sha") != row.head_sha or len(commits[0].get("parents") or []) != 1:
        return _stop(pk, State.WAITING, "commits_unexpected")
    tip = repo.main_tip()  # MUST c: main's CURRENT tip, read right before merging
    if tip[:12] != base12:
        return rebuild(repo, pk, tip)
    method = repo.merge_method()
    if method not in ("squash", "merge"):
        return _stop(pk, State.WAITING, "no_merge_method")
    merged, merge_sha = repo.merge(number, row.head_sha, method)  # MUST b: sha = the head the status is on
    if not merged:
        return _stop(pk, State.WAITING, "merge_refused", details={"pr": number})
    return _merged(pk, merge_sha or "")


def _merged(pk, merge_sha: str, *, by_person: bool = False) -> None:
    with transaction.atomic(), audit.batch():
        row = _sys_lock(pk, State.WAITING)
        if row is None:
            return
        row.state = State.MERGED
        row.merge_sha = merge_sha[:40]
        row.finished_at = timezone.now()
        row.version += 1
        row.save(update_fields=["state", "merge_sha", "finished_at", "version", "updated_at"])
        details = {"pr": row.pr_number, "merge": row.merge_sha, "head": row.head_sha, "by_person": by_person}
        _record("brand_edit.merged", None, SYSTEM, row.pk, details)


def rebuild(repo, pk, tip: str) -> None:
    """main moved since the guard checked: the same single commit is rebuilt on the new tip, on branch n+1 (never a
    force push), as a new pull request; the old one is closed. Only if the client's folder did not change meanwhile."""
    # guard: unscoped-ok: the bot's own row
    row = BrandEdit.objects.select_related("client").get(pk=pk)
    if row.rebuilds >= MAX_REBUILDS:
        return _stop(pk, State.WAITING, "too_many_rebuilds")
    folder_tree, _ = repo.folder(tip, row.client.slug)
    if folder_tree != row.base.get("folder_tree"):
        return _stop(pk, State.WAITING, "base_moved")
    # Counted BEFORE any write to GitHub, in one transaction: the branch number, the rebuild and the branch it will
    # push. Whatever fails after this, MAX_REBUILDS holds; and if the process dies part way, the recorded branch no
    # longer matches the old PR's, so the next run stops the edit (pr_changed) instead of rebuilding again.
    with transaction.atomic():
        locked = _sys_lock(pk, State.WAITING)
        if locked is None:
            return
        locked.attempt += 1
        locked.rebuilds += 1
        locked.branch = brand_edit.branch(locked.client.slug, locked.attempt)
        locked.version += 1
        locked.save(update_fields=["attempt", "rebuilds", "branch", "version", "updated_at"])
        n = locked.attempt
    old = row.pr_number
    made: dict = {}
    try:
        _open(repo, row, row.entries, tip, n, made)
    except Exception as exc:  # never retried: the edit stops and waits for a person; the old PR stays open
        closed = _close_orphans(repo, pk, made)
        details = {"pr": old, "branch": made.get("branch", ""), "error": _error_code(exc), "closed": closed}
        _stop(pk, State.WAITING, "rebuild_failed", details=details)
        return
    with transaction.atomic(), audit.batch():
        row = _sys_lock(pk, State.WAITING)
        if row is None:
            return
        row.base_sha, row.branch, row.head_sha = tip, made["branch"], made["head"]
        row.pr_number, row.pr_url = made["number"], made["url"][:300]
        row.status_seen = ""
        row.wait_until = timezone.now() + timedelta(minutes=settings.CLIENT_BRAND_EDIT_WAIT_MINUTES)
        row.version += 1
        row.save(
            update_fields=[
                "base_sha", "branch", "head_sha", "pr_number", "pr_url", "status_seen", "wait_until",
                "version", "updated_at",
            ]
        )  # fmt: skip
        details = {"old_pr": old, "pr": made["number"], "branch": made["branch"], "commit": made["head"], "base": tip}
        _record("brand_edit.rebuilt", None, SYSTEM, row.pk, details)
    try:
        repo.close_pull(old)  # the superseded PR; the new one is already recorded, so a failure here loops nothing
    except Exception as exc:
        logger.warning("brand edit %s: could not close PR %s: %s", pk, old, getattr(exc, "code", type(exc).__name__))
