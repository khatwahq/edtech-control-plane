"""Writes to clients, contacts and servers (DATA_MODEL.md, "fleet"; SECURITY_AND_PERMISSIONS.md §6.3).

Every write runs in one transaction, in the global lock order (DEVELOPMENT.md, "Lock order"):

1. the actor's account row (``rbac.services.lock_actor``), and the actor's permissions recomputed under it;
2b. fleet rows: ``Client`` rows by ascending id, then the ``Server`` row (``FOR NO KEY UPDATE``; every server of the
   client by ascending id for a change of a server's own domain); a contact is written only under its client's row;
2c. the one ``Release`` row a pin or an installed-release record names (``FOR NO KEY UPDATE``, so a withdraw or an
   integrity alert on it waits, or is seen);
3. the actor's session confirmed live (``rbac.services.require_session``), then the step-up proof if one is needed;
5. the audit event (``audit.record``), last.

Each edit names the ``version`` it was made on; it is compared on the locked row after every authorization check and
before any other check or write (as rbac does since PR 3g): missing, 428 ``version_required``; stale, 409
``stale_version``, nothing changed. Every write raises the version by one.

The audit event carries only ids and the NAMES of the changed fields: never a value, a name, contact details, a host
name, an address or notes.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from datetime import UTC, timedelta

from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounts import services as accounts
from audit import services as audit
from notifications import services as alerts
from notifications.models import Severity, Subject
from rbac import services as rbac
from releases.models import RELEASE_READERS, Release
from vault import services as vault

from . import access_keys  # noqa: F401  (the people who may log in to servers, for deployments, remote and onboarding)
from . import endpoints as endpoint_rules  # noqa: F401  (GAP 15: the panel-endpoints rules, for deployments and remote)
from .client_list import Pages, client_rows, listed_clients, matching_clients  # noqa: F401  (for clientlist)
from .eligibility import Eligibility
from .eligibility import update_eligibility as _update_eligibility
from .exceptions import Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .models import (
    CLIENT_READERS,
    DELIVERY_STATUSES,
    IN_SERVICE,
    Client,
    ClientContact,
    MaintenanceWindow,
    Server,
    ServerCostChange,
    ServerCredential,
    SshEvent,
    cairo_day,
    client_domain_users,
    in_service_server_ids,
)
from .validators import RESERVED_SLUGS

HOST_KEY_PURPOSE = "servers.set_host_key"
HOST_HOLD = timedelta(hours=1)  # SSH jobs wait this long after a change of a server's address or pin (§2.1)
BOOTSTRAP_KEY_LIFETIME = timedelta(hours=24)  # a one-time bootstrap key lives at most this long (WORKFLOWS.md §4)
CLIENT_FIELDS = (
    "name",
    "kind",
    "status",
    "support_policy",
    "support_until",
    "contract_start",
    "contract_end",
    "notes",
    "domain",
    "support_whatsapp_url",
)
SUPPORT_LINK = "support_whatsapp_url"  # a join credential: audited as set or cleared, never its value
CONTACT_FIELDS = ("name", "email", "phone", "role_label")
SERVER_FIELDS = (
    "label",
    "provider",
    "provider_ref",
    "plan",
    "region",
    "address",
    "os",
    "vcpu",
    "ram_mb",
    "disk_gb",
    "status",
    "renewal_date",
    "ssh_host_key_fingerprint",
    "notes",
)
# Only servers.set_host_key (with a fresh step-up, a 1-hour hold and a notice to every Owner) sets or changes these, in
# every status, the first pin included (design/phase-3.md §2.1: the pin is confirmed by an Owner-notified, held change).
HOST_FIELDS = ("address", "ssh_host_key_fingerprint", "domain")
HOST_KEY_ONLY = (
    "The address and the SSH host key are set and changed only through 'Change address or host key' "
    "(servers.set_host_key and a fresh authenticator code)."
)
# Forward only; 'decommissioned' is terminal and may be reached from any other status.
NEXT_STATUS = {
    Server.Status.PLANNED: {Server.Status.PROVISIONED, Server.Status.DECOMMISSIONED},
    Server.Status.PROVISIONED: {Server.Status.READY, Server.Status.DECOMMISSIONED},
    Server.Status.READY: {Server.Status.DECOMMISSIONED},
    Server.Status.MAINTENANCE: set(),  # only the maintenance actions leave it (design/observability.md §6.2)
    Server.Status.DECOMMISSIONED: set(),
}
COST_FIELDS = ("cost_amount", "cost_currency", "cost_period")
MAINTENANCE_MAX = timedelta(hours=24)
MAINTENANCE_MIN = timedelta(minutes=5)
REENTRY_OWNER_ONLY = timedelta(hours=1)  # a new window this soon after the last one ended needs an Owner

logger = logging.getLogger(__name__)


# --- shared steps ----------------------------------------------------------------------------------------------------


def _require(permissions: dict[str, str], key: str) -> None:
    if key not in permissions:
        raise Forbidden(f"You need the {key} permission.", "permission_denied")


def _check_version(seen: int | None, current: int) -> None:
    if seen is None:
        raise VersionRequired("Name the version this change was made on.", "version_required")
    if seen != current:
        raise StaleVersion()


def _session(request):
    return getattr(request, "staff_session", None)


def _lock_clients(ids: Iterable) -> dict:
    """Step 2b: the client rows, by ascending id."""
    wanted = sorted({pk for pk in ids if pk is not None}, key=str)
    # guard: unscoped-ok: rows the caller found through for_user or must check itself, locked in id order
    rows = Client.objects.select_for_update(no_key=True).filter(pk__in=wanted).order_by("pk")
    return {row.pk: row for row in rows}


def _lock_server(pk) -> Server:
    # guard: unscoped-ok: the server the view found through for_user, locked after its clients (step 2b)
    server = Server.objects.select_for_update(no_key=True).filter(pk=pk).first()
    if server is None:
        raise NotFound("This server no longer exists.", "not_found")
    return server


def _lock_with_client(pk) -> tuple[dict, Server]:
    """Step 2b for a server write that may change its client's business source: the server's client row, then the
    server row. A server moved between the read and the lock raises ``StaleVersion`` (its version changed too)."""
    # guard: unscoped-ok: re-reads the client id of the server found through for_user, to lock clients first
    client_id = Server.objects.filter(pk=pk).values_list("client_id", flat=True).first()
    clients = _lock_clients([client_id])
    server = _lock_server(pk)
    if server.client_id != client_id:
        raise StaleVersion()
    return clients, server


def _changed(row, changes: dict, fields: Iterable[str]) -> list[str]:
    return sorted(name for name in fields if name in changes and getattr(row, name) != changes[name])


def _client_is_live(client: Client | None) -> bool:
    """A live client still in use: its server may not be unassigned, decommissioned or archived (decision 17)."""
    return client is not None and client.stage == Client.Stage.LIVE and client.status == Client.Status.ACTIVE


def _record(action: str, request, actor, *, target_type: str, target_id, details: dict | None = None) -> None:
    audit.record(action, actor=actor, target_type=target_type, target_id=target_id, request=request, details=details)


def _check_dates(values: dict) -> None:
    start, end, support = values.get("contract_start"), values.get("contract_end"), values.get("support_until")
    errors = {}
    if start and support and support < start:
        errors["support_until"] = ["Cannot be before the contract start."]
    if start and end and end < start:
        errors["contract_end"] = ["Cannot be before the contract start."]
    if errors:
        raise ValidationError(errors)


# --- clients ---------------------------------------------------------------------------------------------------------


def _client_details(fields: list[str], values: dict) -> dict:
    """The flat audit details of a client write: the changed field names, and for the support group link only
    whether it was set or cleared (never the link)."""
    details: dict = {"fields": fields}
    if SUPPORT_LINK in fields:
        details["support_whatsapp"] = "set" if values.get(SUPPORT_LINK) else "cleared"
    return details


def _check_domain(domain: str | None, client_pk=None) -> None:
    """A domain belongs to one client (a partial unique index backs this; the check gives the readable 409), and is not
    a server's own domain or a name under one (a trigger backs that, migration 0015)."""
    if not domain:
        return
    labels = domain.split(".")
    parents = [".".join(labels[at:]) for at in range(len(labels))]
    # guard: unscoped-ok: a uniqueness check over every server; it answers only whether the domain is taken
    if Server.objects.filter(domain__in=parents).exists():
        raise Conflict("A server has this domain.", "domain_taken")
    # guard: unscoped-ok: a uniqueness check over every client; it answers only whether the domain is taken
    if Client.objects.filter(domain=domain).exclude(pk=client_pk).exists():
        raise Conflict("Another client has this domain.", "domain_taken")


@audit.refusals("clients.created", target_type="client")
def create_client(actor, *, data: dict, request=None) -> Client:
    if data.get("slug") in RESERVED_SLUGS:  # the serializer refuses it too; this holds for every caller
        raise ValidationError({"slug": ["This name is reserved for a service account."]})
    if not data.get(SUPPORT_LINK):
        data = {name: value for name, value in data.items() if name != SUPPORT_LINK}  # none: null, not a field set
    _check_dates(data)
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, "clients.manage")
        rbac.require_session(actor, request)
        _check_domain(data.get("domain"))
        try:
            with transaction.atomic():
                client = Client.objects.create(**data)
        except IntegrityError:
            raise Conflict("A client with this slug or domain exists.", "slug_taken") from None
        _record(
            "clients.created",
            request,
            actor,
            target_type="client",
            target_id=client.pk,
            details=_client_details(sorted(data), data),
        )
        transaction.on_commit(_send_registry_sync)
    return client


@audit.refusals("clients.updated", target_type="client", target_arg="client")
def update_client(actor, client: Client, *, changes: dict, version: int | None, request=None) -> Client:
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, "clients.manage")
        client = _lock_clients([client.pk])[client.pk]
        _check_version(version, client.version)
        if client.status == Client.Status.ARCHIVED:
            raise Conflict("Restore the client before editing it.", "archived")
        if changes.get("status") == Client.Status.ARCHIVED:
            raise ValidationError({"status": ["Archive the client with the archive action."]})
        if "status" in changes and changes["status"] != client.status:
            # a suspension signs a features file in the same transaction (design/phase-3.md §4.1): never a plain edit
            raise Conflict(
                "Suspend or un-suspend the client with its Suspend action (clients.suspend).", "use_suspend_action"
            )
        _check_dates(
            {
                name: changes.get(name, getattr(client, name))
                for name in ("contract_start", "contract_end", "support_until")
            }
        )
        fields = _changed(client, changes, CLIENT_FIELDS)
        if set(fields) & set(CONTRACT_DATES) and _has_finance_contract(client):
            raise Conflict(
                "The contract dates follow the client's contract in Finance: change the contract there.",
                "contract_managed_by_finance",
            )
        rbac.require_session(actor, request)
        if "domain" in fields:
            _check_domain(changes["domain"], client.pk)
        if fields:
            for name in fields:
                setattr(client, name, changes[name])
            client.version += 1
            try:
                with transaction.atomic():  # a savepoint: a domain taken meanwhile is a 409
                    client.save(update_fields=[*fields, "version", "updated_at"])
            except IntegrityError:
                raise Conflict("Another client has this domain.", "domain_taken") from None
            _record(
                "clients.updated",
                request,
                actor,
                target_type="client",
                target_id=client.pk,
                details=_client_details(fields, changes),
            )
    return client


def _restored_status(client: Client) -> str:
    """A restored client comes back active, or suspended when its last suspend or un-suspend was a suspend: an
    archive never lifts a suspension (``suspended_mode`` follows the status only, design/phase-3.md §3.5)."""
    from features.models import SigningRequest

    kinds = (SigningRequest.Kind.SUSPEND, SigningRequest.Kind.UNSUSPEND)
    # guard: unscoped-ok: the client's last suspend or un-suspend, read under its lock to restore its status
    last = SigningRequest.objects.filter(client=client, kind__in=kinds).order_by("-created_at").first()
    suspended = last is not None and last.kind in (SigningRequest.Kind.SUSPEND,)
    return Client.Status.SUSPENDED if suspended else Client.Status.ACTIVE


def _set_client_status(actor, client: Client, version, request, *, archive: bool) -> Client:
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, "clients.manage")
        client = _lock_clients([client.pk])[client.pk]
        _check_version(version, client.version)
        archived = client.status == Client.Status.ARCHIVED
        if archived == archive:
            raise Conflict(
                "The client is already archived." if archive else "The client is not archived.",
                "already_archived" if archive else "not_archived",
            )
        rbac.require_session(actor, request)
        client.status = Client.Status.ARCHIVED if archive else _restored_status(client)
        client.version += 1
        client.save(update_fields=["status", "version", "updated_at"])
        if archive:
            _record("clients.archived", request, actor, target_type="client", target_id=client.pk)
        else:
            _record("clients.restored", request, actor, target_type="client", target_id=client.pk)
        transaction.on_commit(_send_registry_sync)
    return client


REGISTRY_SYNC_TASK = "remote.tasks.registry_sync"


def _send_registry_sync() -> None:
    """A client was added, archived or restored: the ssh-worker rewrites the registry's access rules from the clients
    (remote.registry.sync_access; design/registry.md §2). Sent by name, with no argument: the task reads the clients
    itself, so whoever sends it can only ask for a resync. Beat runs the same task every 10 minutes."""
    from celery import current_app

    try:
        current_app.tasks[REGISTRY_SYNC_TASK].delay()  # by name: fleet does not import remote
    except Exception:  # the broker is down: beat resyncs within 10 minutes
        logger.warning("could not queue the registry sync; beat will run it")


@audit.refusals("clients.archived", target_type="client", target_arg="client")
def archive_client(actor, client: Client, *, version: int | None, request=None) -> Client:
    return _set_client_status(actor, client, version, request, archive=True)


@audit.refusals("clients.restored", target_type="client", target_arg="client")
def restore_client(actor, client: Client, *, version: int | None, request=None) -> Client:
    return _set_client_status(actor, client, version, request, archive=False)


# --- the uat -> live transition (deployments.golive) ---------------------------------------------------------------


def mark_live(client: Client, *, offsite_backup_waived: bool) -> None:
    """The ONLY writer of ``stage = live`` and ``went_live_at`` (a test enforces it). Only ``deployments.golive`` calls
    it, inside its own transaction, with ``client`` locked and every check passed; its audit event covers the change."""
    client.stage = Client.Stage.LIVE
    client.went_live_at = timezone.now()
    client.offsite_backup_waived = offsite_backup_waived
    client.version += 1
    client.save(update_fields=["stage", "went_live_at", "offsite_backup_waived", "version", "updated_at"])


# --- the contract dates, mirrored from finance (design/finance.md §1.1) -----------------------------------------------

CONTRACT_DATES = ("contract_start", "contract_end")


def _has_finance_contract(client: Client) -> bool:
    """True once the client has a contract in finance: from then on its contract dates are finance's read-only mirror
    (409 ``contract_managed_by_finance`` on a direct edit). Read through the relation's name: fleet imports no finance
    code."""
    # guard: unscoped-ok: asks only whether the locked client has a contract row; nothing is shown
    return Client.objects.filter(pk=client.pk, finance_contracts__isnull=False).exists()


def mirror_contract_dates(client: Client, *, start, end) -> bool:
    """Writes the client's ``contract_start`` and ``contract_end`` from its contract in finance. Only finance calls it,
    inside its own write's transaction and with ``client`` locked (step 2b) by it; the caller's audit event covers the
    change. Raises the version when a date changes, so an edit made on the old dates is stale. ``Conflict
    support_before_contract`` when the client's support end would precede the new start (the database refuses it
    too). Returns True when a date changed."""
    if start is not None and client.support_until is not None and client.support_until < start:
        raise Conflict(
            "The client's support end is before this contract's start: change the support end first.",
            "support_before_contract",
        )
    if (client.contract_start, client.contract_end) == (start, end):
        return False
    client.contract_start, client.contract_end = start, end
    client.version += 1
    client.save(update_fields=[*CONTRACT_DATES, "version", "updated_at"])
    return True


# --- contacts: personal data, written only under their client's row, which they version -------------------------------


def _contact_write(actor, client: Client, version, request):
    actor, permissions = rbac.lock_actor(actor)
    _require(permissions, "clients.manage")
    client = _lock_clients([client.pk])[client.pk]
    _check_version(version, client.version)
    if client.status == Client.Status.ARCHIVED:
        raise Conflict("Restore the client before changing its contacts.", "archived")
    rbac.require_session(actor, request)
    return actor, client


def _bump(client: Client) -> None:
    client.version += 1
    client.save(update_fields=["version", "updated_at"])


@audit.refusals("clients.contact_added", target_type="client", target_arg="client")
def add_contact(actor, client: Client, *, data: dict, version: int | None, request=None) -> ClientContact:
    with transaction.atomic():
        actor, client = _contact_write(actor, client, version, request)
        contact = ClientContact.objects.create(client=client, **data)
        _bump(client)
        _record(
            "clients.contact_added",
            request,
            actor,
            target_type="client",
            target_id=client.pk,
            details={"contact_id": str(contact.pk)},
        )
    return contact


def _contact_of(client: Client, contact_id) -> ClientContact:
    # guard: unscoped-ok: a contact of the client this transaction holds locked
    contact = ClientContact.objects.filter(client=client, pk=contact_id).first()
    if contact is None:
        raise NotFound("This contact no longer exists.", "not_found")
    return contact


@audit.refusals("clients.contact_updated", target_type="client", target_arg="client")
def update_contact(actor, client: Client, contact_id, *, changes: dict, version: int | None, request=None):
    with transaction.atomic():
        actor, client = _contact_write(actor, client, version, request)
        contact = _contact_of(client, contact_id)
        fields = _changed(contact, changes, CONTACT_FIELDS)
        if fields:
            for name in fields:
                setattr(contact, name, changes[name])
            contact.save(update_fields=[*fields, "updated_at"])
            _bump(client)
            _record(
                "clients.contact_updated",
                request,
                actor,
                target_type="client",
                target_id=client.pk,
                details={"contact_id": str(contact.pk), "fields": fields},
            )
    return contact


@audit.refusals("clients.contact_removed", target_type="client", target_arg="client")
def remove_contact(actor, client: Client, contact_id, *, version: int | None, request=None) -> None:
    """A contact is personal data: removing it deletes the row (the audit event keeps only its id)."""
    with transaction.atomic():
        actor, client = _contact_write(actor, client, version, request)
        contact = _contact_of(client, contact_id)
        contact_pk = str(contact.pk)
        contact.delete()
        _bump(client)
        _record(
            "clients.contact_removed",
            request,
            actor,
            target_type="client",
            target_id=client.pk,
            details={"contact_id": contact_pk},
        )


# --- release links: a client's pin, a server's installed release (display only until Phase 3) -----------------------


def _lock_release(permissions: dict[str, str], release_id) -> Release:
    """Step 2c: the release a link names. Setting a link needs a release reader too (as assigning a server needs a
    client reader): without one, every id answers 404, so ids cannot be probed."""
    if not any(key in permissions for key in RELEASE_READERS):
        raise NotFound("No such release.", "release_not_found")
    # guard: unscoped-ok: a release id the caller may read (checked above), locked after the fleet row (step 2c)
    release = Release.objects.select_for_update(no_key=True).filter(pk=release_id).first()
    if release is None:
        raise NotFound("No such release.", "release_not_found")
    return release


def _check_pinnable(release: Release) -> None:
    """A pin may name only a release in good standing; an existing pin is never changed when its release goes bad
    (the client shows ``pin_attention`` instead)."""
    if release.integrity_alert:
        raise Invalid("This release's tag moved to another commit: it cannot be pinned.", "release_integrity_alert")
    if release.withdrawn:
        raise Invalid("This release is withdrawn: it cannot be pinned.", "release_withdrawn")


@audit.refusals("clients.pin_set", target_type="client", target_arg="client")
def set_pin(actor, client: Client, *, release_id, version: int | None, request=None) -> Client:
    """Pins the client to a release (``release_id``) or clears the pin (None): clients.manage and the client's
    version; a new pin also needs a release reader and a release that is neither withdrawn nor alerted."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, "clients.manage")
        client = _lock_clients([client.pk])[client.pk]
        release = _lock_release(permissions, release_id) if release_id is not None else None
        _check_version(version, client.version)
        if client.status == Client.Status.ARCHIVED:
            raise Conflict("Restore the client before changing its pin.", "archived")
        if release is not None:
            _check_pinnable(release)
        rbac.require_session(actor, request)
        previous = client.pinned_release_id
        if previous == release_id:
            return client
        client.pinned_release = release
        client.version += 1
        client.save(update_fields=["pinned_release", "version", "updated_at"])
        before = str(previous) if previous else None
        if release is not None:
            _record(
                "clients.pin_set",
                request,
                actor,
                target_type="client",
                target_id=client.pk,
                details={"release_id": str(release.pk), "previous_release_id": before},
            )
        else:
            _record(
                "clients.pin_cleared",
                request,
                actor,
                target_type="client",
                target_id=client.pk,
                details={"previous_release_id": before},
            )
    return client


# --- servers ---------------------------------------------------------------------------------------------------------


def _visible_client(permissions: dict[str, str], clients: dict, pk) -> Client:
    """The client a server is assigned to must exist and be one the actor may see (else 404, not a hint)."""
    client = clients.get(pk)
    if client is None or not any(key in permissions for key in CLIENT_READERS):
        raise NotFound("No such client.", "client_not_found")
    if client.status == Client.Status.ARCHIVED:
        raise Conflict("A server can be assigned only to a client that is not archived.", "client_archived")
    return client


@audit.refusals("servers.created", target_type="server")
def create_server(actor, *, data: dict, request=None) -> Server:
    data = dict(data)
    client_id = data.pop("client", None)
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, "servers.manage")
        if any(data.get(name) for name in HOST_FIELDS):
            raise Forbidden(HOST_KEY_ONLY, "host_key_permission_required")
        for name in HOST_FIELDS:
            data.pop(name, None)
        clients = _lock_clients([client_id])
        client = _visible_client(permissions, clients, client_id) if client_id else None
        rbac.require_session(actor, request)
        try:
            with transaction.atomic():
                server = Server.objects.create(client=client, **data)  # always 'planned'
        except IntegrityError:
            raise Conflict("A server with this label exists.", "label_taken") from None
        _record(
            "servers.created",
            request,
            actor,
            target_type="server",
            target_id=server.pk,
            details={"fields": sorted([*data, *(["client"] if client else [])])},
        )
    return server


def _check_status(server: Server, wanted: str) -> None:
    if wanted != server.status and Server.Status.MAINTENANCE in (wanted, server.status):
        raise Conflict("Start or end maintenance with the maintenance actions.", "maintenance_action_required")
    if wanted != server.status and wanted not in NEXT_STATUS[server.status]:
        raise ValidationError({"status": [f"A server cannot go from {server.status} to {wanted}."]})


@audit.refusals("servers.updated", target_type="server", target_arg="server")
def update_server(actor, server: Server, *, changes: dict, version: int | None, request=None) -> Server:
    """Edits a server, assigns it (``client``: an id) or takes it off its client (``client``: None)."""
    changes = dict(changes)
    assigning = "client" in changes
    new_client_id = changes.pop("client", None)
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, "servers.manage")
        # guard: unscoped-ok: re-reads the client id of the server found through for_user, to lock clients first
        old_client_id = Server.objects.filter(pk=server.pk).values_list("client_id", flat=True).first()
        clients = _lock_clients([old_client_id, new_client_id if assigning else None])
        server = _lock_server(server.pk)
        host_fields = _changed(server, changes, HOST_FIELDS)
        if host_fields:
            raise Forbidden(HOST_KEY_ONLY, "host_key_permission_required")
        _check_version(version, server.version)  # after every authorization check, before any other
        if server.client_id != old_client_id:  # moved between the read and the lock: the version changed too
            raise StaleVersion()
        if server.archived_at is not None:
            raise Conflict("Restore the server before editing it.", "archived")
        current_client = clients.get(server.client_id)
        if "status" in changes:
            _check_status(server, changes["status"])
        fields = _changed(server, changes, SERVER_FIELDS)
        moving = assigning and new_client_id != server.client_id
        new_client = _visible_client(permissions, clients, new_client_id) if moving and new_client_id else None
        if moving and server.status == Server.Status.DECOMMISSIONED:
            raise Conflict("A decommissioned server cannot be assigned.", "decommissioned")
        leaving_live = moving or ("status" in fields and changes["status"] == Server.Status.DECOMMISSIONED)
        if leaving_live and _client_is_live(current_client):
            raise Conflict("Suspend or archive the live client before taking its server away.", "client_live")
        rbac.require_session(actor, request)
        if not fields and not moving:
            return server
        for name in fields:
            setattr(server, name, changes[name])
        if moving:
            server.client = new_client
        server.version += 1
        try:
            with transaction.atomic():  # a savepoint: a taken label is a 409, not a broken transaction
                server.save(update_fields=[*fields, *(["client"] if moving else []), "version", "updated_at"])
        except IntegrityError:
            raise Conflict("A server with this label exists.", "label_taken") from None
        sources = _settle_sources(clients)
        if fields:
            _record(
                "servers.updated", request, actor, target_type="server", target_id=server.pk, details={"fields": fields}
            )
        _record_sources(request, sources)
        if moving and new_client is not None:
            _record(
                "servers.assigned",
                request,
                actor,
                target_type="server",
                target_id=server.pk,
                details={
                    "client_id": str(new_client.pk),
                    "previous_client_id": str(old_client_id) if old_client_id else None,
                },
            )
        elif moving:
            _record(
                "servers.unassigned",
                request,
                actor,
                target_type="server",
                target_id=server.pk,
                details={"previous_client_id": str(old_client_id)},
            )
    return server


# --- the business source: the one server whose business numbers count for its client (observability §7.3) ---------


def _point_source(client: Client, server_id) -> tuple[Client, object, object]:
    """Points ``client`` (locked by the caller) at ``server_id`` (or none) and raises its version; returns what the
    audit event needs, recorded by ``_record_source`` once every row is written (the audit head is the last lock)."""
    previous = client.business_source_id
    client.business_source_id = server_id
    client.version += 1
    client.save(update_fields=["business_source", "version", "updated_at"])
    return client, server_id, previous


def _record_source(actor, request, change: tuple[Client, object, object], *, automatic: bool) -> None:
    client, server_id, previous = change
    _record(
        "client.business_source_changed",
        request,
        actor,
        target_type="client",
        target_id=client.pk,
        details={
            "server_id": str(server_id) if server_id else None,
            "previous_server_id": str(previous) if previous else None,
            "automatic": automatic,
        },
    )


def _record_sources(request, changes: list[tuple]) -> None:
    """The rule's own changes are the system's, not the person's whose edit triggered them (actor ``system``, as the
    other automatic changes); the request id still ties them to that edit."""
    for change in changes:
        _record_source(audit.SYSTEM, request, change, automatic=True)


def _usable_source(client: Client, server_id) -> bool:
    """Whether ``server_id`` may stay ``client``'s business source: still the client's, not decommissioned, not
    archived."""
    # guard: unscoped-ok: the current business source of the client this transaction holds locked
    row = Server.objects.filter(pk=server_id).values("client_id", "status", "archived_at").first()
    return (
        row is not None
        and row["client_id"] == client.pk
        and row["status"] != Server.Status.DECOMMISSIONED
        and row["archived_at"] is None
    )


def _settle_source(client: Client) -> tuple | None:
    """The business-source rule (design/observability.md §7.3) on a client the caller holds locked (step 2b), run after
    its servers were written: a source that left the client, was decommissioned or was archived stops being it (one in
    maintenance stays: it still reports); then a client without a source whose servers in service (``ready`` or
    ``maintenance``, not archived) are exactly one gets that one. With two or more the panel does not guess: the client
    shows the "no business source" warning (``business_source_missing``) until someone with ``servers.manage``
    chooses. With none there is nothing to choose and no warning. An archived client is left alone, as the manual
    change refuses it. Returns the one change (a clear and a new source in the same step are one change), or None."""
    if client.status == Client.Status.ARCHIVED:
        return None
    current = client.business_source_id
    wanted = current if current is not None and _usable_source(client, current) else None
    if wanted is None:
        candidates = in_service_server_ids(client.pk)
        if len(candidates) == 1:
            wanted = candidates[0]
    if wanted == current:
        return None
    return _point_source(client, wanted)


def _settle_sources(clients: dict) -> list[tuple]:
    """``_settle_source`` on every locked client of a write (a move touches two), by ascending id."""
    changes = [_settle_source(clients[pk]) for pk in sorted(clients, key=str)]
    return [change for change in changes if change is not None]


def settle_business_sources() -> int:
    """Beat, every 5 minutes, and the backfill of rows written before the rule (2026-12-07): runs ``_settle_source`` on
    every client not archived that may need it (no source and a server in service, or a retired source), each in
    its own transaction, audited as the system. Idempotent: a client the rule leaves alone is not written. Returns how
    many clients changed."""
    in_service = Q(servers__status__in=IN_SERVICE, servers__archived_at__isnull=True)
    retired = (
        Q(business_source__status=Server.Status.DECOMMISSIONED)
        | Q(business_source__archived_at__isnull=False)
        | Q(business_source__client__isnull=True)
        | ~Q(business_source__client=F("pk"))
    )
    # guard: unscoped-ok: system sweep over every client the business-source rule may change
    candidates = Client.objects.exclude(status=Client.Status.ARCHIVED).filter(
        Q(business_source__isnull=True) & in_service | Q(business_source__isnull=False) & retired
    )
    changed = 0
    for pk in sorted(set(candidates.values_list("pk", flat=True)), key=str):
        try:
            changed += _settle_one(pk)
        except Exception:  # one client that fails must not stop the others
            logger.exception("settling the business source of client %s failed; the next sweep tries again", pk)
    return changed


def _settle_one(pk) -> int:
    with transaction.atomic():
        clients = _lock_clients([pk])
        if pk not in clients:
            return 0
        changes = _settle_sources(clients)
        _record_sources(None, changes)
    return len(changes)


def settle_business_source(pk, *, fresh: bool = False) -> int:
    """The business-source rule on one client now, in its own transaction (a savepoint inside the caller's), audited
    as the system: the sweep's step for a caller that cannot wait for the beat (``seed_status_demo``, which runs
    without it). With ``fresh`` the rule chooses as if nobody had chosen yet: exactly one server in service becomes the
    source, and with none or several the client has none (several: the "no business source" warning), whatever was
    chosen before. A client already as the rule wants it is not written and records nothing. An archived client is left
    alone. Returns how many clients changed (0 or 1)."""
    if not fresh:
        return _settle_one(pk)
    with transaction.atomic():
        client = _lock_clients([pk]).get(pk)
        if client is None or client.status == Client.Status.ARCHIVED:
            return 0
        candidates = in_service_server_ids(client.pk)
        wanted = candidates[0] if len(candidates) == 1 else None
        if wanted == client.business_source_id:
            return 0
        _record_sources(None, [_point_source(client, wanted)])
    return 1


@audit.refusals("client.business_source_changed", target_type="client", target_arg="client")
def set_business_source(actor, client: Client, *, server_id, version: int | None, request=None) -> Client:
    """Makes ``server_id`` (one of the client's servers, not archived or decommissioned) the client's business
    source, on the client's version. Needs ``servers.manage`` (which also reads the client through
    ``Client.choices``)."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, "servers.manage")
        client = _lock_clients([client.pk])[client.pk]
        _check_version(version, client.version)
        if client.status == Client.Status.ARCHIVED:
            raise Conflict("Restore the client before changing it.", "archived")
        # guard: unscoped-ok: a server of the client this transaction holds locked
        server = Server.objects.filter(pk=server_id, client=client).first()
        if server is None:
            raise NotFound("No such server on this client.", "server_not_found")
        if server.archived_at is not None or server.status == Server.Status.DECOMMISSIONED:
            raise Conflict("An archived or decommissioned server cannot be the business source.", "server_retired")
        rbac.require_session(actor, request)
        if client.business_source_id != server.pk:
            _record_source(actor, request, _point_source(client, server.pk), automatic=False)
    return client


def _set_server_archived(actor, server: Server, version, request, *, archive: bool) -> Server:
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, "servers.manage")
        # guard: unscoped-ok: re-reads the client id of the server found through for_user, to lock clients first
        client_id = Server.objects.filter(pk=server.pk).values_list("client_id", flat=True).first()
        clients = _lock_clients([client_id])
        server = _lock_server(server.pk)
        _check_version(version, server.version)
        if server.client_id != client_id:  # moved between the read and the lock: its client was not locked
            raise StaleVersion()
        if (server.archived_at is not None) == archive:
            raise Conflict(
                "The server is already archived." if archive else "The server is not archived.",
                "already_archived" if archive else "not_archived",
            )
        if archive and server.status == Server.Status.MAINTENANCE:
            raise Conflict("End the maintenance before archiving the server.", "in_maintenance")
        if archive and _client_is_live(clients.get(server.client_id)):
            raise Conflict("Suspend or archive the live client before archiving its server.", "client_live")
        rbac.require_session(actor, request)
        server.archived_at = timezone.now() if archive else None
        server.version += 1
        server.save(update_fields=["archived_at", "version", "updated_at"])
        sources = _settle_sources(clients)  # an archived source stops being it; a restored server may become it
        if archive:
            _record("servers.archived", request, actor, target_type="server", target_id=server.pk)
        else:
            _record("servers.restored", request, actor, target_type="server", target_id=server.pk)
        _record_sources(request, sources)
    return server


@audit.refusals("servers.archived", target_type="server", target_arg="server")
def archive_server(actor, server: Server, *, version: int | None, request=None) -> Server:
    return _set_server_archived(actor, server, version, request, archive=True)


@audit.refusals("servers.restored", target_type="server", target_arg="server")
def restore_server(actor, server: Server, *, version: int | None, request=None) -> Server:
    return _set_server_archived(actor, server, version, request, archive=False)


# --- a server's own domain (docs/DATA_MODEL.md, "A server's own domain") ----------------------------------------------

_DOMAIN_HOLDS: list[Callable[[Server], tuple[str, str] | None]] = []


def register_domain_hold(check: Callable[[Server], tuple[str, str] | None]) -> None:
    """An app whose work uses a server's domain says when it may not change: ``check(server)`` answers ``(message,
    code)`` while that work is under way, else None. Called from the app's ``ready`` (fleet imports none of them)."""
    if check not in _DOMAIN_HOLDS:
        _DOMAIN_HOLDS.append(check)


def shares_client_domain(server: Server) -> bool:
    """Whether ``server`` has no domain of its own while another server in service uses its client's domain: it must
    then be given no domain at all, because the only one there is belongs to the other server."""
    if server.client_id is None or server.domain:
        return False
    return client_domain_users(server.client_id).exclude(pk=server.pk).exists()


def _lock_for_domain(pk) -> tuple[Client | None, Server]:
    """Step 2b for a change of a server's own domain: the client, then all its servers by ascending id, so that which
    of them uses the client's domain cannot change meanwhile."""
    # guard: unscoped-ok: re-reads the client id of the server found through for_user, to lock clients first
    client_id = Server.objects.filter(pk=pk).values_list("client_id", flat=True).first()
    clients = _lock_clients([client_id])
    group = Q(pk=pk) if client_id is None else Q(pk=pk) | Q(client_id=client_id)
    # guard: unscoped-ok: the servers of the client just locked, for the one-server-per-domain rule
    servers = {row.pk: row for row in Server.objects.select_for_update(no_key=True).filter(group).order_by("pk")}
    server = servers.get(pk)
    if server is None:
        raise NotFound("This server no longer exists.", "not_found")
    if server.client_id != client_id:
        raise StaleVersion()
    return clients.get(client_id), server


def _check_server_domain(server: Server, client: Client | None, domain: str) -> None:
    """Whether ``server`` (locked with its client's other servers) may change to ``domain`` ("": its client's)."""
    for check in _DOMAIN_HOLDS:
        found = check(server)
        if found is not None:
            raise Conflict(*found)
    in_service = server.archived_at is None and server.status in DELIVERY_STATUSES
    if domain:
        # guard: unscoped-ok: a uniqueness check over every client; it answers only whether the domain is taken
        clients = Client.objects.filter(Q(domain=domain) | Q(domain__endswith="." + domain))
        labels = domain.split(".")
        parents = [".".join(labels[at:]) for at in range(len(labels))]
        # guard: unscoped-ok: the same check over every server
        servers = Server.objects.filter(Q(domain__in=parents) | Q(domain__endswith="." + domain)).exclude(pk=server.pk)
        if clients.exists() or servers.exists():
            raise Conflict("Another client or server has this domain, or a name under it.", "domain_taken")
        if not server.domain and in_service and client is not None:
            live = client.stage == Client.Stage.LIVE
            alone = not client_domain_users(client.pk).exclude(pk=server.pk).exists()
            source = client.business_source_id == server.pk
            if (alone and (live or server.installed_release_id is not None)) or (live and source):
                raise Conflict(
                    "This server serves the client's own domain. A domain of its own is for another server.",
                    "serves_client_domain",
                )
    elif in_service and client is not None and client_domain_users(client.pk).exclude(pk=server.pk).exists():
        raise Conflict(
            "Another of this client's servers uses the client's domain, so this one keeps a domain of its own.",
            "second_server",
        )


def host_hold_active(server: Server, now=None) -> bool:
    """Whether SSH jobs for ``server`` must still wait after a change of its address, pin or own domain (§2.1)."""
    return server.host_hold_until is not None and server.host_hold_until > (now or timezone.now())


def _tell_owners_host_change(
    server: Server, actor, *, old_fingerprint: str, reverted: bool, old_domain: str | None = None
) -> None:
    """Every change of a server's address, pin or own domain, and every revert, is told to all Owners at once (§2.1).
    Public values only: the label, the fingerprints, the domain (``old_domain``: None when it did not change) and the
    end of the hold; never an address in the subject."""
    label, who = server.label, getattr(actor, "email", "") or "the system"
    new_fingerprint, until = server.ssh_host_key_fingerprint, server.host_hold_until
    if reverted:
        subject = f"Server {label}: address and host key reverted"
        body = (
            f"{who} reverted the address and SSH host key of server {label} to the values in force before the hold. "
            f"The hold has ended. Host key now: {new_fingerprint or '(none)'}."
        )
    else:
        local = timezone.localtime(until).strftime("%Y-%m-%d %H:%M %Z")
        subject = f"Server {label}: address or host key changed"
        body = (
            f"{who} changed the address or SSH host key of server {label}. Host key: {old_fingerprint or '(none)'} -> "
            f"{new_fingerprint or '(none)'}. SSH jobs for this server wait until {local}. If you did not expect this, "
            "revert it in the panel now: any Owner can, during the hold."
        )
    if old_domain is not None:
        subject = f"Server {label}: domain {'reverted' if reverted else 'changed'}"
        body += f" The server's own domain: {old_domain or '(none)'} -> {server.domain or '(none)'}."
    transaction.on_commit(lambda: accounts.notify_owners(subject, body))


def _record_host_key_set(request, actor, server: Server, fields: list[str], old_fingerprint: str, *, reverted: bool):
    _record(
        "server.host_key_set",
        request,
        actor,
        target_type="server",
        target_id=server.pk,
        details={
            "fields": fields,
            "old_fingerprint": old_fingerprint,
            "new_fingerprint": server.ssh_host_key_fingerprint,
            "hold_until": server.host_hold_until,
            "reverted": reverted,
        },
    )


def _save_host(server: Server, fields: list[str]) -> None:
    try:
        with transaction.atomic():  # a savepoint: a domain taken meanwhile is a 409, not a broken transaction
            server.save(update_fields=fields)
    except IntegrityError:
        raise Conflict("Another client or server has this domain, or a name under it.", "domain_taken") from None


@audit.refusals("server.host_key_set", target_type="server", target_arg="server")
def set_host_key(actor, server: Server, *, changes: dict, version: int | None, request=None) -> Server:
    """Changes a server's address, SSH host-key fingerprint and/or own domain: ``servers.set_host_key`` (dangerous) and
    a fresh step-up, spent only on a change that would happen.

    The own domain has rules of its own (``_check_server_domain``), checked under the locks of the client and all its
    servers. An archived or decommissioned server may only give its domain up, so another one can have it.

    Every change starts a **1-hour hold** (design/phase-3.md §2.1): SSH jobs for the server wait until it ends, all
    Owners are told at once, and any Owner can revert during it (``revert_host_key``). When no hold is running, the
    values before this change become the revert target; a change during a hold (a chained change) keeps the target it
    had and starts a new hour. Changing back to an earlier value by this path is a change like any other."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, "servers.set_host_key")
        client, server = _lock_for_domain(server.pk) if "domain" in changes else (None, _lock_server(server.pk))
        _check_version(version, server.version)
        fields = _changed(server, changes, HOST_FIELDS)
        retired = server.archived_at is not None or server.status == Server.Status.DECOMMISSIONED
        if retired and (fields != ["domain"] or changes["domain"]):
            raise Conflict("An archived or decommissioned server's host cannot change.", "archived")
        if not fields:
            raise ValidationError({"non_field_errors": ["Nothing to change."]})
        old_domain = server.domain if "domain" in fields else None
        if old_domain is not None:
            _check_server_domain(server, client, changes["domain"])
        rbac.require_session(actor, request)
        accounts.require_step_up(_session(request), HOST_KEY_PURPOSE)
        now = timezone.now()
        old_fingerprint = server.ssh_host_key_fingerprint
        if not host_hold_active(server, now):
            server.host_prior_address, server.host_prior_fingerprint = server.address, old_fingerprint
            server.host_prior_domain = server.domain
        for name in fields:
            setattr(server, name, changes[name])
        server.host_hold_until = now + HOST_HOLD
        server.version += 1
        kept = ["host_hold_until", "host_prior_address", "host_prior_fingerprint", "host_prior_domain"]
        _save_host(server, [*fields, *kept, "version", "updated_at"])
        _record_host_key_set(request, actor, server, fields, old_fingerprint, reverted=False)
        _tell_owners_host_change(server, actor, old_fingerprint=old_fingerprint, reverted=False, old_domain=old_domain)
    return server


@audit.refusals("server.host_key_set", target_type="server", target_arg="server")
def revert_host_key(actor, server: Server, *, version: int | None, request=None) -> Server:
    """An Owner's instant revert during a hold (design/phase-3.md §2.1): restores the address, pin and own domain in
    force before the current hold began (``host_prior_*``) and ends the hold at once. The domain keeps its rules: when
    it may not go back, nothing is reverted and the hold goes on. It takes no values: restoring anything else
    (an intermediate pin of a chained change included) is a new change through ``set_host_key``, with a new hold.
    Owner only, with a fresh step-up; told to all Owners and audited like a change (``reverted``: true)."""
    with transaction.atomic():
        actor, _permissions = rbac.lock_actor(actor)
        if not rbac.is_owner(actor):
            raise Forbidden("Only an Owner can revert a change of a server's address or host key.", "owner_required")
        client, server = _lock_for_domain(server.pk)
        _check_version(version, server.version)
        if server.archived_at is not None or server.status == Server.Status.DECOMMISSIONED:
            raise Conflict("An archived or decommissioned server's host cannot change.", "archived")
        if not host_hold_active(server):
            raise Conflict("No change of this server's address or host key is on hold.", "no_host_hold")
        rbac.require_session(actor, request)
        accounts.require_step_up(_session(request), HOST_KEY_PURPOSE)
        old_fingerprint = server.ssh_host_key_fingerprint
        target = {
            "address": server.host_prior_address,
            "ssh_host_key_fingerprint": server.host_prior_fingerprint,
            "domain": server.host_prior_domain,
        }
        fields = _changed(server, target, HOST_FIELDS)
        old_domain = server.domain if "domain" in fields else None
        if old_domain is not None:
            _check_server_domain(server, client, target["domain"])
        for name in fields:
            setattr(server, name, target[name])
        server.host_hold_until = None
        server.version += 1
        _save_host(server, [*fields, "host_hold_until", "version", "updated_at"])
        _record_host_key_set(request, actor, server, fields, old_fingerprint, reverted=True)
        _tell_owners_host_change(server, actor, old_fingerprint=old_fingerprint, reverted=True, old_domain=old_domain)
    return server


@audit.refusals("servers.installed_set", target_type="server", target_arg="server")
def set_installed(actor, server: Server, *, release_id, version: int | None, request=None) -> Server:
    """Records which release runs on the server (``release_id``), or that none is known (None): servers.manage and the
    server's version; recording one also needs a release reader. Any recorded release is accepted, a withdrawn or
    alerted one included: this records reality (the server then shows ``installed_attention``)."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, "servers.manage")
        server = _lock_server(server.pk)
        release = _lock_release(permissions, release_id) if release_id is not None else None
        _check_version(version, server.version)
        if server.archived_at is not None:
            raise Conflict("Restore the server before recording what runs on it.", "archived")
        rbac.require_session(actor, request)
        previous = server.installed_release_id
        if previous == release_id:
            return server
        server.installed_release = release
        server.installed_recorded_at = timezone.now() if release is not None else None
        server.version += 1
        server.save(update_fields=["installed_release", "installed_recorded_at", "version", "updated_at"])
        before = str(previous) if previous else None
        if release is not None:
            _record(
                "servers.installed_set",
                request,
                actor,
                target_type="server",
                target_id=server.pk,
                details={"release_id": str(release.pk), "previous_release_id": before},
            )
        else:
            _record(
                "servers.installed_cleared",
                request,
                actor,
                target_type="server",
                target_id=server.pk,
                details={"previous_release_id": before},
            )
    return server


def update_eligibility(client: Client) -> Eligibility:
    """Whether ``client`` may receive updates today (decision 23): enforced by the deploy engine (PR 3f)."""
    return _update_eligibility(client)


def record_deployed(server_id, release_id) -> bool:
    """The deploy engine (PR 3f, default worker) records what a verified deployment left running: the server's
    installed release, as the system. True when it changed."""
    with transaction.atomic():
        server = _lock_server(server_id)
        if server.installed_release_id == release_id:
            return False
        previous = server.installed_release_id
        server.installed_release_id = release_id
        server.installed_recorded_at = timezone.now()
        server.version += 1
        server.save(update_fields=["installed_release", "installed_recorded_at", "version", "updated_at"])
        _record(
            "servers.installed_set",
            None,
            audit.SYSTEM,
            target_type="server",
            target_id=server.pk,
            details={"release_id": str(release_id), "previous_release_id": str(previous) if previous else None},
        )
    return True


def ready_after_verified_deploy(server_id, client_id, deployment_id) -> bool:
    """``provisioned`` → ``ready``, as the system, after the deploy engine verified a deployment of ``client_id`` to the
    server (decision 54). Nothing changes unless the server is still ``provisioned``, not archived, has an address and
    still belongs to that client, and the client is not archived. True when it moved."""
    with transaction.atomic():
        clients, server = _lock_with_client(server_id)
        client = clients.get(server.client_id)
        if (
            server.status != Server.Status.PROVISIONED
            or server.archived_at is not None
            or not server.address
            or server.client_id != client_id
            or client is None
            or client.status == Client.Status.ARCHIVED
        ):
            return False
        server.status = Server.Status.READY
        server.version += 1
        server.save(update_fields=["status", "version", "updated_at"])
        sources = _settle_sources(clients)  # a server in service now: the business-source rule runs, as on a hand edit
        _record(
            "servers.ready_after_deploy",
            None,
            audit.SYSTEM,
            target_type="server",
            target_id=server.pk,
            details={"deployment_id": str(deployment_id)},
        )
        _record_sources(None, sources)
    return True


# --- server cost (servers.costs) and maintenance (servers.manage) -----------------------------------------------------


@audit.refusals("servers.cost_updated", target_type="server", target_arg="server")
def set_cost(actor, server: Server, *, changes: dict, version: int | None, request=None) -> Server:
    """Sets or clears what a server costs (all three fields, or none): ``servers.costs``, with the server found through
    the caller's own server read permission (design/observability.md §7.3). The audit keeps field names only.

    Each change is also appended to the server's cost history (``ServerCostChange``, design/finance.md §1.6), in this
    transaction: in force from today (Cairo), with the provider and plan the server has now. A failure of either
    write leaves both unchanged."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, "servers.costs")
        server = _lock_server(server.pk)
        _check_version(version, server.version)
        if server.archived_at is not None:
            raise Conflict("Restore the server before editing it.", "archived")
        fields = _changed(server, changes, COST_FIELDS)
        rbac.require_session(actor, request)
        if not fields:
            return server
        for name in fields:
            setattr(server, name, changes[name])
        server.version += 1
        server.save(update_fields=[*fields, "version", "updated_at"])
        _append_cost_change(server, actor)
        _record(
            "servers.cost_updated",
            request,
            actor,
            target_type="server",
            target_id=server.pk,
            details={"fields": fields},
        )
    return server


def _append_cost_change(server: Server, actor) -> ServerCostChange:
    """The server's new cost, appended to its history (``server`` is locked, so the sequence cannot be taken twice)."""
    # guard: unscoped-ok: the history of the server this transaction holds locked
    newest = ServerCostChange.objects.filter(server=server).order_by("-sequence").values_list("sequence", flat=True)
    return ServerCostChange.objects.create(
        server=server,
        sequence=(newest.first() or 0) + 1,
        effective_on=cairo_day(timezone.now()),
        amount=server.cost_amount,
        currency=server.cost_currency,
        period=server.cost_period,
        provider=server.provider,
        plan=server.plan,
        changed_by=actor,
    )


def open_window(server: Server) -> MaintenanceWindow | None:
    # guard: unscoped-ok: the open window of a server the caller found through for_user or holds locked
    return MaintenanceWindow.objects.filter(server=server, ended_at__isnull=True).first()


def _close_window(server: Server, window: MaintenanceWindow, now, ended_by) -> None:
    window.ended_at = now
    window.ended_by = ended_by
    window.save(update_fields=["ended_at", "ended_by", "updated_at"])
    server.status = Server.Status.READY
    server.version += 1
    server.save(update_fields=["status", "version", "updated_at"])


@audit.refusals("servers.maintenance_started", target_type="server", target_arg="server")
def start_maintenance(actor, server: Server, *, reason: str, until, version: int | None, request=None) -> Server:
    """``ready`` → ``maintenance`` until ``until`` (at most 24 h away): ``servers.manage``, a written reason, the
    server's version. A window that starts within an hour of the last one's end needs an Owner, so maintenance cannot
    be renewed back to back to keep alerts muted (design/observability.md §6.2)."""
    reason = " ".join(str(reason or "").split())
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, "servers.manage")
        clients, server = _lock_with_client(server.pk)
        _check_version(version, server.version)
        if server.archived_at is not None:
            raise Conflict("Restore the server before editing it.", "archived")
        if server.status != Server.Status.READY:
            raise Conflict("Only a ready server can go into maintenance.", "not_ready")
        now = timezone.now()
        if not reason:
            raise ValidationError({"reason": ["Say why the server goes into maintenance."]})
        if until is None or until < now + MAINTENANCE_MIN or until > now + MAINTENANCE_MAX:
            raise ValidationError({"until": ["Between 5 minutes and 24 hours from now."]})
        # guard: unscoped-ok: the last window of the server this transaction holds locked
        last = MaintenanceWindow.objects.filter(server=server, ended_at__isnull=False).order_by("-ended_at").first()
        reentry = last is not None and now - last.ended_at < REENTRY_OWNER_ONLY
        if reentry and not rbac.is_owner(actor):
            raise Forbidden(
                "Maintenance ended less than an hour ago: only an Owner can start it again.", "owner_required"
            )
        rbac.require_session(actor, request)
        window = MaintenanceWindow.objects.create(
            server=server, started_at=now, planned_end=until, reason=reason[:200], started_by=actor
        )
        server.status = Server.Status.MAINTENANCE
        server.version += 1
        server.save(update_fields=["status", "version", "updated_at"])
        sources = _settle_sources(clients)  # the rule runs; a server in maintenance stays a candidate
        _record(
            "servers.maintenance_started",
            request,
            actor,
            target_type="server",
            target_id=server.pk,
            details={
                "window_id": str(window.pk),
                "planned_end": until.astimezone(UTC).isoformat(),
                "owner_reentry": reentry,
            },
        )
        _record_sources(request, sources)
    return server


@audit.refusals("servers.maintenance_ended", target_type="server", target_arg="server")
def end_maintenance(actor, server: Server, *, version: int | None, request=None) -> Server:
    """``maintenance`` → ``ready`` now: ``servers.manage`` and the server's version."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, "servers.manage")
        clients, server = _lock_with_client(server.pk)
        _check_version(version, server.version)
        window = open_window(server)
        if server.status != Server.Status.MAINTENANCE or window is None:
            raise Conflict("The server is not in maintenance.", "not_in_maintenance")
        rbac.require_session(actor, request)
        _close_window(server, window, timezone.now(), actor)
        sources = _settle_sources(clients)  # maintenance -> ready: the rule runs again
        _record(
            "servers.maintenance_ended",
            request,
            actor,
            target_type="server",
            target_id=server.pk,
            details={"window_id": str(window.pk), "expired": False},
        )
        _record_sources(request, sources)
    return server


def end_expired_maintenance(now=None) -> int:
    """Beat, every minute: every window past its planned end is closed by the system, and its server is ``ready``
    again, so the conditions that were muted alert on the next probe cycle. Returns how many ended."""
    now = now or timezone.now()
    # guard: unscoped-ok: system sweep over every open window that is due
    due_windows = MaintenanceWindow.objects.filter(ended_at__isnull=True, planned_end__lte=now)
    due = list(due_windows.values_list("pk", "server_id"))
    ended = 0
    for window_pk, server_pk in due:
        try:
            ended += _expire(window_pk, server_pk, now)
        except Exception:  # one window that fails must not keep the others open
            logger.exception("ending expired maintenance window %s failed; the next sweep tries again", window_pk)
    return ended


def _expire(window_pk, server_pk, now) -> int:
    with transaction.atomic():
        try:
            clients, server = _lock_with_client(server_pk)
        except StaleVersion:
            return 0  # moved between the read and the lock: the next sweep ends it
        # guard: unscoped-ok: the window of the server this transaction holds locked
        window = MaintenanceWindow.objects.filter(pk=window_pk, ended_at__isnull=True).first()
        if window is None or window.planned_end > now:
            return 0  # ended by hand meanwhile
        _close_window(server, window, now, None)
        sources = _settle_sources(clients)  # maintenance -> ready, as when it is ended by hand
        audit.record(
            "servers.maintenance_ended",
            actor=audit.SYSTEM,
            target_type="server",
            target_id=server.pk,
            details={"window_id": str(window.pk), "expired": True},
        )
        _record_sources(None, sources)
    return 1


def maintenance_hours(server_id, now=None, days: int = 7) -> float:
    """Hours of maintenance on a server in the last ``days`` days, an open window counted to its planned end."""
    now = now or timezone.now()
    since = now - timedelta(days=days)
    total = timedelta()
    # guard: unscoped-ok: system read of one server's windows (the excess rule)
    windows = MaintenanceWindow.objects.filter(server_id=server_id).filter(
        Q(ended_at__isnull=True) | Q(ended_at__gt=since)
    )
    for started, planned, ended in windows.values_list("started_at", "planned_end", "ended_at"):
        end = ended or planned
        total += max(timedelta(), end - max(started, since))
    return total.total_seconds() / 3600


# --- per-server SSH keys (ServerCredential, decision 25) --------------------------------------------------------------
#
# Written only by the Owner's host command ``ssh_key`` (run in the ssh-worker, the one process with SSH_KEK), by remote
# after a bootstrap or a first dry-run with a rotated key, by the expiry sweep, and by the ssh-worker when an Owner asks
# for a server's keys (deployments.ssh_keys): never in the web process. The private key is
# encrypted here at once and decrypted only for remote; no function returns it to anything else, and no audit event,
# log line or alert carries it (fingerprints only).

_CREDENTIAL_FIELD = ("fleet_servercredential", "private_ciphertext")


def _encrypted(row: ServerCredential) -> vault.EncryptedValue:
    return vault.EncryptedValue(row.private_key_version, bytes(row.private_nonce), bytes(row.private_ciphertext), "")


def _key_details(row: ServerCredential) -> dict:
    return {"credential_id": str(row.pk), "kind": row.kind, "fingerprint": row.fingerprint}


def active_ssh_key(server_id, kind: str) -> ServerCredential | None:
    """The server's usable key of ``kind`` (not rotated, not destroyed), or None. A system read for remote."""
    # guard: unscoped-ok: system read of one server's active key, for the ssh-worker and the host command
    return ServerCredential.objects.filter(
        server_id=server_id, kind=kind, rotated_at__isnull=True, destroyed_at__isnull=True
    ).first()


def ssh_private_key(row: ServerCredential) -> bytes:
    """The private key of ``row``, decrypted with SSH_KEK: for remote, in the ssh-worker only (elsewhere this raises
    ``vault.SshKekMissing``). A destroyed key has nothing left to decrypt."""
    if row.destroyed_at is not None:
        raise Conflict("This SSH key was destroyed.", "ssh_key_destroyed")
    return vault.decrypt_ssh(
        _encrypted(row), table=_CREDENTIAL_FIELD[0], row_id=str(row.pk), field=_CREDENTIAL_FIELD[1]
    )


def add_ssh_key(
    server_id,
    kind: str,
    *,
    public_key: str,
    fingerprint: str,
    private_key: bytes,
    replace: bool = False,
    actor: str = audit.HOST,
) -> ServerCredential:
    """Stores a newly generated key of ``kind`` for the server, encrypted with SSH_KEK: for the host command
    ``ssh_key`` and, when an Owner asks from the panel, the ssh-worker's ``make_keys`` (``actor`` = system).

    - ``ssh_edtech_ops``: refused while one is active unless ``replace`` (a rotation): the old row is then marked
      ``rotated_at`` and keeps its ciphertext until the new key passes a dry-run (``destroy_rotated_keys``) or the
      Owner destroys it.
    - ``ssh_bootstrap``: expires 24 h after issue. ``replace`` destroys an active one first (a retry needs a new key).
    Audited as ``actor``: ``server.ssh_key_generated`` or ``server.ssh_key_rotated``, fingerprints only."""
    if kind not in ServerCredential.Kind.values:
        raise ValueError(f"unknown key kind {kind!r}")
    with transaction.atomic():
        server = _lock_server(server_id)
        if server.archived_at is not None or server.status == Server.Status.DECOMMISSIONED:
            raise Conflict("An archived or decommissioned server gets no SSH key.", "archived")
        now = timezone.now()
        old = active_ssh_key(server.pk, kind)
        if old is not None and not replace:
            raise Conflict("This server already has an active key of this kind: rotate it instead.", "key_exists")
        if old is not None and kind in (ServerCredential.Kind.SSH_BOOTSTRAP,):
            _destroy(old, now, reason="replaced", actor=actor)
        elif old is not None:
            old.rotated_at = now
            old.save(update_fields=["rotated_at", "updated_at"])
        row = ServerCredential(
            server=server,
            kind=kind,
            public_key=public_key,
            fingerprint=fingerprint,
            expires_at=now + BOOTSTRAP_KEY_LIFETIME if kind in (ServerCredential.Kind.SSH_BOOTSTRAP,) else None,
        )
        row.full_clean(exclude=["private_key_version", "private_nonce", "private_ciphertext", "server"])
        value = vault.encrypt_ssh(
            private_key,
            table=_CREDENTIAL_FIELD[0],
            row_id=str(row.pk),
            field=_CREDENTIAL_FIELD[1],
            fingerprint=fingerprint,
        )
        row.private_key_version, row.private_nonce, row.private_ciphertext = (
            value.key_version,
            value.nonce,
            value.ciphertext,
        )
        # guard: unscoped-ok: the host command stores the key it generated for this server
        row.save(force_insert=True)
        if old is not None and kind in (ServerCredential.Kind.SSH_EDTECH_OPS,):
            ssh_event(
                "server.ssh_key_rotated",
                actor=actor,
                server_id=row.server_id,
                details={**_key_details(row), "previous_fingerprint": old.fingerprint},
            )
        else:
            ssh_event(
                "server.ssh_key_generated",
                actor=actor,
                server_id=row.server_id,
                details={**_key_details(row), "expires_at": row.expires_at},
            )
    return row


def _destroy(row: ServerCredential, now, *, reason: str, actor) -> None:
    row.private_nonce, row.private_ciphertext = b"", b""
    row.destroyed_at = now
    row.save(update_fields=["private_nonce", "private_ciphertext", "destroyed_at", "updated_at"])
    ssh_event(
        "server.ssh_key_destroyed",
        actor=actor,
        server_id=row.server_id,
        details={**_key_details(row), "reason": reason},
    )


DESTROY_REASONS = ("bootstrap_done", "expired", "replaced", "rotated", "owner")


def destroy_ssh_key(credential_id, *, reason: str, actor=audit.SYSTEM) -> bool:
    """Overwrites a key's ciphertext and marks it destroyed (SECURITY_AND_PERMISSIONS.md §3). False if it already was.
    ``reason`` is one of ``DESTROY_REASONS``."""
    if reason not in DESTROY_REASONS:
        raise ValueError(f"unknown reason {reason!r}")
    with transaction.atomic():
        # guard: unscoped-ok: system write on one key row (host command, remote, the expiry sweep)
        row = ServerCredential.objects.select_for_update(no_key=True).filter(pk=credential_id).first()
        if row is None or row.destroyed_at is not None:
            return False
        _destroy(row, timezone.now(), reason=reason, actor=actor)
    return True


def destroy_rotated_keys(server_id) -> int:
    """After a dry-run succeeded with a server's new edtech-ops key, its rotated predecessors are destroyed."""
    # guard: unscoped-ok: system read of one server's superseded keys
    ids = ServerCredential.objects.filter(
        server_id=server_id,
        kind=ServerCredential.Kind.SSH_EDTECH_OPS,
        rotated_at__isnull=False,
        destroyed_at__isnull=True,
    ).values_list("pk", flat=True)
    return sum(destroy_ssh_key(pk, reason="rotated") for pk in list(ids))


def destroy_expired_bootstrap_keys(now=None) -> int:
    """Beat, every 5 minutes: a bootstrap key past its 24 h is destroyed, whatever happened (WORKFLOWS.md §4). Needs no
    SSH_KEK: it only overwrites."""
    now = now or timezone.now()
    # guard: unscoped-ok: system sweep over bootstrap keys past their deadline
    ids = ServerCredential.objects.filter(
        kind=ServerCredential.Kind.SSH_BOOTSTRAP, destroyed_at__isnull=True, expires_at__lte=now
    ).values_list("pk", flat=True)
    return sum(destroy_ssh_key(pk, reason="expired") for pk in list(ids))


# --- the ssh-worker's outbox: recorded by the default worker (ARCHITECTURE.md §9) ------------------------------------

HOST_KEY_ALERT = "server.host_key_mismatch"


def ssh_event(
    action: str,
    *,
    actor: str,
    server_id,
    outcome: str = audit.SUCCESS,
    details: dict | None = None,
    alert_text: str = "",
    owners: tuple[str, str] | None = None,
) -> SshEvent:
    """What the ssh-worker did or refused, for the default ``worker`` to record (``chain_ssh_events``): the ssh-worker
    has no ``DATA_KEK``, so it never writes the audit chain, and no SMTP or Telegram. The details are checked against
    the audit catalog here, at once, so a row that would be refused later is never written. ``alert_text`` opens the
    critical host-key alert; ``owners`` (subject, body) is told to every Owner. Written in the caller's transaction;
    a task is sent at commit, and beat chains whatever is left every minute."""
    if action not in SshEvent.Action.values or actor not in SshEvent.Actor.values:
        raise ValueError(f"unknown ssh event {action!r} by {actor!r}")
    subject, body = owners or ("", "")
    row = SshEvent.objects.create(  # guard: unscoped-ok: the ssh-worker's own outbox row (a system write)
        action=action,
        actor=actor,
        server_ref=server_id,
        outcome=outcome,
        details=audit.clean_details(action, details, outcome),
        alert_text=alert_text,
        owners_subject=subject[:200],
        owners_body=body,
    )
    transaction.on_commit(_send_chain_task)
    return row


def _send_chain_task() -> None:
    from . import tasks

    try:
        tasks.chain_ssh_events.delay()
    except Exception:  # the broker is down: beat chains the row within a minute
        logger.warning("could not queue chain_ssh_events; beat will chain the SSH events")


def host_key_alert_dedupe(server_id, details: dict) -> str:
    """One open alert per server, reason and presented key: another key presented later is a new alert (and a new
    Telegram message), not a repeat of the first."""
    reason, presented = details.get("reason", ""), details.get("presented_fingerprint", "") or "none"
    return f"{HOST_KEY_ALERT}:server:{server_id}:{reason}:{presented}"[:200]


def _record_ssh_event(row: SshEvent) -> None:
    """One audit event per row, with the action's name written out (the audit call-site scan reads literal names)."""
    common = {
        "actor": row.actor,
        "target_type": "server",
        "target_id": row.server_ref,
        "outcome": row.outcome,
        "details": row.details,
    }
    if row.action in (SshEvent.Action.HOST_KEY_MISMATCH,):
        audit.record("server.host_key_mismatch", **common)
    elif row.action in (SshEvent.Action.SSH_KEY_GENERATED,):
        audit.record("server.ssh_key_generated", **common)
    elif row.action in (SshEvent.Action.SSH_KEY_ROTATED,):
        audit.record("server.ssh_key_rotated", **common)
    elif row.action in (SshEvent.Action.SSH_KEY_DESTROYED,):
        audit.record("server.ssh_key_destroyed", **common)
    elif row.action in (SshEvent.Action.COMMAND_RUN,):
        audit.record("remote.command_run", **common)
    elif row.action in (SshEvent.Action.BOOTSTRAP_RUN,):
        audit.record("remote.bootstrap_run", **common)
    elif row.action in (SshEvent.Action.PREPARE_RUN,):
        audit.record("remote.prepare_run", **common)
    elif row.action in (SshEvent.Action.PREPARE_FINISHED,):
        audit.record("server.prepare_finished", **common)
    elif row.action in (SshEvent.Action.PREPARE_KEY_LEFT,):
        audit.record("server.prepare_key_left", **common)
    elif row.action in (SshEvent.Action.ENDPOINTS_FINISHED,):
        audit.record("server.endpoints_finished", **common)
    else:  # a value the model does not allow: never dropped silently
        raise ValueError(f"unknown ssh event {row.action!r}")


PREPARE_FAILED_ALERT = "server.prepare_failed"  # GAP 4: a prepare that failed (warning; a later ok resolves it)
PREPARE_KEY_ALERT = "server.prepare_root_key_left"  # GAP 4: the panel's root key is still on the server (critical)
PREPARED = "server.prepared"  # the inbox message of a prepare that ended ok (no problem: alerts.tell)
PREPARE_ACTIONS = (SshEvent.Action.PREPARE_FINISHED, SshEvent.Action.PREPARE_KEY_LEFT)


def prepare_alert_dedupe(kind: str, server_id) -> str:
    return f"{kind}:server:{server_id}"


def _prepare_alert(row: SshEvent) -> None:
    """GAP 4: a failed prepare opens the warning, a key left on the server the critical alert; a prepare that ended
    ``ok`` (the key removed and refused) resolves both. Only the job's state decides, never free text."""
    state = row.details.get("state") if isinstance(row.details, dict) else None
    if row.action in (SshEvent.Action.PREPARE_KEY_LEFT,):
        alerts.open_alert(
            PREPARE_KEY_ALERT,
            Severity.CRITICAL,
            subject_type=Subject.SERVER,
            subject_id=row.server_ref,
            text=row.alert_text or "The panel's root key is still on a prepared server.",
            dedupe=prepare_alert_dedupe(PREPARE_KEY_ALERT, row.server_ref),
        )
    elif state == "failed":
        alerts.open_alert(
            PREPARE_FAILED_ALERT,
            Severity.WARNING,
            subject_type=Subject.SERVER,
            subject_id=row.server_ref,
            text=row.alert_text or "Preparing a server failed.",
            dedupe=prepare_alert_dedupe(PREPARE_FAILED_ALERT, row.server_ref),
        )
    elif state == "ok":
        alerts.resolve_alert(prepare_alert_dedupe(PREPARE_FAILED_ALERT, row.server_ref))
        alerts.resolve_alert(prepare_alert_dedupe(PREPARE_KEY_ALERT, row.server_ref))
        _tell_prepared(row)


def _tell_prepared(row: SshEvent) -> None:
    """Once per prepare, whatever its outbox row goes through."""
    # guard: unscoped-ok: the label of the server the event is about (a system read)
    label = Server.objects.filter(pk=row.server_ref).values_list("label", flat=True).first()
    if label is None:
        return
    alerts.tell(
        PREPARED,
        subject_type=Subject.SERVER,
        subject_id=row.server_ref,
        text=f"Server {label} is prepared. The setup finished without a problem.",
        dedupe=f"{PREPARED}:prepare:{row.details.get('prepare_id') or row.pk}",
        link=f"/fleet/servers/{row.server_ref}/status",
    )


ENDPOINTS_FAILED_ALERT = "server.endpoints_failed"  # GAP 15: a panel-endpoints set that failed (warning)


def _endpoints_alert(row: SshEvent) -> None:
    """GAP 15: a failed ``set`` opens the warning; a ``set`` that ended done resolves it. A ``show`` changes nothing
    here. Only the job's action and state decide, never free text."""
    details = row.details if isinstance(row.details, dict) else {}
    if details.get("action") != "set":
        return
    dedupe = prepare_alert_dedupe(ENDPOINTS_FAILED_ALERT, row.server_ref)
    if details.get("state") == "failed":
        alerts.open_alert(
            ENDPOINTS_FAILED_ALERT,
            Severity.WARNING,
            subject_type=Subject.SERVER,
            subject_id=row.server_ref,
            text=row.alert_text or "Updating a server's panel endpoints failed.",
            dedupe=dedupe,
        )
    elif details.get("state") == "done":
        alerts.resolve_alert(dedupe)


def chain_ssh_events(limit: int = 500) -> int:
    """The default worker (beat every minute, and a task the ssh-worker sends at commit): each pending row becomes
    its audit event, its alert and its Owner notice, in one transaction per row, oldest first. A row that fails stays
    pending for the next run and does not hold up the others."""
    # guard: unscoped-ok: system sweep over the ssh-worker's pending outbox rows
    ids = list(SshEvent.objects.filter(chained_at__isnull=True).values_list("pk", flat=True)[:limit])
    done = 0
    for pk in ids:
        try:
            done += _chain_one(pk)
        except Exception:
            logger.exception("could not record SSH event %s; it stays pending", pk)
    return done


def _chain_one(pk) -> int:
    with transaction.atomic(), audit.batch():
        # guard: unscoped-ok: one pending outbox row, locked; another worker chaining it skips it
        row = SshEvent.objects.select_for_update(skip_locked=True).filter(pk=pk, chained_at__isnull=True).first()
        if row is None:
            return 0
        if row.action in PREPARE_ACTIONS:
            _prepare_alert(row)
        elif row.action in (SshEvent.Action.ENDPOINTS_FINISHED,):
            _endpoints_alert(row)
        elif row.alert_text:
            alerts.open_alert(
                HOST_KEY_ALERT,
                Severity.CRITICAL,
                subject_type=Subject.SERVER,
                subject_id=row.server_ref,
                text=row.alert_text,
                dedupe=host_key_alert_dedupe(row.server_ref, row.details),
            )
        row.chained_at = timezone.now()
        row.save(update_fields=["chained_at", "updated_at"])
        _record_ssh_event(row)
        if row.owners_subject:
            subject, body = row.owners_subject, row.owners_body
            transaction.on_commit(lambda: accounts.notify_owners(subject, body))
    return 1
