"""A client's library at the video service: what it must look like, and the workers' side of its jobs. No network here.

**Why a job.** The service's account credential can delete every client's library, so only the ssh-worker has it. Web
writes a ``VideoLibraryJob`` (``video.library_requests``) and sends its id. The ssh-worker claims it, calls the service
(``remote.video_jobs``) and records the result here.

**The end of a job.** ``failed``: nothing was changed at the service, or the code says what was. ``unknown``: a create
or a change was sent and no readable answer came, or the worker was lost. Nothing is sent again by itself. A person
asks again, and a create looks for the library by its name first.

**The audit log.** The ssh-worker cannot write it, so ``tick`` (the default worker, every minute) records each ended
job. It opens one alert, ``video.library_unsure``, for a job that may have left something behind at the service that no
page of the panel shows, and another, ``video.settings_not_applied``, when the service's own answer does not confirm the
settings an apply or a create sent: the lectures may be less protected than they must be. The job may run long after its
request, so the person who asked may no longer be looking. A plain failure changed nothing, stays on the job, and opens
none.

**Locks:** the client, the job, then (``tick``) the alert and the audit event."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Max, Q
from django.utils import timezone

from audit import services as audit
from fleet.models import Client
from notifications import services as alerts
from notifications.models import Severity, Subject
from onboarding import services as onboarding
from rbac import services as rbac

from .exceptions import Conflict, Invalid
from .models import MANAGE, VideoLibrary, VideoLibraryJob

logger = logging.getLogger(__name__)

A, S = VideoLibraryJob.Action, VideoLibraryJob.State
TASK = "remote.video_jobs.run"
QUEUE_LIMIT = timedelta(hours=1)  # the ssh-worker runs one task at a time: a job may wait behind deploys
RUN_LIMIT = timedelta(minutes=10)  # from the claim; the task's own time limit is shorter
UNSURE_ALERT = "video.library_unsure"
SETTINGS_ALERT = "video.settings_not_applied"

# The hosts of a client's platform that show videos: the site, with and without www, and the staff dashboard.
WEB_PREFIXES = ("", "www.", "dashboard.")
DERIVED_PREFIXES = ("www.", "api.", "dashboard.")

# What an apply puts right, and what it only shows: DRM costs money. The webhook is set by a connect, once the client's
# server has the webhook's secret; from then on (``webhook_due``) an apply sends it too, so that it cannot be lost by a
# change, and one that the service did not keep is never called right.
PROTECTION = ("require_signed_urls", "allowed_domains_enabled", "allowed_domains")
PLAYER = ("player_settings_source", "player_settings", "watermark_enabled", "watermark_settings")
DRM = ("drm_policy", "basic_drm_enabled")
WEBHOOK = ("webhook_url", "webhook_enabled", "webhook_events")
GROUPS = {"protection": PROTECTION, "drm": DRM, "player": PLAYER, "webhook": WEBHOOK}

# For a client with no finished brand in the panel, never the service's own colour: this grey can be seen on the dark
# bar, and the white icons can be seen on it.
PLAYER_COLOUR = "#64748B"
# Off: what takes a lecture, or a picture of it, out of the player, where nobody has seen the student's watermark on it.
# Full screen too: on an iPhone it opens the system's own player. The client's page has a full-screen button of its own.
# And ``featuresModal``, the bar's window that lists the player's features and its keyboard keys; the keys themselves
# (``shortcuts``) still work. The owner wants no ``notes`` and no ``repeat`` either; from platform v1.4.3 on
# the buttons of those two panels would not answer to the mouse.
PLAYER_OFF = (
    "download", "screenshot", "screenshotEditor", "pip", "airplay", "fullscreen", "featuresModal", "watermark",
    "notes", "repeat",
)  # fmt: skip
# The student's name, phone and date come with the signed link, and ``watermark_enabled`` shows them. The player's own
# ``watermark`` feature is not what draws them: the platform tested this whole set on a real library with it off. Small,
# because the service writes them on one line and cuts it at the edge: in its "md" they do not fit a phone.
WATERMARK = {
    "opacity": 0.38,
    "font_size": "sm",
    "color": "#FFFFFF",
    "move_interval_seconds": 5,
    "show_ip": False,
    "show_session_code": False,
}
# Named even where the service's default is the same: what a change does to an option it does not name is undocumented.
PLAYER_ON = (
    "timeline", "skipButtons", "speedControl", "qualitySelector", "volumeControl",
    "transcripts", "transcriptDownload", "transcriptCopy", "subtitles", "subtitleCustomization",
    "panZoom", "quizOnTop", "progressTracking", "resumePlayback", "shortcuts", "contextMenuBlock", "tokenRefresh",
)  # fmt: skip
CONTROLS = ("play", "volume", "speed", "captions", "quality", "seek")
# the events the platform's webhook acts on
WEBHOOK_EVENTS = ("video.uploaded", "video.ready", "video.failed", "video.deleted")
SAME, DIFFERS, NOT_REPORTED = "same", "differs", "not_reported"

NOT_SET_UP = "created_not_set_up"  # made and linked, but its player is not known to be right: an apply repairs it
TEST_FAILURES = ("test_not_sent", "test_refused", "test_unsure")  # the settings are right, the test message is not
NOT_CONFIRMED = (NOT_SET_UP, "not_applied")  # failures that may leave the lectures less protected than they must be
# the document promises the first; the platform read the second in a real answer (30 December 2026)
PROMISED = ("require_signed_urls", "watermark_enabled")
LEFT_BEHIND = ("created_not_linked", "drm_changed")  # failures that did change something at the service


def enabled() -> bool:
    return settings.VIDEO_BILLING_ENABLED and settings.VIDEO_LIBRARY_ENABLED


# --- what a library must look like ----------------------------------------------------------------------------------


def domains_of(client: Client) -> list[str]:
    domain = client.domain
    if not domain:
        raise Invalid("Record the client's domain first.", "no_domain")
    if domain.startswith(DERIVED_PREFIXES):
        raise Invalid("The client's domain must be the main one, without www., api. or dashboard.", "domain_not_apex")
    return [prefix + domain for prefix in WEB_PREFIXES]


def protection(domains: list[str]) -> dict:
    """What a library is created with: signed links only, the client's own sites only, Basic DRM on and Enterprise DRM
    (``widevine_fairplay``) off."""
    return {
        "require_signed_urls": True,
        "allowed_domains_enabled": True,
        "allowed_domains": domains,
        "drm_policy": "aes128_signed",
        "basic_drm_enabled": True,
    }


def colour_of(client: Client) -> str:
    return onboarding.player_colour(client.pk) or PLAYER_COLOUR


def player(colour: str) -> dict:
    """Both objects whole, the same for every client but for the colour: a part of one could reset the rest."""
    return {
        "player_settings_source": "custom",
        "player_settings": {
            "primary_color": colour,
            "controls": list(CONTROLS),
            "preset": "learning",
            "logo_enabled": False,
            "logo_position": "none",
            "features": {**dict.fromkeys(PLAYER_ON, True), **dict.fromkeys(PLAYER_OFF, False)},
        },
        "watermark_enabled": True,
        "watermark_settings": dict(WATERMARK),
    }


def webhook(domains: list[str]) -> dict:
    """``domains[0]`` is the main one (``domains_of``)."""
    return {
        "webhook_url": f"https://api.{domains[0]}/api/vstream/webhook/",
        "webhook_enabled": True,
        "webhook_events": list(WEBHOOK_EVENTS),
    }


def server_command(library_uuid, domains: list[str]) -> str:
    """What a person runs on the client's server (the platform's script, docs/VSTREAM_VIDEO.md there). It asks for the
    secrets itself, so none is in it. ``domains_of`` allows only names, so nothing in it needs quoting."""
    site, www, dashboard = domains
    script = "/usr/local/lib/edtech/video-install.sh"
    return f"sudo bash {script} --library {library_uuid} --site {site},{www} --staff {dashboard}"


def wanted(asked) -> dict:
    """``asked``: a job or its claim, with the domains and the colour of the time it was asked for."""
    return {**protection(asked.domains), **player(asked.colour), **webhook(asked.domains)}


def applied(connected: bool) -> tuple[str, ...]:
    """The settings an apply sends. ``connected``: the webhook is due (``webhook_due``)."""
    return PROTECTION + PLAYER + (WEBHOOK if connected else ())


def connected_at(client_id, library_uuid):
    """When this library's webhook was last pointed at the client's server; None: never."""
    if library_uuid is None:
        return None
    # guard: unscoped-ok: one fact about a library whose client the caller has read or locked
    done = VideoLibraryJob.objects.filter(client_id=client_id, library_uuid=library_uuid, state=S.DONE)
    return done.filter(Q(action=A.CONNECT) | Q(servers_ready=True)).aggregate(newest=Max("finished_at"))["newest"]


def webhook_due(client_id, library_uuid) -> bool:
    """Whether a connect of this library got as far as reading its settings, even one whose change was then refused or
    lost: a person has set up the client's server by then, so the webhook is one of the settings that must be right. Or
    whether a setup put the values on the servers itself."""
    if library_uuid is None:
        return False
    # guard: unscoped-ok: one fact about a library whose client the caller has locked
    asked = VideoLibraryJob.objects.filter(client_id=client_id, library_uuid=library_uuid)
    read = Q(state__in=(S.DONE, S.UNKNOWN)) | ~Q(settings_before=[]) | ~Q(settings_found=[])
    return asked.filter(Q(action=A.CONNECT) & read | Q(servers_ready=True)).exists()


def _comparable(value):
    """Order and letter case mean nothing in a list, nor letter case in a colour."""
    if isinstance(value, list):
        return sorted({item.lower() for item in value})
    if isinstance(value, dict):
        return {name: _comparable(item) for name, item in value.items()}
    return value.lower() if isinstance(value, str) else value


def _same(found, value) -> bool:
    """An object is the same when every option the panel sets has its value; what else it holds is not the panel's."""
    if isinstance(value, dict):
        return isinstance(found, dict) and all(name in found and _same(found[name], value[name]) for name in value)
    return _comparable(found) == _comparable(value)


def compare(found: dict, asked, connected: bool) -> list[dict]:
    """One row per setting. ``found`` holds only what the service's answer held: the rest is ``not_reported``.
    ``applied``: an apply puts it right. The webhook has no row before the library is connected: it is not due yet."""
    rows = []
    group_of = {name: group for group, names in GROUPS.items() for name in names}
    for name, value in wanted(asked).items():
        if name in WEBHOOK and not connected:
            continue
        state = NOT_REPORTED if name not in found else SAME if _same(found[name], value) else DIFFERS
        row = {"name": name, "group": group_of[name], "wanted": value, "found": found.get(name), "state": state}
        rows.append({**row, "applied": name in applied(connected)})
    return rows


def _differing(rows: list[dict]) -> list[str]:
    return [row["name"] for row in rows if row["state"] == DIFFERS]


def _not_confirmed(rows: list[dict]) -> set[str]:
    """What an apply sends and the answer to it does not show as right. Of these settings the service is
    known to tell ``PROMISED`` in an answer: those must be there; any other counts only when it differs."""
    states = {row["name"]: row["state"] for row in rows if row["applied"]}
    return {name for name, state in states.items() if state == DIFFERS} | {
        name for name in PROMISED if states.get(name) != SAME
    }


def all_right(found: dict, asked, connected: bool) -> bool:
    """Whether the answer says that every setting an apply would send is right already."""
    return all(row["state"] == SAME for row in compare(found, asked, connected) if row["applied"])


# --- the link -------------------------------------------------------------------------------------------------------


def link(client: Client, library_uuid, linked_by) -> VideoLibrary | None:
    """Links the library to the client, whose row is locked and who has none now. None: it is another client's."""
    # guard: unscoped-ok: the numbers of the locked client's own links
    newest = VideoLibrary.objects.filter(client=client).aggregate(newest=Max("version"))["newest"] or 0
    try:
        with transaction.atomic():
            return VideoLibrary.objects.create(  # guard: unscoped-ok: a write on the locked client
                client=client, version=newest + 1, library_uuid=library_uuid, linked_by=linked_by
            )
    except IntegrityError as exc:
        if getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None) != "video_library_one_client":
            raise
        return None


def refuse_if_active(client: Client) -> None:
    """The client's row is locked: no job can start meanwhile."""
    # guard: unscoped-ok: whether the locked client has a job under way
    if VideoLibraryJob.objects.filter(client=client, state__in=VideoLibraryJob.ACTIVE).exists():
        raise Conflict("The video service is being asked about this client's library now.", "job_active")


def _dedupe(client_id, kind: str = UNSURE_ALERT) -> str:
    return f"{kind}:client:{client_id}"


def settled(client: Client) -> None:
    """A person linked a library, or a later job ended well: nothing is unsure any more."""
    alerts.resolve_alert(_dedupe(client.pk))


def settings_settled(client: Client) -> None:
    """The library is known to be set right, or it is no longer this client's."""
    alerts.resolve_alert(_dedupe(client.pk, SETTINGS_ALERT))


# --- the ssh-worker's side ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Claim:
    action: str
    name: str
    domains: list[str]
    colour: str
    library_uuid: uuid.UUID | None
    connected: bool = False
    client_id: uuid.UUID | None = None
    sealed_key: str = field(default="", repr=False)  # setup, rotate: what a person pasted; the job has it no more


@dataclass(frozen=True)
class Result:
    """What the service answered. ``code``: a fixed word, "" for a success. ``unsure``: something was sent and its
    outcome is not known. ``before``, ``after``: the settings its answers held, None when there was no answer.
    ``test_sent``: whether the service took the request for a test message; None: it was not asked, or no answer says.
    ``test_code``: why it is not True (``TEST_FAILURES``)."""

    code: str = ""
    unsure: bool = False
    library_uuid: uuid.UUID | None = None
    before: dict | None = None
    after: dict | None = None
    test_sent: bool | None = None
    test_code: str = ""


def _locked(job_id) -> tuple[Client, VideoLibraryJob] | None:
    """The job's client, then the job, under their locks."""
    # guard: unscoped-ok: the job the task names; its client never changes
    client_id = VideoLibraryJob.objects.filter(pk=job_id).values_list("client_id", flat=True).first()
    if client_id is None:
        return None
    # guard: unscoped-ok: the job's client, locked (a worker's system read)
    client = Client.objects.select_for_update(no_key=True).get(pk=client_id)
    # guard: unscoped-ok: the job the task names, locked
    return client, VideoLibraryJob.objects.select_for_update(no_key=True).get(pk=job_id)


def _end(row: VideoLibraryJob, state: str, code: str = "") -> None:
    row.state, row.failure_code = state, code
    row.finished_at, row.deadline = timezone.now(), None
    row.sealed_key, row.sealed_until = "", None
    row.save()


def _refusal(client: Client, row: VideoLibraryJob) -> str:
    """Every check of the request again, just before the service is called."""
    if not enabled():
        return "switched_off"
    if MANAGE not in rbac.effective_permissions(row.requested_by):
        return "requester_not_allowed"
    if client.status == Client.Status.ARCHIVED:
        return "client_archived"
    try:
        same = (client.slug, domains_of(client)) == (row.name, row.domains)
    except Invalid:
        same = False
    if not same:
        return "client_changed"
    # guard: unscoped-ok: the locked client's library
    now = VideoLibrary.objects.filter(client=client, unlinked_at__isnull=True).values_list("library_uuid", flat=True)
    return "" if now.first() == row.library_uuid else "link_changed"


def claim(job_id) -> Claim | None:
    """Takes the job, once. None: it is not waiting (any more), or it was refused and has ended."""
    with transaction.atomic():
        found = _locked(job_id)
        if found is None:
            return None
        client, row = found
        if row.state != S.QUEUED:
            return None
        refusal = _refusal(client, row)
        if refusal:
            _end(row, S.FAILED, refusal)
            return None
        late = row.sealed_until is None or row.sealed_until <= timezone.now()
        sealed_key = "" if late else row.sealed_key
        row.waited_too_long = row.waited_too_long or (late and bool(row.sealed_key))
        row.sealed_key, row.sealed_until = "", None
        row.state, row.deadline = S.RUNNING, timezone.now() + RUN_LIMIT
        row.save()
        return Claim(
            row.action, row.name, row.domains, row.colour, row.library_uuid, _connected(row), client.pk, sealed_key
        )


def _connected(row: VideoLibraryJob) -> bool:
    return row.action == A.CONNECT or webhook_due(row.client_id, row.library_uuid)


def _another_has(client: Client, library_uuid) -> bool:
    # guard: unscoped-ok: whether another client has this library; it answers only that
    others = VideoLibrary.objects.filter(library_uuid=library_uuid, unlinked_at__isnull=True).exclude(client=client)
    return library_uuid is not None and others.exists()


def _judge(row: VideoLibraryJob, result: Result, connected: bool) -> str:
    """The code of a change the service says it made, from its own answer."""
    if row.action == A.CHECK:
        return ""
    code = judge(result.before or {}, result.after or {}, row, connected)
    # guard: not-a-secret: a failure code
    return NOT_SET_UP if code == "not_applied" and row.action == A.CREATE else code


def judge(before: dict, after: dict, asked, connected: bool) -> str:
    if any(name in before and name in after and before[name] != after[name] for name in DRM):
        return "drm_changed"  # never asked for: what a change without a field does to it is undocumented
    return "not_applied" if _not_confirmed(compare(after, asked, connected)) else ""


def record(job_id, result: Result) -> None:
    with transaction.atomic():
        found = _locked(job_id)
        if found is None or found[1].state != S.RUNNING:
            return  # past its deadline: it has ended already
        client, row = found
        connected = _connected(row)
        if result.library_uuid is not None:
            row.library_uuid = result.library_uuid
        if result.before is not None:
            row.settings_before = compare(result.before, row, connected)
        if result.after is not None:
            row.settings_found = compare(result.after, row, connected)
        row.test_sent = result.test_sent
        # what the change did comes first: a message that was not sent must not hide it
        code = result.code or _judge(row, result, connected) or result.test_code
        # guard: not-a-secret: an outcome's word
        if row.action == A.CREATE and code in ("", NOT_SET_UP):
            linked = link(client, result.library_uuid, row.requested_by)
            row.link_version = linked.version if linked else None
            code = code if linked else "created_not_linked"
        if row.action == A.CREATE and _another_has(client, row.library_uuid):
            row.library_uuid = None  # another client's: its number is not told here, and linking it would be refused
            code = "library_of_another" if code == "library_exists" else code  # guard: not-a-secret: an outcome's word
        state = S.UNKNOWN if result.unsure else (S.FAILED if code else S.DONE)
        _end(row, state, code)


# --- the default worker's side --------------------------------------------------------------------------------------


def tick(now=None) -> None:
    """Beat, every minute: ends the jobs past their deadline, then records every ended job."""
    now = now or timezone.now()
    # guard: unscoped-ok: a system sweep over jobs past their deadline
    late = VideoLibraryJob.objects.filter(state__in=VideoLibraryJob.ACTIVE, deadline__lte=now)
    _each(late, _expire)
    # guard: unscoped-ok: a system sweep over ended jobs that are not in the audit log yet
    ended = VideoLibraryJob.objects.filter(finished_at__isnull=False, chained_at__isnull=True)
    _each(ended.order_by("finished_at", "id"), _chain)


def _each(rows, handle) -> None:
    for pk in list(rows.values_list("pk", flat=True)[:500]):
        try:
            with transaction.atomic(), audit.batch():
                handle(*_locked(pk))
        except Exception:
            logger.exception("could not finish video library job %s; the next tick tries again", pk)


def _expire(client: Client, row: VideoLibraryJob) -> None:
    if row.state == S.QUEUED:
        _end(row, S.FAILED, "not_started")
    elif row.state == S.RUNNING:
        from .library_setup import UNKNOWN, stop_steps

        row.steps = stop_steps(row.steps, UNKNOWN, "worker_lost")
        _end(row, S.FAILED if row.action == A.CHECK else S.UNKNOWN, "worker_lost")


def _is_linked(client: Client, row: VideoLibraryJob) -> bool:
    # guard: unscoped-ok: whether the job's library is the locked client's now
    now = VideoLibrary.objects.filter(client=client, unlinked_at__isnull=True, library_uuid=row.library_uuid)
    return row.library_uuid is not None and now.exists()


def _put_right(row: VideoLibraryJob) -> bool:
    """Whether the job's answer shows as right everything that is in doubt: what the service promises to tell, and
    every setting that an earlier job of this library found wrong. An answer that leaves one of them out clears none."""
    if _not_confirmed(row.settings_found):
        return False
    # guard: unscoped-ok: the earlier jobs of the locked client's own library
    earlier = VideoLibraryJob.objects.filter(
        client_id=row.client_id, library_uuid=row.library_uuid, failure_code__in=NOT_CONFIRMED
    )
    doubted = {name for found in earlier.values_list("settings_found", flat=True) for name in _not_confirmed(found)}
    return doubted <= {item["name"] for item in row.settings_found if item["state"] == SAME}


def _chain(client: Client, row: VideoLibraryJob) -> None:
    if row.finished_at is None or row.chained_at is not None:
        return
    row.chained_at = timezone.now()
    row.save(update_fields=["chained_at", "updated_at"])
    if row.steps:
        from . import library_setup

        library_setup.chain(client, row)
    at_a_server = row.failure_code in ("lost",)  # a server's answer, not the service's: library_setup's alert has it
    if (row.state == S.UNKNOWN and not at_a_server) or row.failure_code in LEFT_BEHIND:
        alerts.open_alert(
            UNSURE_ALERT,
            Severity.WARNING,
            subject_type=Subject.CLIENT,
            subject_id=client.pk,
            text=f"The video library of client {client.name} needs a look at the video service: a request about it "
            f"ended without a sure result ({row.failure_code}).",
            dedupe=_dedupe(client.pk),
            link=f"/clients/{client.pk}",
        )
    elif row.failure_code in NOT_CONFIRMED and _is_linked(client, row):  # else it is this client's no more
        alerts.open_alert(
            SETTINGS_ALERT,
            Severity.WARNING,
            subject_type=Subject.CLIENT,
            subject_id=client.pk,
            text=f"The video library of client {client.name} did not take every protection and player setting "
            f"({row.failure_code}). Its lectures may be less protected than they must be. Apply the settings again.",
            dedupe=_dedupe(client.pk, SETTINGS_ALERT),
            link=f"/clients/{client.pk}",
        )
    elif row.state == S.DONE and row.action != A.CHECK:
        settled(client)
    # a test message that was not sent says nothing against the settings
    if row.failure_code in ("", *TEST_FAILURES) and _is_linked(client, row) and _put_right(row):
        settings_settled(client)
    common = {"target_type": "client", "target_id": client.pk}
    library = str(row.library_uuid) if row.library_uuid else ""
    if row.link_version is not None:  # the same event as a link by hand, of the person who asked for it
        details = {"library_ref": library, "version": row.link_version}
        audit.record("video.library_linked", actor=row.requested_by, details=details, **common)
    audit.record(
        "video.library_job_finished",
        actor=audit.SYSTEM,
        details={
            "job_id": str(row.pk),
            "action": row.action,
            "state": row.state,
            "failure": row.failure_code,
            "library_ref": library,
            "differed_before": _differing(row.settings_before),
            "differs": _differing(row.settings_found),
        },
        **common,
    )
