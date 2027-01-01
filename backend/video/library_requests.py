"""The person's side of a library's jobs (``video.library_jobs`` has the rules): asking for one, and reading the newest.

Creating a library, applying its settings, connecting it, and the setup that does all of it, need
``video.manage`` and the step-up ``video.client``. A check changes nothing, so it needs ``video.manage`` alone. Reading
a job needs ``video.view``. Nothing here calls the service."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from audit import services as audit
from rbac import services as rbac

from . import library_jobs, library_setup, services
from .exceptions import Conflict, Invalid, NotFound
from .models import MANAGE, VIEW, VideoLibraryJob, VideoLibraryKey

logger = logging.getLogger(__name__)
A = VideoLibraryJob.Action


@dataclass(frozen=True)
class Latest:
    """``library_uuid``: the library linked now; None: none. ``connected_at``: when its webhook was last pointed at the
    client's server. ``server``: the line a person runs on the client's server, with no secret in it; None without a
    library or a domain. ``connection``, ``old_key``, ``old_key_since``: ``library_setup.connection``."""

    library_version: int
    job: VideoLibraryJob | None
    library_uuid: uuid.UUID | None = None
    connected_at: datetime | None = None
    server: dict | None = None
    connection: library_setup.Connection | None = None
    old_key: VideoLibraryKey | None = None
    old_key_since: datetime | None = None


@audit.refusals("video.library_job_requested", target_type="client")
def may_request(actor, *, request=None) -> None:
    services._require(rbac.effective_permissions(actor), MANAGE)


def _send(job) -> None:
    """By name: this app never imports ``remote``. The id only."""
    from celery import current_app

    try:
        task = library_setup.TASK if job.action in library_setup.ACTIONS else library_jobs.TASK
        current_app.send_task(task, args=[str(job.pk)])
    except Exception:  # the broker is down: nothing ran, and the tick ends the job at its deadline
        logger.warning("could not queue video library job %s", job.pk)


@audit.refusals("video.library_job_requested", target_type="client")
def request_job(actor, client_id, *, action: str, version: int | None, library_key: str = "", request=None) -> Latest:
    """``library_key`` (setup, rotate): the key of the client's own library, which an Owner pasted. It is sealed here to
    the ssh-worker, and an error never repeats it."""
    with services._changing(actor, client_id) as (actor, client):
        services._writable(client)
        before = services._detail(actor, MANAGE, client)
        services._check_version(version, before.library_version)
        library_jobs.refuse_if_active(client)
        if action == A.CREATE and before.library is not None:
            raise Conflict("This client has a library. Unlink it first.", "already_linked")
        if action not in (A.CREATE, A.SETUP) and before.library is None:
            raise NotFound("This client has no library.", "not_linked")
        domains = library_jobs.domains_of(client)
        if library_key:
            services._owner_only(actor, "Only an Owner can add the library's key.")
            if not library_setup.KEY_FORM.fullmatch(library_key):
                raise Invalid("This is not a key of the video service.", "invalid_library_key")
        if action == A.CHECK:
            rbac.require_session(actor, request)
        else:
            services._confirm(actor, request, services.CLIENT_PURPOSE)
        job = VideoLibraryJob(
            client=client,
            action=action,
            requested_by=actor,
            name=client.slug,
            domains=domains,
            colour=library_jobs.colour_of(client),
            library_uuid=before.library.library_uuid if before.library else None,
            deadline=timezone.now() + library_jobs.QUEUE_LIMIT,
        )
        if action in library_setup.ACTIONS:
            job.steps = library_setup.first_steps(before.library is not None)
        if library_key and not library_setup.seal(job, library_key):
            raise Conflict("The panel's worker is not ready for a key yet. Try again in a minute.", "worker_not_ready")
        job.save(force_insert=True)
        audit.record(
            "video.library_job_requested",
            actor=actor,
            target_type="client",
            target_id=client.pk,
            request=request,
            details={"job_id": str(job.pk), "action": action, "pasted": bool(library_key)},
        )
        transaction.on_commit(lambda: _send(job))
        return _latest(before, job)


@audit.refusals("video.old_key_deleted", target_type="client")
def may_confirm(actor, *, request=None) -> None:
    services._require(rbac.effective_permissions(actor), MANAGE)


@audit.refusals("video.old_key_deleted", target_type="client")
def old_key_deleted(actor, client_id, *, version: int | None, request=None) -> Latest:
    """A person deleted the older key at the service, which the panel cannot do or see."""
    with services._changing(actor, client_id) as (actor, client):
        before = services._detail(actor, MANAGE, client)
        services._check_version(version, before.library_version)
        found = _latest(before, None)
        if found.old_key is None:
            raise Conflict("No older key is left to delete.", "no_old_key")
        services._confirm(actor, request, services.CLIENT_PURPOSE)
        found.old_key.deleted_at, found.old_key.deleted_by = timezone.now(), actor
        found.old_key.save()
        audit.record(
            "video.old_key_deleted",
            actor=actor,
            target_type="client",
            target_id=client.pk,
            request=request,
            details={"library_ref": str(found.library_uuid), "fingerprint": found.old_key.fingerprint},
        )
    return latest(actor, client_id)


def latest(actor, client_id) -> Latest:
    found = services.detail(actor, client_id)
    jobs = VideoLibraryJob.objects.for_user(actor, VIEW).filter(client=found.client)
    return _latest(found, jobs.first())  # newest first


def _latest(found, job) -> Latest:
    if found.library is None:
        return Latest(found.library_version, job)
    library_uuid = found.library.library_uuid
    since = library_jobs.connected_at(found.client.pk, library_uuid)
    shown = library_setup.connection(found.client.pk, library_uuid)
    return Latest(found.library_version, job, library_uuid, since, _server(found), *shown)


def _server(found) -> dict | None:
    try:
        domains = library_jobs.domains_of(found.client)
    except Invalid:
        return None
    return {"command": library_jobs.server_command(found.library.library_uuid, domains)}
