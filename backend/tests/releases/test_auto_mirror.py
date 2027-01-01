"""Automatic mirroring (owner request R2; releases.auto_mirror): the poll queues a run of each new stable release, and
of the newest verified release when clients of the panel appeared that it lacks; never an unsigned or unverified
release, never a pre-release, never twice for one cause, never twice under concurrent polls. The task refuses a pair
that is not verified when the release key is pinned; "Mirror now" shows the run's progress and its result.

GitHub, the release-asset host and skopeo are faked as in test_mirror.py (its fakes); every key is generated in the test
(tests/releases/signing.py) and every value is made up."""

from __future__ import annotations

import hashlib
import http.client
import importlib
import json
from datetime import timedelta

import pytest
from django.apps import apps
from django.conf import settings as django_settings
from django.utils import timezone

from audit.models import AuditEvent
from fleet.models import Client
from notifications.models import Alert
from releases import auto_mirror, github, mirror, mirroring, release_signature, services, tasks
from releases.models import MirrorState, Release, ReleaseImage, SignatureState
from tests.accounts.test_review_blockers import _run_named
from tests.fleet.conftest import make_client
from tests.rbac.test_staff_races import RACE, _join, _lock_waiters, _pause_after, _wait_until

from .conftest import REPO, SHA_A, sign_in
from .signing import TestKey
from .test_mirror import (
    GHCR_TOKEN,
    GHCR_USER,
    GITHUB_TOKEN,
    MANIFESTS,
    MIRROR_PASSWORD,
    FakeGitHub,
    FakeSkopeo,
    dig,
    make_release,
    release_json,
)

pytestmark = pytest.mark.django_db


def url(tag: str) -> str:
    return f"https://github.com/{REPO}/releases/tag/{tag}"


def fetched(*tags: str, prerelease: tuple[str, ...] = ()) -> github.Fetched:
    return github.Fetched([github.Entry(tag, SHA_A, None, tag in prerelease, url(tag)) for tag in sorted(tags)], 0)


@pytest.fixture
def sent(monkeypatch):
    queued: list[str] = []
    monkeypatch.setattr(tasks.mirror_release, "delay", lambda release_id: queued.append(release_id))
    return queued


@pytest.fixture
def key(monkeypatch):
    signer = TestKey()
    monkeypatch.setenv(release_signature.SIGNERS_ENV, signer.signers_line())
    return signer


@pytest.fixture
def no_key(monkeypatch):
    monkeypatch.delenv(release_signature.SIGNERS_ENV, raising=False)


@pytest.fixture
def poll(django_capture_on_commit_callbacks, sent):
    """One recorded poll of ``tags`` as beat runs it; the runs it queues are sent after its commit."""

    def run(*tags: str, prerelease: tuple[str, ...] = ()):
        with django_capture_on_commit_callbacks(execute=True):
            return services.record_releases(fetched(*tags, prerelease=prerelease), services.SYSTEM)

    return run


@pytest.fixture
def configured(settings, monkeypatch, fake_github):
    github_, skopeo = FakeGitHub(), FakeSkopeo()
    monkeypatch.setattr(http.client, "HTTPSConnection", github_.connection_class())
    monkeypatch.setattr(mirror, "run", skopeo.run)
    monkeypatch.setattr(mirroring.time, "sleep", lambda seconds: None)
    settings.REGISTRY_INTERNAL_URL = "http://zot:5000"
    monkeypatch.setenv(mirror.MIRROR_PASSWORD_ENV, MIRROR_PASSWORD)
    monkeypatch.setenv(mirror.GHCR_USERNAME_ENV, GHCR_USER)
    monkeypatch.setenv(mirror.GHCR_TOKEN_ENV, GHCR_TOKEN)
    monkeypatch.setenv("RELEASES_GITHUB_TOKEN", GITHUB_TOKEN)
    return github_, skopeo


def body_of(data: dict) -> bytes:
    return (json.dumps(data, indent=2) + "\n").encode()


def mirrored_release(tag: str, listed: tuple[str, ...], covered: list[str], **fields) -> Release:
    """A release an earlier run mirrored with a verified pair listing ``listed``, covering ``covered``."""
    body = body_of(release_json(listed, tag=tag))
    return make_release(
        tag,
        release_json=body,
        release_json_sig=b"-----BEGIN SSH SIGNATURE-----\nmade-up\n-----END SSH SIGNATURE-----\n",
        release_signature=SignatureState.VERIFIED,
        release_json_sha256=hashlib.sha256(body).hexdigest(),
        mirror_state=MirrorState.MIRRORED,
        mirrored_at=timezone.now(),
        mirror_clients=covered,
        **fields,
    )


def requested() -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action="release.mirror_requested").order_by("seq"))


def alerts_of(kind: str) -> list[Alert]:
    return list(Alert.objects.filter(kind=kind, resolved_at__isnull=True))


# --- what the poll queues ---------------------------------------------------------------------------------------------


def test_a_new_stable_release_is_queued_once_as_the_system(key, poll, sent):
    poll("v1.4.0")
    row = Release.objects.get(tag="v1.4.0")
    assert sent == [str(row.pk)]
    assert row.auto_mirror_cause == auto_mirror.NEW and row.mirror_queued_at is not None
    (event,) = requested()
    assert event.actor_label == "system" and event.details == {"release_id": str(row.pk), "tag": "v1.4.0"}
    poll("v1.4.0")  # the next poll: queued already, nothing again
    poll("v1.4.0")
    assert sent == [str(row.pk)] and len(requested()) == 1


@pytest.mark.parametrize(
    ("tags", "prerelease"),
    [
        (("v1.5.0",), ("v1.5.0",)),  # marked a pre-release on GitHub
        (("v1.5.0-rc.1",), ()),  # a pre-release tag
    ],
)
def test_a_pre_release_is_never_queued(key, poll, sent, tags, prerelease):
    poll(*tags, prerelease=prerelease)
    assert sent == [] and requested() == []


def test_an_already_mirrored_release_is_not_queued_again(key, poll, sent):
    make_client(slug="client-a")
    mirrored_release("v1.4.0", ("client-a",), ["client-a"])
    poll("v1.4.0")
    assert sent == []


def test_a_release_with_a_run_in_flight_or_queued_is_not_queued(key, poll, sent):
    now = timezone.now()
    make_release("v1.4.0", mirror_run_id="00000000-0000-4000-8000-000000000001", mirror_started_at=now)
    poll("v1.4.0")
    assert sent == []
    Release.objects.filter(tag="v1.4.0").update(mirror_run_id=None, mirror_started_at=None, mirror_queued_at=now)
    poll("v1.4.0")
    assert sent == []


def test_an_old_release_never_mirrored_is_not_dug_up(key, poll, sent):
    make_client(slug="client-a")
    mirrored_release("v1.3.0", ("client-a",), ["client-a"])
    poll("v1.2.0", "v1.3.0", "v1.4.0")
    assert sent == [str(Release.objects.get(tag="v1.4.0").pk)]  # newer than the newest mirrored one only


def test_with_nothing_mirrored_yet_only_the_newest_stable_release_is_queued(key, poll, sent):
    poll("v1.0.0", "v1.1.0", "v1.2.0", "v1.3.0-rc.1")
    assert sent == [str(Release.objects.get(tag="v1.2.0").pk)]


def test_a_withdrawn_or_moved_release_is_not_queued(key, poll, sent):
    make_release("v1.4.0", withdrawn=True)
    make_release("v1.5.0", integrity_alert=True)
    poll("v1.4.0", "v1.5.0")
    assert sent == []


@pytest.mark.parametrize("signers", ["", "edtech-release ssh-rsa sentinel-not-a-key"])
def test_without_a_usable_release_key_nothing_is_queued_and_one_warning_says_so(monkeypatch, poll, sent, signers):
    monkeypatch.setenv(release_signature.SIGNERS_ENV, signers)
    poll("v1.4.0")
    poll("v1.4.0")
    poll("v1.4.0")
    row = Release.objects.get(tag="v1.4.0")
    assert sent == [] and requested() == [] and row.auto_mirror_cause == ""
    (alert,) = alerts_of(auto_mirror.SKIPPED_ALERT)
    assert alert.severity == "warning" and alert.times_seen == 1  # opened once, when the release was first recorded
    assert alert.text.startswith("v1.4.0 was not auto-mirrored: signature not verified")
    assert alert.link == f"/releases/{row.pk}" and alert.audience == ""  # every Owner (and alerts.view) sees it


def test_the_key_set_later_lets_the_next_poll_queue_the_release(monkeypatch, poll, sent):
    monkeypatch.delenv(release_signature.SIGNERS_ENV, raising=False)
    poll("v1.4.0")
    assert sent == []
    monkeypatch.setenv(release_signature.SIGNERS_ENV, TestKey().signers_line())
    poll("v1.4.0")
    assert sent == [str(Release.objects.get(tag="v1.4.0").pk)]


# --- new clients ------------------------------------------------------------------------------------------------------


def test_a_new_client_queues_the_newest_verified_release_once_per_set_of_clients(key, poll, sent):
    make_client(slug="client-a")
    old = mirrored_release("v1.3.0", ("client-a", "client-b", "client-c"), ["client-a"])
    newest = mirrored_release("v1.4.0", ("client-a", "client-b", "client-c"), ["client-a"])
    poll("v1.3.0", "v1.4.0")
    assert sent == []  # the clients it lacks are not the panel's: nothing to copy
    make_client(slug="client-b")  # created in the panel after the mirror (today: the owner ran mirror_release again)
    poll("v1.3.0", "v1.4.0")
    assert sent == [str(newest.pk)]
    newest.refresh_from_db()
    assert newest.auto_mirror_cause == auto_mirror.clients_cause(["client-b"])
    poll("v1.3.0", "v1.4.0")  # the same set: once
    assert sent == [str(newest.pk)]
    make_client(slug="client-c")
    Release.objects.filter(pk=newest.pk).update(mirror_queued_at=None)  # as if that run had ended
    poll("v1.3.0", "v1.4.0")
    assert sent == [str(newest.pk), str(newest.pk)]  # another set: another run
    assert str(old.pk) not in sent


def test_an_archived_or_unlisted_client_queues_nothing(key, poll, sent):
    make_client(slug="client-a")
    make_client(slug="client-b", status=Client.Status.ARCHIVED)
    make_client(slug="client-z")  # not in the release.json: the platform has not built it
    mirrored_release("v1.4.0", ("client-a", "client-b"), ["client-a"])
    poll("v1.4.0")
    assert sent == []


def test_an_unverified_release_is_never_re_mirrored_for_new_clients(key, poll, sent):
    make_client(slug="client-a")
    row = mirrored_release("v1.4.0", ("client-a", "client-b"), ["client-a"])
    Release.objects.filter(pk=row.pk).update(release_json_sig=None, release_signature=SignatureState.UNSIGNED)
    make_client(slug="client-b")
    poll("v1.4.0")
    assert sent == []


def test_the_new_client_run_copies_its_images(key, configured, poll, sent):
    github_, skopeo = configured
    make_client(slug="client-a")
    body = body_of(release_json(("client-a", "client-b"), tag="v1.4.0"))
    github_.serve(body, tag="v1.4.0", sig=key.sign(body))
    poll("v1.4.0")
    (first,) = sent
    tasks.mirror_release(first)
    row = Release.objects.get(pk=first)
    assert (row.mirror_state, row.mirror_clients) == ("mirrored", ["client-a"])
    assert row.release_signature in (SignatureState.VERIFIED,)
    assert (row.mirror_images_done, row.mirror_images_total, row.mirror_error) == (3, 3, "")
    make_client(slug="client-b")
    poll("v1.4.0")
    assert sent == [first, first]
    skopeo.calls.clear()
    tasks.mirror_release(first)
    row.refresh_from_db()
    assert row.mirror_clients == ["client-a", "client-b"] and row.mirror_queued_at is None
    copied = [call["argv"][-1] for call in skopeo.copies()]
    assert copied == [
        "docker://zot:5000/edtech/edtech-frontend-client-b:v1.4.0",
        "docker://zot:5000/edtech/edtech-dashboard-client-b:v1.4.0",
    ]
    poll("v1.4.0")
    assert sent == [first, first]  # covered now: nothing more


# --- the run: verified pairs only -------------------------------------------------------------------------------------


def test_the_task_refuses_an_unsigned_release_when_the_key_is_pinned(key, configured, poll, sent):
    github_, skopeo = configured
    make_client(slug="client-a")
    github_.serve(release_json(tag="v1.4.0"), tag="v1.4.0")  # no release.json.sig
    poll("v1.4.0")
    (release_id,) = sent
    tasks.mirror_release(release_id)
    tasks.mirror_release(release_id)  # a second run (Mirror now): still refused, still one alert
    row = Release.objects.get(pk=release_id)
    assert skopeo.calls == []  # nothing read or copied
    assert (row.mirror_state, row.mirror_error, row.release_json) == ("refused", "signature_not_verified", None)
    (alert,) = alerts_of(mirroring.REFUSED_ALERT)
    assert alert.severity == "warning" and alert.times_seen == 2 and alert.link == f"/releases/{row.pk}"
    assert alert.text.startswith("v1.4.0 was not mirrored: signature not verified")
    poll("v1.4.0")
    assert sent == [release_id]  # a refused automatic run is not queued again: a person looks first


def test_the_task_refuses_a_signature_that_does_not_verify(key, configured, poll, sent):
    github_, skopeo = configured
    body = body_of(release_json((), tag="v1.4.0"))
    github_.serve(body, tag="v1.4.0", sig=TestKey().sign(body))  # signed, by another key
    poll("v1.4.0")
    (release_id,) = sent
    tasks.mirror_release(release_id)
    row = Release.objects.get(pk=release_id)
    assert skopeo.copies() == [] and (row.mirror_state, row.mirror_error) == ("failed", "release_signature_mismatch")
    (alert,) = alerts_of(mirroring.FAILED_ALERT)
    assert "signature not verified" in alert.text and alert.link == f"/releases/{row.pk}"
    poll("v1.4.0")
    assert sent == [release_id]  # not retried every poll


def test_a_failed_automatic_run_raises_the_failure_alert_linked_to_the_release(key, configured, poll, sent):
    github_, skopeo = configured
    body = body_of(release_json((), tag="v1.4.0"))
    github_.serve(body, tag="v1.4.0", sig=key.sign(body))
    skopeo.refuse_push = True
    poll("v1.4.0")
    (release_id,) = sent
    tasks.mirror_release(release_id)
    row = Release.objects.get(pk=release_id)
    assert row.mirror_state == "failed" and row.mirror_error == "copy_failed"
    (alert,) = alerts_of(mirroring.FAILED_ALERT)
    assert alert.severity == "warning" and alert.link == f"/releases/{row.pk}" and alert.audience == ""
    poll("v1.4.0")
    assert sent == [release_id]


def test_the_host_command_keeps_mirroring_an_unsigned_release(key, configured):
    github_, _ = configured
    github_.serve(release_json(()), tag="v1.2.0")
    row = make_release("v1.2.0")
    mirroring.run(row.pk, mirroring.HOST)  # an Owner on the host decides (deploy/RESTORE.md)
    row.refresh_from_db()
    assert row.mirror_state == "mirrored" and row.release_signature in (SignatureState.UNSIGNED,)


def test_without_a_key_mirror_now_still_mirrors_a_signed_release_unverified(no_key, configured):
    github_, _ = configured
    body = body_of(release_json(()))
    github_.serve(body, sig=TestKey().sign(body))
    row = make_release()
    tasks.mirror_release(str(row.pk))
    row.refresh_from_db()
    assert row.mirror_state == "mirrored" and row.release_signature in (SignatureState.UNVERIFIED,)


# --- concurrent polls -------------------------------------------------------------------------------------------------


@RACE
def test_two_concurrent_polls_queue_the_new_clients_run_once(monkeypatch):
    monkeypatch.setenv(release_signature.SIGNERS_ENV, TestKey().signers_line())
    sent: list[str] = []
    monkeypatch.setattr(tasks.mirror_release, "delay", lambda release_id: sent.append(release_id))
    services.poll_state()
    make_client(slug="client-a")
    make_client(slug="client-b")
    row = mirrored_release("v1.4.0", ("client-a", "client-b"), ["client-a"])
    entered, release = _pause_after(monkeypatch, auto_mirror, "decide", "first")
    results: dict = {}
    one = _run_named("first", lambda: services.record_releases(fetched("v1.4.0"), services.SYSTEM), results)
    assert entered.wait(timeout=10)  # the first poll marked the release and holds its row lock
    two = _run_named("second", lambda: services.record_releases(fetched("v1.4.0"), services.SYSTEM), results)
    _wait_until(lambda: _lock_waiters() >= 1, "the second poll to wait on the release's row lock")
    release.set()
    _join(one, two)
    assert isinstance(results["first"], services.Outcome), results["first"]
    assert isinstance(results["second"], services.Outcome), results["second"]
    assert sent == [str(row.pk)]
    assert AuditEvent.objects.filter(action="release.mirror_requested").count() == 1


@RACE
def test_two_concurrent_polls_queue_a_new_release_once(monkeypatch):
    monkeypatch.setenv(release_signature.SIGNERS_ENV, TestKey().signers_line())
    sent: list[str] = []
    monkeypatch.setattr(tasks.mirror_release, "delay", lambda release_id: sent.append(release_id))
    services.poll_state()
    entered, release = _pause_after(monkeypatch, services, "_insert", "first")
    results: dict = {}
    one = _run_named("first", lambda: services.record_releases(fetched("v1.4.0"), services.SYSTEM), results)
    assert entered.wait(timeout=10)
    two = _run_named("second", lambda: services.record_releases(fetched("v1.4.0"), services.SYSTEM), results)
    _wait_until(lambda: _lock_waiters() >= 1, "the second poll to wait on the tag's unique index")
    release.set()
    _join(one, two)
    assert sent == [str(Release.objects.get(tag="v1.4.0").pk)]


# --- Mirror now (the API) ---------------------------------------------------------------------------------------------


@pytest.fixture
def manager(db, clock, sent):
    return sign_in(clock, "releases.manager@example.test", {"releases.manage": "all"})


def test_mirror_now_marks_the_release_queued_and_refuses_a_second_request(manager, sent, no_key):
    row = make_release()
    response = manager.send("post", f"/api/releases/{row.pk}/mirror/", {})
    assert response.status_code == 202, response.content
    shown = response.json()["release"]
    assert shown["mirror_queued_at"] is not None and shown["mirror_started_at"] is None
    assert (shown["mirror_images_done"], shown["mirror_images_total"], shown["mirror_error"]) == (0, 0, "")
    again = manager.send("post", f"/api/releases/{row.pk}/mirror/", {})
    assert again.status_code == 409 and again.json()["code"] == "mirror_running"


def test_mirror_now_takes_a_release_stored_unsigned_that_is_signed_now(manager, sent, key, configured):
    """Review F2: the stored state is not the judge; the run fetches the pair again and it now verifies."""
    github_, _ = configured
    body = body_of(release_json(()))
    row = make_release(
        release_json=body,
        release_signature=SignatureState.UNSIGNED,
        release_json_sha256=hashlib.sha256(body).hexdigest(),
        mirror_state=MirrorState.MIRRORED,
    )
    github_.serve(body, sig=key.sign(body))  # the platform signed it since
    response = manager.send("post", f"/api/releases/{row.pk}/mirror/", {})
    assert response.status_code == 202, response.content
    tasks.mirror_release(str(row.pk))
    row.refresh_from_db()
    assert row.mirror_state == "mirrored" and row.mirror_error == ""
    assert row.release_signature in (SignatureState.VERIFIED,)


def test_mirror_now_takes_an_unsigned_release_without_a_key(manager, sent, no_key):
    body = body_of(release_json(()))
    row = make_release(
        release_json=body,
        release_signature=SignatureState.UNSIGNED,
        release_json_sha256=hashlib.sha256(body).hexdigest(),
    )
    assert manager.send("post", f"/api/releases/{row.pk}/mirror/", {}).status_code == 202


def test_a_reader_sees_the_runs_progress_and_its_result(clock):
    reader = sign_in(clock, "releases.reader@example.test", {"releases.view": "all"})
    row = make_release(
        mirror_run_id="00000000-0000-4000-8000-000000000002",
        mirror_started_at=timezone.now(),
        mirror_images_done=2,
        mirror_images_total=5,
    )
    shown = reader.send("get", f"/api/releases/{row.pk}/").json()
    assert (shown["mirror_images_done"], shown["mirror_images_total"]) == (2, 5)
    assert shown["mirror_started_at"] is not None and "mirror_run_id" not in shown
    assert "auto_mirror_cause" not in shown and "mirror_clients" not in shown and "release_json" not in shown


def test_the_poll_is_hourly_on_beat():
    entry = django_settings.CELERY_BEAT_SCHEDULE["releases-poll"]
    assert entry["task"] == "releases.tasks.poll_releases" and entry["schedule"] == 60 * 60


# --- review fixes (PR #150): a failed re-run keeps a mirrored release deployable; backfill; lost queue marks --------


def test_a_failed_new_clients_run_keeps_the_release_mirrored(key, configured, poll, sent):
    github_, skopeo = configured
    make_client(slug="client-a")
    body = body_of(release_json(("client-a", "client-b"), tag="v1.4.0"))
    github_.serve(body, tag="v1.4.0", sig=key.sign(body))
    poll("v1.4.0")
    (release_id,) = sent
    tasks.mirror_release(release_id)
    make_client(slug="client-b")
    poll("v1.4.0")
    skopeo.refuse_push = True  # the new client's copy fails
    tasks.mirror_release(release_id)
    row = Release.objects.get(pk=release_id)
    # its images are still in the registry: deploys of v1.4.0 go on (deployments' release_not_mirrored precheck)
    assert (row.mirror_state, row.mirror_error, row.mirror_clients) == ("mirrored", "copy_failed", ["client-a"])
    assert row.mirror_queued_at is None and row.mirror_run_id is None
    (alert,) = alerts_of(mirroring.FAILED_ALERT)
    assert alert.link == f"/releases/{row.pk}"
    poll("v1.4.0")
    assert sent == [release_id, release_id]  # a failed run keeps its cause: no retry every poll


def test_an_integrity_refusal_still_takes_mirrored_away(key, configured, poll, sent):
    github_, skopeo = configured
    body = body_of(release_json((), tag="v1.4.0"))
    github_.serve(body, tag="v1.4.0", sig=key.sign(body))
    poll("v1.4.0")
    (release_id,) = sent
    tasks.mirror_release(release_id)
    skopeo.registry[("edtech/edtech-backend", "v1.4.0")] = "sha256:" + "f" * 64  # another image under the tag
    MANIFESTS["sha256:" + "f" * 64] = b"{}"
    tasks.mirror_release(release_id)
    row = Release.objects.get(pk=release_id)
    assert (row.mirror_state, row.mirror_error) == ("refused", "tag_exists")


def _backfill():
    importlib.import_module("releases.migrations.0007_backfill_mirror_clients").backfill(apps, None)


def test_the_backfill_records_the_clients_a_release_already_covered_so_it_is_not_re_run(key, poll, sent):
    a, b = make_client(slug="client-a"), make_client(slug="client-b")
    row = mirrored_release("v1.4.0", ("client-a", "client-b"), [])  # mirrored before 0006: nothing recorded
    for client in (a, b):
        for app in ("frontend", "dashboard"):
            ReleaseImage.objects.create(
                release=row,
                app=app,
                client=client,
                repository=f"edtech/edtech-{app}-{client.slug}",
                digest=dig(f"{app}-{client.slug}"),
            )
    ReleaseImage.objects.create(release=row, app="backend", repository="edtech/edtech-backend", digest=dig("backend"))
    _backfill()
    row.refresh_from_db()
    assert row.mirror_clients == ["client-a", "client-b"]
    poll("v1.4.0")
    assert sent == []


def test_a_client_archived_then_restored_is_mirrored_again(key, configured, poll, sent):
    github_, _ = configured
    make_client(slug="client-a")
    b = make_client(slug="client-b")
    body = body_of(release_json(("client-a", "client-b", "client-c"), tag="v1.4.0"))
    github_.serve(body, tag="v1.4.0", sig=key.sign(body))
    poll("v1.4.0")
    (release_id,) = sent
    tasks.mirror_release(release_id)  # covers a and b
    Client.objects.filter(pk=b.pk).update(status=Client.Status.ARCHIVED)
    make_client(slug="client-c")
    poll("v1.4.0")
    tasks.mirror_release(release_id)  # covers a and c (b archived)
    row = Release.objects.get(pk=release_id)
    assert row.mirror_clients == ["client-a", "client-c"] and row.auto_mirror_cause == ""
    Client.objects.filter(pk=b.pk).update(status=Client.Status.ACTIVE)
    poll("v1.4.0")
    assert sent == [release_id, release_id, release_id]
    row.refresh_from_db()
    assert row.auto_mirror_cause == auto_mirror.clients_cause(["client-b"])


def test_the_sweep_answers_a_queue_mark_no_run_ever_took(key):
    old = timezone.now() - mirroring.STALE_AFTER - timedelta(minutes=1)
    lost = make_release("v1.4.0", mirror_queued_at=old)
    kept = mirrored_release("v1.3.0", (), [], mirror_queued_at=old)
    fresh = make_release("v1.5.0", mirror_queued_at=timezone.now())
    assert mirroring.sweep() == 2
    lost.refresh_from_db()
    kept.refresh_from_db()
    fresh.refresh_from_db()
    assert (lost.mirror_state, lost.mirror_error, lost.mirror_queued_at) == ("failed", "no_result", None)
    assert (kept.mirror_state, kept.mirror_error, kept.mirror_queued_at) == ("mirrored", "no_result", None)
    assert fresh.mirror_queued_at is not None and fresh.mirror_state == ""
    links = sorted(alert.link for alert in alerts_of(mirroring.FAILED_ALERT))
    assert links == sorted([f"/releases/{lost.pk}", f"/releases/{kept.pk}"])


def test_a_request_refused_because_a_run_is_under_way_no_longer_waits(key):
    row = make_release(
        mirror_run_id="00000000-0000-4000-8000-000000000003",
        mirror_started_at=timezone.now(),
        mirror_queued_at=timezone.now(),
    )
    tasks.mirror_release(str(row.pk))  # refused: mirror_running
    row.refresh_from_db()
    assert row.mirror_queued_at is None and row.mirror_run_id is not None


def test_an_invalid_key_says_so_in_the_warning(monkeypatch, poll, sent):
    monkeypatch.setenv(release_signature.SIGNERS_ENV, "edtech-release ssh-rsa sentinel-not-a-key")
    poll("v1.4.0")
    (alert,) = alerts_of(auto_mirror.SKIPPED_ALERT)
    assert "RELEASE_SIGNERS) is invalid" in alert.text and "has no release key" not in alert.text
