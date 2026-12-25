"""The run's steps while deploy.sh still runs (DR1), so the deployment page can tick them off. Display only.

``remote.deploy_jobs.run`` hands :meth:`LiveSteps.feed` to ``remote.services.deploy``; the SSH client calls it with
each piece of stdout as it arrives. ``feed`` only puts the piece on an in-memory queue. A daemon thread of its own, on
its own database connection, cuts whole lines, parses them with the parser of the final result (``deployments.exitmap``:
step name, status, exit code and duration) and saves the new steps (``deployments.save_live_steps``).

**It can never change a run.** The SSH client's own buffer, the outcome and the result are untouched: nothing here is
read back. ``feed`` and ``close`` never wait for the parsing or the database. An error of any kind is logged by its
type and ignored; after ``MAX_FAILURES`` the thread gives up and the steps show at the end, as before. When the run
ends, ``deployments.record_run`` replaces whatever was saved here with the steps of the whole output, in its own
transaction; a save that comes later finds the deployment no longer ``running`` and writes nothing.

**No raw output leaves this module's memory**: a line may hold anything, the registry password included, so none is
stored, logged or put into an error."""

from __future__ import annotations

import logging
import queue
import threading
from contextlib import suppress

from django.db import connections

from deployments import services as deployments

logger = logging.getLogger(__name__)

MAX_BYTES = 1024 * 1024  # of output looked at live; deploy.sh prints a few KB
MAX_PARTIAL = 64 * 1024  # an unfinished line longer than this is no step line
RETRY_SECONDS = 2
MAX_FAILURES = 5


class LiveSteps:
    def __init__(self, deployment_id):
        self._deployment_id = deployment_id
        self._pieces: queue.SimpleQueue[bytes | None] = queue.SimpleQueue()  # put() never waits
        self._thread: threading.Thread | None = None
        self._fed = 0
        self._closed = False

    def feed(self, data: bytes) -> None:
        """Called by the SSH client, inside its event loop."""
        if self._closed or self._fed >= MAX_BYTES:
            return
        self._fed += len(data)
        self._pieces.put(data)
        if self._thread is None:
            self._thread = threading.Thread(target=self._work, name="live-steps", daemon=True)
            self._thread.start()

    def close(self) -> None:
        """The run ended: stop. Never waits for the thread."""
        self._closed = True
        self._pieces.put(None)

    def _work(self) -> None:
        try:
            self._save_steps()
        except Exception as exc:  # the type only: the text could quote a line
            logger.warning("deployment %s: live steps stopped (%s)", self._deployment_id, type(exc).__name__)
        finally:
            with suppress(Exception):
                connections.close_all()  # this thread's own connection

    def _save_steps(self) -> None:
        partial, waiting, saved, failures = b"", [], 0, 0
        while not self._closed and saved < deployments.MAX_STEPS:
            try:
                # guard: unscoped-ok: an in-memory queue, not a queryset
                piece = self._pieces.get(timeout=RETRY_SECONDS if waiting else None)
            except queue.Empty:
                piece = b""  # nothing new: try the failed save again
            if piece is None:
                return
            lines, newline, rest = (partial + piece).rpartition(b"\n")
            partial = rest
            if len(partial) > MAX_PARTIAL:
                return
            if newline:
                waiting += deployments.parse_steps(lines.decode("utf-8", errors="replace").splitlines())
                waiting = waiting[: deployments.MAX_STEPS - saved]
            if not waiting:
                continue
            try:
                running = deployments.save_live_steps(self._deployment_id, saved, waiting)
            except Exception as exc:  # a busy row or a database error: ignored
                failures += 1
                logger.warning("deployment %s: a live step was not saved (%s)", self._deployment_id, type(exc).__name__)
                if failures >= MAX_FAILURES:
                    return
                continue
            if not running:
                return
            saved, waiting = saved + len(waiting), []
