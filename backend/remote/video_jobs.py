"""The ssh-worker's task for a client's library at the video service (``video.library_jobs``), on the ``ssh`` queue: it
opens no SSH, but this is the only process that has the service's account credential.

The argument is the job's id, nothing else; no result. ``video.library_jobs`` claims the job, once, and keeps what
happened. Nothing here retries: a person asks again."""

from __future__ import annotations

import logging

from celery import shared_task

from video import services as video

from . import vstream

logger = logging.getLogger(__name__)

SOFT_LIMIT = 180  # a stuck service holds up the deploys behind it no longer than this
Result = video.library_jobs.Result


class _Work:
    """One job's calls. ``sent``: a create or a change is under way, so an error from here on may leave it made."""

    def __init__(self, claim):
        self.claim = claim
        self.sent = False
        self.before: dict | None = None

    def run(self) -> Result:
        return {"create": self.create, "check": self.check, "apply": self.apply}[self.claim.action]()

    def create(self) -> Result:
        name = self.claim.name
        found = vstream.libraries_named(name)
        if found:  # never a second one: a person decides whether it is this client's
            return Result("library_exists", library_uuid=found[0] if len(found) == 1 else None)
        self.sent = True
        made = vstream.create_library(name, video.library_jobs.wanted(self.claim.domains))
        return Result(library_uuid=made.id, after=made.settings)

    def check(self) -> Result:
        return Result(after=vstream.library(self.claim.library_uuid).settings)

    def apply(self) -> Result:
        self.before = vstream.library(self.claim.library_uuid).settings
        if video.library_jobs.protected(self.before, self.claim.domains):
            return Result(before=self.before, after=self.before)
        wanted = video.library_jobs.wanted(self.claim.domains)
        self.sent = True
        after = vstream.update_library(
            self.claim.library_uuid, {name: wanted[name] for name in video.library_jobs.PROTECTION}
        )
        return Result(before=self.before, after=after.settings)


@shared_task(ignore_result=True, soft_time_limit=SOFT_LIMIT, time_limit=SOFT_LIMIT + 60)
def run(job_id: str) -> None:
    claim = video.library_jobs.claim(job_id)
    if claim is None:
        return
    work = _Work(claim)
    try:
        result = work.run()
    except vstream.ServiceError as exc:
        result = Result(exc.code, unsure=work.sent and exc.unsure, before=work.before)
    except Exception as exc:  # the soft time limit or a worker error: never assumed done
        logger.error("video library job %s stopped in the worker (%s)", job_id, type(exc).__name__)
        result = Result("worker_error", unsure=work.sent, before=work.before)
    video.library_jobs.record(job_id, result)
