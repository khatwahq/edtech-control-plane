"""The person's side of a library's jobs (``video.library_jobs`` has the rules): asking for one, and reading the newest.

Creating a library, applying its settings and connecting it need ``video.manage`` and the step-up ``video.client``. A
check changes nothing, so it needs ``video.manage`` alone. Reading a job needs ``video.view``. Nothing here calls the
service."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from audit import services as audit
from rbac import services as rbac

from . import library_jobs, services
from .exceptions import Conflict, Invalid, NotFound
from .models import MANAGE, VIEW, VideoLibraryJob

logger = logging.getLogger(__name__)
A = VideoLibraryJob.Action


@dataclass(frozen=True)
class Latest:
    """``library_uuid``: the library linked now; None: none. ``connected_at``: when its webhook was last pointed at the
    client's server. ``server``: the line a person runs on the client's server, with no secret in it; None without a
    library or a domain."""

    library_version: int
    job: VideoLibraryJob | None
    library_uuid: uuid.UUID | None = None
    connected_at: datetime | None = None
    server: dict | None = None


@audit.refusals("video.library_job_requested", target_type="client")
def may_request(actor, *, request=None) -> None:
    services._require(rbac.effective_permissions(actor), MANAGE)


def _send(job_id) -> None:
    """By name: this app never imports ``remote``. The id only."""
    from celery import current_app

    try:
        current_app.send_task(library_jobs.TASK, args=[str(job_id)])
    except Exception:  # the broker is down: nothing ran, and the tick ends the job at its deadline
        logger.warning("could not queue video library job %s", job_id)


@audit.refusals("video.library_job_requested", target_type="client")
def request_job(actor, client_id, *, action: str, version: int | None, request=None) -> Latest:
    with services._changing(actor, client_id) as (actor, client):
        services._writable(client)
        before = services._detail(actor, MANAGE, client)
        services._check_version(version, before.library_version)
        library_jobs.refuse_if_active(client)
        if action == A.CREATE and before.library is not None:
            raise Conflict("This client has a library. Unlink it first.", "already_linked")
        if action != A.CREATE and before.library is None:
            raise NotFound("This client has no library.", "not_linked")
        domains = library_jobs.domains_of(client)
        if action == A.CHECK:
            rbac.require_session(actor, request)
        else:
            services._confirm(actor, request, services.CLIENT_PURPOSE)
        job = VideoLibraryJob.objects.create(  # guard: unscoped-ok: a write on the locked client
            client=client,
            action=action,
            requested_by=actor,
            name=client.slug,
            domains=domains,
            colour=library_jobs.colour_of(client),
            library_uuid=before.library.library_uuid if before.library else None,
            deadline=timezone.now() + library_jobs.QUEUE_LIMIT,
        )
        audit.record(
            "video.library_job_requested",
            actor=actor,
            target_type="client",
            target_id=client.pk,
            request=request,
            details={"job_id": str(job.pk), "action": action},
        )
        transaction.on_commit(lambda: _send(job.pk))
        return _latest(before, job)


def latest(actor, client_id) -> Latest:
    found = services.detail(actor, client_id)
    jobs = VideoLibraryJob.objects.for_user(actor, VIEW).filter(client=found.client)
    return _latest(found, jobs.first())  # newest first


def _latest(found, job) -> Latest:
    if found.library is None:
        return Latest(found.library_version, job)
    library_uuid = found.library.library_uuid
    since = library_jobs.connected_at(found.client.pk, library_uuid)
    return Latest(found.library_version, job, library_uuid, since, _server(found))


def _server(found) -> dict | None:
    try:
        domains = library_jobs.domains_of(found.client)
    except Invalid:
        return None
    return {"command": library_jobs.server_command(found.library.library_uuid, domains)}
