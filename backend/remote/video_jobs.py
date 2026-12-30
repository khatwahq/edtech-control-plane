"""The ssh-worker's task for a client's library at the video service (``video.library_jobs``), on the ``ssh`` queue: it
opens no SSH, but this is the only process that has the service's account credential.

The argument is the job's id, nothing else; no result. ``video.library_jobs`` claims the job, once, and keeps what
happened. Nothing here retries: a person asks again."""

from __future__ import annotations

import logging
from dataclasses import replace

from celery import shared_task

from video import services as video

from . import vstream

logger = logging.getLogger(__name__)

SOFT_LIMIT = 180  # a stuck service holds up the deploys behind it no longer than this
jobs = video.library_jobs
Result = jobs.Result


class _Work:
    """One job's calls. ``sent``: a create or a change is under way, so an error from here on may leave it made."""

    def __init__(self, claim):
        self.claim = claim
        self.sent = False
        self.before: dict | None = None

    def run(self) -> Result:
        steps = {"create": self.create, "check": self.check, "apply": self.apply, "connect": self.connect}
        return steps[self.claim.action]()

    def _change(self, library_id) -> dict:
        """Sends every setting an apply sends, and gives back what the answer held."""
        wanted = jobs.wanted(self.claim)
        self.sent = True
        sent = {name: wanted[name] for name in jobs.applied(self.claim.connected)}
        return vstream.update_library(library_id, sent).settings

    def create(self) -> Result:
        name = self.claim.name
        found = vstream.libraries_named(name)
        if found:  # never a second one: a person decides whether it is this client's
            return Result("library_exists", library_uuid=found[0] if len(found) == 1 else None)
        self.sent = True
        made = vstream.create_library(name, jobs.protection(self.claim.domains))
        try:  # a create has no field for the player
            return Result(library_uuid=made.id, after=self._change(made.id))
        except vstream.ServiceError:  # the library is there and protected: linked all the same, and said so
            return Result(jobs.NOT_SET_UP, library_uuid=made.id, after=made.settings)

    def check(self) -> Result:
        return Result(after=vstream.library(self.claim.library_uuid).settings)

    def apply(self) -> Result:
        self.before = vstream.library(self.claim.library_uuid).settings
        if jobs.all_right(self.before, self.claim, self.claim.connected):
            return Result(before=self.before, after=self.before)
        return Result(before=self.before, after=self._change(self.claim.library_uuid))

    def connect(self) -> Result:
        """The test message goes last: the service signs it, and the client's server checks the signature. Whether
        it was sent is kept beside what the change did (``record`` judges that first); asking again is safe."""
        done = self.apply()
        try:
            vstream.send_test_webhook(self.claim.library_uuid)
        except vstream.ServiceError as exc:
            if exc.unsure:  # it may have been sent
                return replace(done, test_code="test_unsure")
            refused = exc.code in (vstream.UNAUTHORIZED, vstream.NOT_CONFIGURED)  # asking again cannot help
            return replace(done, test_sent=False, test_code="test_refused" if refused else "test_not_sent")
        return replace(done, test_sent=True)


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
