"""The ssh-worker's task that sets a client's video library up from start to end (``video.library_setup`` has the rules
and keeps what happened), on the ``ssh`` queue: the library at the service, then its values on the client's servers over
SSH, then the webhook and a test message.

The argument is the job's id, nothing else; no result. **The secrets** (the library's key, its webhook secret and its
signing pair) are in this process's memory for the length of the job: they go to the client's servers on stdin and into
no row, log, error, argument or result. Nothing here retries: a person asks again, and the job looks before it acts."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

from celery import shared_task

from vault import services as vault
from video import services as video

from . import actions, services, vstream

logger = logging.getLogger(__name__)

SOFT_LIMIT = 60 * 60  # several servers, one after the other; each thing the job does has its own, shorter limit
jobs, setup = video.library_jobs, video.library_setup
DISPATCH_REJECTED = 126

UNREACHABLE, LOST, CONFIG = "unreachable", "lost", "config"
# A server's own words, as the panel says them. Every one means: nothing was changed, or the old values are back.
_FROM_SERVER = {
    "new_secrets_needed", "deploy_running", "unfinished_deploy", "not_healthy_before", "write_failed",
    "library_differs", "other_domain", "wrong_client", CONFIG,
}  # fmt: skip


class _Stop(Exception):
    """A step ended the job with a code."""

    def __init__(self, code: str, needs: str = ""):
        super().__init__(code)
        self.code, self.needs = code, needs


@dataclass(frozen=True, repr=False)
class _Secrets:
    webhook_secret: str
    signing_key_id: str | None
    signing_secret: str | None

    def items(self):
        found = {"webhook_secret": self.webhook_secret, "signing_key_id": self.signing_key_id,
                 "signing_secret": self.signing_secret}  # fmt: skip
        return [(name, value) for name, value in found.items() if value is not None]


@dataclass(frozen=True)
class Answer:
    status: str
    reason: str
    library: str = ""
    site: str = ""
    staff: str = ""
    ready: bool = False
    prints: dict = field(default_factory=dict)


def parse_answer(outcome, action: str, request_id: str) -> Answer | None:
    """The answer to this very request, or None. It holds no secret, and nothing of it is logged."""
    try:
        data = json.loads(outcome.lines[-1])
        if (data["step"], data["action"], data["request_id"]) != ("video-install", action, request_id):
            return None
        if type(data["exit_code"]) is not int or data["exit_code"] != outcome.exit_status:
            return None
        prints = data["fingerprints"] or {}
        words = [data["status"], data["reason"] or "", data["library"] or "", data["site"] or "", data["staff"] or ""]
        if not all(isinstance(word, str) for word in (*words, *(value or "" for value in prints.values()))):
            return None
        return Answer(*words, ready=data["ready"] is True, prints=dict(prints))
    except (IndexError, KeyError, TypeError, ValueError, AttributeError, RecursionError):
        return None


class _Setup:
    """One job. ``sent``: a create or a change is under way at the service, so an error may leave it made."""

    def __init__(self, job_id: str, claim):
        self.job_id, self.claim = job_id, claim
        self.library = claim.library_uuid
        self.steps = setup.first_steps(self.library is not None)
        self.sent = False

    # --- the steps' book-keeping

    def _put(self, name: str, state: str, code: str = "", **more) -> None:
        self.steps = [setup.step(name, state, code, **more) if row["name"] == name else row for row in self.steps]

    def _begin(self, name: str, **more) -> None:
        self._put(name, setup.RUNNING)
        setup.save(self.job_id, self.steps, **more)

    def stop(self, code: str, *, unsure: bool = False, needs: str = "") -> None:
        self.steps = setup.stop_steps(self.steps, setup.UNKNOWN if unsure else setup.FAILED, code)
        setup.finish(self.job_id, self.steps, code, unsure=unsure, needs=needs)

    def run(self) -> None:
        if self.library is None:
            self._create()
        self._settings()
        if self._servers():
            self._test()

    # --- at the service

    def _create(self) -> None:
        self._begin(setup.CREATE)
        found = vstream.libraries_named(self.claim.name)
        if found:  # never a second one: a person decides whether it is this client's
            raise _Stop(setup.found_library(self.job_id, found))
        self.sent = True
        made = vstream.create_library(self.claim.name, jobs.protection(self.claim.domains))
        if not setup.made_library(self.job_id, made.id):
            self.sent = False
            raise _Stop("created_not_linked")
        self.sent, self.library = False, made.id
        self._put(setup.CREATE, setup.DONE)

    def _apply(self, connected: bool) -> None:
        """Reads the settings and puts right what is not. Raises unless the service shows them right."""
        before = after = vstream.library(self.library).settings
        rows = jobs.compare(before, self.claim, connected)
        if not jobs.all_right(before, self.claim, connected):
            setup.save(self.job_id, self.steps, before=rows)
            wanted = jobs.wanted(self.claim)
            self.sent = True
            sent = {name: wanted[name] for name in jobs.applied(connected)}
            after = vstream.update_library(self.library, sent).settings
            self.sent = False
        setup.save(self.job_id, self.steps, before=rows, after=jobs.compare(after, self.claim, connected))
        code = jobs.judge(before, after, self.claim, connected)
        if code:
            raise _Stop(code)

    def _settings(self) -> None:
        self._begin(setup.SETTINGS)
        self._apply(self.claim.connected)
        self._put(setup.SETTINGS, setup.DONE)

    def _secrets(self) -> _Secrets:
        """The webhook's secret and the signing pair, from the service; the pair is optional for the platform."""
        answer = vstream.signing_credentials(self.library)
        data = answer.get("data") if isinstance(answer.get("data"), dict) else answer
        hook, pair = data.get("webhook_secret"), (data.get("signing_key_id"), data.get("signing_secret"))
        fits = [isinstance(value, str) and bool(actions.VIDEO_SECRET.fullmatch(value)) for value in (hook, *pair)]
        if not fits[0]:
            raise _Stop(vstream.BAD_RESPONSE)
        return _Secrets(hook, *(pair if fits[1] and fits[2] else (None, None)))

    def _pasted(self) -> str:
        """The key a person pasted, once it is proven to be of this library and not of more; "": none was given."""
        if not self.claim.sealed_key:
            return ""
        try:
            key = setup.open_key(self.job_id, self.claim.client_id, self.claim.sealed_key)
        except vault.DecryptionError:  # sealed to an older lock: the next one is sealed to this worker's
            setup.write_lock()
            raise _Stop("key_unreadable", setup.NEEDS_KEY) from None
        if vstream.is_the_accounts(key):
            raise _Stop("key_of_account", setup.NEEDS_KEY)
        if not vstream.reaches(self.library, key):
            raise _Stop("key_refused", setup.NEEDS_KEY)
        narrow = vstream.narrow(self.library, key)  # a wider one would sit on the server of one client
        if narrow is None:
            raise _Stop("key_unproven", setup.NEEDS_KEY)
        if not narrow:
            raise _Stop("key_of_account", setup.NEEDS_KEY)
        return key

    def _test(self) -> None:
        self._begin(setup.TEST, servers_ready=True)
        self._apply(True)
        code = ""
        try:
            vstream.send_test_webhook(self.library)
        except vstream.ServiceError as exc:
            refused = exc.code in (vstream.UNAUTHORIZED, vstream.NOT_CONFIGURED)  # asking again cannot help
            code = "test_unsure" if exc.unsure else "test_refused" if refused else "test_not_sent"
        sent = {"": True, "test_unsure": None}.get(code, False)
        setup.save(self.job_id, self.steps, test_sent=sent)
        if code:
            raise _Stop(code)
        self._put(setup.TEST, setup.DONE)
        setup.finish(self.job_id, self.steps)

    # --- on the client's servers

    def _servers(self) -> bool:
        """Every server in service gets the values. False: not all of them have them, and the job has ended."""
        found = setup.targets(self.claim.client_id)
        rows = [setup.step("", setup.WAITING, "" if one.deployed else setup.NOT_DEPLOYED) for one in found]
        for row, one in zip(rows, found, strict=True):
            row.pop("name")
            row.update(server=str(one.server_id), label=one.label)
        if not any(one.deployed for one in found):
            self._put(setup.SERVER, setup.WAITING, setup.NOT_DEPLOYED if found else setup.NO_SERVER, servers=rows)
            setup.finish(self.job_id, self.steps)
            return False
        self._put(setup.SERVER, setup.RUNNING, servers=rows)
        setup.save(self.job_id, self.steps)
        secrets, key = self._secrets(), self._pasted()
        expected = setup.expected(self.claim.client_id, self.library)
        for row, one in zip(rows, found, strict=True):
            if not one.deployed:
                continue
            row["state"] = setup.RUNNING
            setup.save(self.job_id, self.steps)
            state, code = self._server(one, secrets, key, expected)
            row.update({name: value for name, value in setup.step("", state, code).items() if name != "name"})
            setup.save(self.job_id, self.steps)
            if state == setup.UNKNOWN or code in (setup.ROLLBACK_FAILED,):
                break  # a site may be down: the same values go to no other server before a person looked
        return self._judge_servers(rows)

    def _judge_servers(self, rows: list[dict]) -> bool:
        states = {row["state"] for row in rows}
        if states == {setup.DONE}:
            self._put(setup.SERVER, setup.DONE, servers=rows)
            return True
        bad = [row for row in rows if row["state"] in (setup.FAILED, setup.UNKNOWN)]
        # the one that may leave a site down is said first, then the one that nobody knows about
        bad.sort(key=lambda row: (row["failure_code"] not in (setup.ROLLBACK_FAILED,), row["state"] != setup.UNKNOWN))
        waits = [row for row in rows if row["state"] == setup.WAITING]
        first = (bad or waits)[0]
        needs = setup.NEEDS_KEY if any(not row["failure_code"] for row in waits) else ""
        self._put(setup.SERVER, first["state"], first["failure_code"], servers=rows)
        unsure = first["state"] == setup.UNKNOWN
        setup.finish(self.job_id, self.steps, first["failure_code"] if bad else "", unsure=unsure, needs=needs)
        return False

    def _ask(self, session, *args):
        """One session's answer. ``unreachable``, ``client_changed``: nothing ran. None: something may have, and no
        clear answer came."""
        try:
            outcome = session(*args)
        except services.RemoteRefused as exc:
            return exc.code if exc.code in ("client_changed",) else UNREACHABLE  # the server was moved meanwhile
        if outcome.exit_status == DISPATCH_REJECTED:
            return "server_scripts_too_old"
        action = "show" if session is services.video_install_show else "set"
        return None if outcome.lost else parse_answer(outcome, action, self.job_id)

    def _server(self, one, secrets: _Secrets, key: str, expected: str) -> tuple[str, str]:
        answer = self._ask(services.video_install_show, one.server_id, self.job_id)
        if not isinstance(answer, Answer):
            waits = answer == "server_scripts_too_old"
            return (setup.WAITING if waits else setup.FAILED), answer or UNREACHABLE
        if answer.status != "ok":
            return setup.FAILED, answer.reason if answer.reason in _FROM_SERVER else CONFIG
        if answer.library and answer.library != str(self.library):
            return setup.FAILED, "library_differs"  # also before a key is asked for
        if not one.unsure and self._is_right(answer, secrets, key, expected):
            setup.has_key(self.job_id, one.server_id, answer.prints["api_key"], key[-4:], given=bool(key))
            return setup.DONE, ""
        if not key:
            return setup.WAITING, ""
        return self._change(one, secrets, key)

    def _is_right(self, answer: Answer, secrets: _Secrets, key: str, expected: str) -> bool:
        """Whether the server has everything already. Without a pasted key: the key the panel knows, or, when it knows
        none, the one that a person typed on the server. A new key is never there already."""
        site, www, staff = self.claim.domains
        if not answer.ready or (answer.site, answer.staff) != (f"{site},{www}", staff):
            return False
        for name, value in secrets.items():
            if not setup.same(answer.prints.get(name), setup.fingerprint(self.library, name, value)):
                return False
        has = answer.prints.get("api_key")
        if key:
            return setup.same(has, setup.fingerprint(self.library, "api_key", key))
        if self.claim.action == jobs.A.ROTATE:
            return False
        return setup.same(has, expected) if expected else bool(has)

    def _change(self, one, secrets: _Secrets, key: str) -> tuple[str, str]:
        site, www, staff = self.claim.domains
        values = actions.VideoValues(
            self.library, f"{site},{www}", staff, key, secrets.webhook_secret, secrets.signing_key_id,
            secrets.signing_secret,
        )  # fmt: skip
        setup.sending(self.job_id, one.server_id)
        answer = self._ask(services.video_install_change, one.server_id, self.job_id, values)
        if answer is None:
            return setup.UNKNOWN, LOST  # it stays unsure: the next one sends the values again
        if not isinstance(answer, Answer):  # nothing ran
            setup.answered(self.job_id, one.server_id, unsure=one.unsure)
            return (setup.WAITING if answer == "server_scripts_too_old" else setup.FAILED), answer
        if answer.status in ("updated", "unchanged"):
            setup.has_key(
                self.job_id, one.server_id, setup.fingerprint(self.library, "api_key", key), key[-4:], given=True
            )
            return setup.DONE, ""
        if answer.status in (setup.ROLLBACK_FAILED,):
            return setup.FAILED, setup.ROLLBACK_FAILED
        if answer.status in ("rolled_back",):
            setup.answered(self.job_id, one.server_id, unsure=False)
            return setup.FAILED, "rolled_back"
        setup.answered(self.job_id, one.server_id, unsure=one.unsure)  # refused: as it was
        return setup.FAILED, answer.reason if answer.reason in _FROM_SERVER else CONFIG


@shared_task(ignore_result=True, soft_time_limit=SOFT_LIMIT, time_limit=SOFT_LIMIT + 60)
def run(job_id: str) -> None:
    claim = jobs.claim(job_id)
    if claim is None:
        return
    work = _Setup(job_id, claim)
    try:
        try:
            work.run()
        except _Stop as stop:
            work.stop(stop.code, needs=stop.needs)
        except vstream.ServiceError as exc:
            work.stop(exc.code, unsure=work.sent and exc.unsure)
        except setup.Ended:
            raise
        except Exception as exc:  # the soft time limit or a worker error: never assumed done
            logger.error("video library setup %s stopped in the worker (%s)", job_id, type(exc).__name__)
            work.stop("worker_error", unsure=work.sent)
    except setup.Ended:  # past its deadline: the tick ended it already
        logger.warning("video library setup %s had ended before its worker", job_id)


@shared_task(ignore_result=True, soft_time_limit=30, time_limit=60)
def write_lock() -> None:
    """What web seals a pasted key to."""
    setup.write_lock()
