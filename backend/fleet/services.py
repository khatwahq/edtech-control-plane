"""Writes to clients, contacts and servers (DATA_MODEL.md, "fleet"; SECURITY_AND_PERMISSIONS.md §6.3).

Every write runs in one transaction, in the global lock order (DEVELOPMENT.md, "Lock order"):

1. the actor's account row (``rbac.services.lock_actor``), and the actor's permissions recomputed under it;
2b. fleet rows: ``Client`` rows by ascending id, then the ``Server`` row (``FOR NO KEY UPDATE``); a contact is written
   only under its client's row;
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
from collections.abc import Iterable
from datetime import UTC, timedelta

from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounts import services as accounts
from audit import services as audit
from rbac import services as rbac
from releases.models import RELEASE_READERS, Release

from .exceptions import Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .models import CLIENT_READERS, IN_SERVICE, Client, ClientContact, MaintenanceWindow, Server, in_service_server_ids

HOST_KEY_PURPOSE = "servers.set_host_key"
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
)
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
HOST_FIELDS = ("address", "ssh_host_key_fingerprint")  # after 'planned', only servers.set_host_key changes these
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


def _check_domain(domain: str | None, client_pk=None) -> None:
    """A domain belongs to one client (a partial unique index backs this; the check gives the readable 409)."""
    if not domain:
        return
    # guard: unscoped-ok: a uniqueness check over every client; it answers only whether the domain is taken
    if Client.objects.filter(domain=domain).exclude(pk=client_pk).exists():
        raise Conflict("Another client has this domain.", "domain_taken")


@audit.refusals("clients.created", target_type="client")
def create_client(actor, *, data: dict, request=None) -> Client:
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
            details={"fields": sorted(data)},
        )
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
        _check_dates(
            {
                name: changes.get(name, getattr(client, name))
                for name in ("contract_start", "contract_end", "support_until")
            }
        )
        fields = _changed(client, changes, CLIENT_FIELDS)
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
                "clients.updated", request, actor, target_type="client", target_id=client.pk, details={"fields": fields}
            )
    return client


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
        client.status = Client.Status.ARCHIVED if archive else Client.Status.ACTIVE
        client.version += 1
        client.save(update_fields=["status", "version", "updated_at"])
        if archive:
            _record("clients.archived", request, actor, target_type="client", target_id=client.pk)
        else:
            _record("clients.restored", request, actor, target_type="client", target_id=client.pk)
    return client


@audit.refusals("clients.archived", target_type="client", target_arg="client")
def archive_client(actor, client: Client, *, version: int | None, request=None) -> Client:
    return _set_client_status(actor, client, version, request, archive=True)


@audit.refusals("clients.restored", target_type="client", target_arg="client")
def restore_client(actor, client: Client, *, version: int | None, request=None) -> Client:
    return _set_client_status(actor, client, version, request, archive=False)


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
        if host_fields and server.status != Server.Status.PLANNED:
            raise Forbidden(
                "Once a server is provisioned, only servers.set_host_key changes its address or host key.",
                "host_key_permission_required",
            )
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


@audit.refusals("servers.host_key_changed", target_type="server", target_arg="server")
def set_host_key(actor, server: Server, *, changes: dict, version: int | None, request=None) -> Server:
    """Changes a server's address and/or SSH host-key fingerprint: ``servers.set_host_key`` (dangerous) and a fresh
    step-up, spent only on a change that would happen."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions, "servers.set_host_key")
        server = _lock_server(server.pk)
        _check_version(version, server.version)
        if server.archived_at is not None or server.status == Server.Status.DECOMMISSIONED:
            raise Conflict("An archived or decommissioned server's host cannot change.", "archived")
        fields = _changed(server, changes, HOST_FIELDS)
        if not fields:
            raise ValidationError({"non_field_errors": ["Nothing to change."]})
        rbac.require_session(actor, request)
        accounts.require_step_up(_session(request), HOST_KEY_PURPOSE)
        for name in fields:
            setattr(server, name, changes[name])
        server.version += 1
        server.save(update_fields=[*fields, "version", "updated_at"])
        _record(
            "servers.host_key_changed",
            request,
            actor,
            target_type="server",
            target_id=server.pk,
            details={"fields": fields},
        )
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


# --- server cost (servers.costs) and maintenance (servers.manage) -----------------------------------------------------


@audit.refusals("servers.cost_updated", target_type="server", target_arg="server")
def set_cost(actor, server: Server, *, changes: dict, version: int | None, request=None) -> Server:
    """Sets or clears what a server costs (all three fields, or none): ``servers.costs``, with the server found through
    the caller's own server read permission (design/observability.md §7.3). The audit keeps field names only."""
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
        _record(
            "servers.cost_updated",
            request,
            actor,
            target_type="server",
            target_id=server.pk,
            details={"fields": fields},
        )
    return server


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
