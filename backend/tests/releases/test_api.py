"""The releases API and the poll (phase 2 PR 2b): permissions per endpoint, the idempotent record, the integrity
rule (a moved tag never overwrites the first commit), withdraw and restore with versions, the cooldown, the fixed
error codes, the host command and the beat task, and what the audit log keeps (ids and counts only)."""

from __future__ import annotations

import pytest
from django.core.management import CommandError, call_command
from django.urls import get_resolver

from audit.models import AuditEvent
from releases import services, tasks
from releases.exceptions import Forbidden
from releases.models import Release, ReleasePollState

from .conftest import SHA_A, SHA_B, release, sha, sign_in

pytestmark = pytest.mark.django_db
CODES = {"network", "rate_limited", "unauthorized", "bad_response", "not_configured"}


def _error(response) -> str:
    return response.json().get("code", "")


def _cool_down_over():
    ReleasePollState.objects.filter(pk=1).update(last_attempt_at=None)


def _make(tag="v1.0.0", **fields) -> Release:
    defaults = {"commit_sha": SHA_A, "html_url": f"https://github.com/example-owner/example-repo/releases/tag/{tag}"}
    return Release.objects.create(tag=tag, **{**defaults, **fields})


@pytest.fixture
def manager(db, clock):
    return sign_in(clock, "releases.manager@example.test", {"releases.manage": "all"})


# --- permissions ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("held", [None, "releases.view", "releases.manage", "servers.manage"])
def test_every_endpoint_answers_403_without_its_permission(clock, held, fake_github):
    fake_github.serve({}, [])
    actor = sign_in(clock, f"r-{held or 'none'}@example.test", {held: "all"} if held else {})
    row = _make()
    readers, managers = {"releases.view", "releases.manage"}, {"releases.manage"}
    routes = [
        ("get", "/api/releases/", None, readers),
        ("get", f"/api/releases/{row.pk}/", None, readers),
        ("get", "/api/releases/poll/", None, readers),
        ("post", "/api/releases/poll/", {}, managers),
        ("post", f"/api/releases/{row.pk}/withdraw/", {"version": 1}, managers),
        ("post", f"/api/releases/{row.pk}/restore/", {"version": 1}, managers),
    ]
    for method, path, body, opens in routes:
        response = actor.get(path) if method == "get" else actor.send(method, path, body)
        if held in opens:
            assert response.status_code not in (401, 403), (held, method, path, response.content)
        else:
            assert response.status_code == 403, (held, method, path, response.status_code)


def test_anonymous_requests_are_refused(client):
    for path in ("/api/releases/", "/api/releases/poll/"):
        assert client.get(path).status_code in (401, 403)
        assert client.post(path).status_code in (401, 403)


def test_no_route_deletes_a_release(manager):
    row = _make()
    assert manager.send("delete", f"/api/releases/{row.pk}/").status_code == 405
    assert manager.send("delete", "/api/releases/").status_code == 405
    names = [p for p in get_resolver().reverse_dict if isinstance(p, str) and p.startswith("releases-")]
    assert names and not [p for p in names if "delete" in p]
    assert Release.objects.filter(pk=row.pk).exists()


# --- polling: idempotent, strict, integrity ---------------------------------------------------------------------------


def test_a_poll_records_releases_once_and_a_second_poll_changes_nothing(manager, fake_github):
    fake_github.serve(
        {"v1.0.0": sha(1), "v1.1.0-rc.1": sha(2), "bogus": sha(3)},
        [release("v1.0.0"), release("v1.1.0-rc.1", prerelease=True), release("bogus")],
    )
    first = manager.send("post", "/api/releases/poll/", {})
    assert first.status_code == 200, first.content
    assert {k: first.json()[k] for k in ("new", "unchanged", "ignored", "alerts")} == {
        "new": 2,
        "unchanged": 0,
        "ignored": 1,
        "alerts": 0,
    }
    assert first.json()["state"]["releases_seen"] == 2 and first.json()["state"]["last_error_code"] == ""
    _cool_down_over()
    second = manager.send("post", "/api/releases/poll/", {}).json()
    assert (second["new"], second["unchanged"]) == (0, 2)
    assert Release.objects.count() == 2
    rc = Release.objects.get(tag="v1.1.0-rc.1")
    assert rc.prerelease and rc.commit_sha == sha(2) and rc.version == 1
    listed = manager.get("/api/releases/?prerelease=true").json()["results"]
    assert [r["tag"] for r in listed] == ["v1.1.0-rc.1"] and "body" not in listed[0]
    assert [r["tag"] for r in manager.get("/api/releases/?search=v1.0").json()["results"]] == ["v1.0.0"]
    assert manager.get("/api/releases/?withdrawn=maybe").status_code == 400


def test_a_moved_tag_keeps_the_first_commit_and_raises_one_alert(manager, fake_github):
    fake_github.serve({"v1.0.0": SHA_A}, [release("v1.0.0")])
    manager.send("post", "/api/releases/poll/", {})
    row = Release.objects.get(tag="v1.0.0")
    fake_github.serve({"v1.0.0": SHA_B}, [release("v1.0.0")])  # someone moved the tag on GitHub
    for _ in range(2):
        _cool_down_over()
        outcome = manager.send("post", "/api/releases/poll/", {}).json()
        assert (outcome["new"], outcome["unchanged"], outcome["alerts"]) == (0, 0, 1)
    row.refresh_from_db()
    assert row.commit_sha == SHA_A and row.integrity_alert and row.version == 2
    moved = AuditEvent.objects.filter(action="release.tag_moved")
    assert moved.count() == 1  # audited when the alert turns on, not on every poll
    assert moved.get().details == {"release_id": str(row.pk), "fields": ["commit_sha"]}
    assert [r["tag"] for r in manager.get("/api/releases/?integrity_alert=true").json()["results"]] == ["v1.0.0"]


def test_the_poll_audit_carries_counts_only(manager, fake_github):
    fake_github.serve({"v9.9.9": SHA_A}, [release("v9.9.9")])
    manager.send("post", "/api/releases/poll/", {})
    event = AuditEvent.objects.get(action="release.poll")
    assert event.details == {"new": 1, "unchanged": 0, "ignored": 0, "alerts": 0}
    stored = str(list(AuditEvent.objects.values_list("details", "target_type", "target_id")))
    for text in ("v9.9.9", "example-repo", "https://", SHA_A, "script"):
        assert text not in stored


# --- cooldown and failures --------------------------------------------------------------------------------------------


def test_a_second_poll_within_the_cooldown_is_refused_without_a_request(manager, fake_github, clock):
    fake_github.serve({}, [])
    assert manager.send("post", "/api/releases/poll/", {}).status_code == 200
    sent = len(fake_github.requests)
    again = manager.send("post", "/api/releases/poll/", {})
    assert again.status_code == 429 and _error(again) == "throttled" and again.json()["reason"] == "cooldown"
    assert 1 <= again.json()["retry_after"] <= 61 and again.headers["Retry-After"] == str(again.json()["retry_after"])
    assert len(fake_github.requests) == sent
    with pytest.raises(CommandError, match="cooldown"):
        call_command("poll_releases")
    assert len(fake_github.requests) == sent


def test_a_failed_poll_also_starts_the_cooldown(manager, fake_github):
    fake_github.answer(500)
    assert manager.send("post", "/api/releases/poll/", {}).status_code == 502
    assert manager.send("post", "/api/releases/poll/", {}).status_code == 429
    assert len(fake_github.requests) == 1


@pytest.mark.parametrize(
    ("setup", "expected", "http"),
    [
        (lambda f, m: f.answer(500), "bad_response", 502),
        (lambda f, m: f.answer(401), "unauthorized", 502),
        (lambda f, m: f.answer(429), "rate_limited", 502),
        (lambda f, m: setattr(f, "error", OSError("down")), "network", 502),
        (lambda f, m: m.setenv("RELEASES_GITHUB_REPO", ""), "not_configured", 503),
    ],
)
def test_failures_are_recorded_as_fixed_codes(manager, fake_github, monkeypatch, setup, expected, http):
    setup(fake_github, monkeypatch)
    response = manager.send("post", "/api/releases/poll/", {})
    assert response.status_code == http and _error(response) == expected
    assert response.json()["message"] == "The release poll failed; see the error code."
    state = manager.get("/api/releases/poll/").json()
    assert state["last_error_code"] == expected and state["consecutive_failures"] == 1
    assert ReleasePollState.objects.get().last_error_code in CODES
    _cool_down_over()
    fake_github.error = None
    monkeypatch.setenv("RELEASES_GITHUB_REPO", "example-owner/example-repo")
    fake_github.serve({}, [])
    manager.send("post", "/api/releases/poll/", {})
    assert manager.get("/api/releases/poll/").json()["consecutive_failures"] == 0


def test_the_command_and_the_beat_task_poll_as_host_and_system(db, fake_github):
    fake_github.serve({"v1.0.0": SHA_A}, [release("v1.0.0")])
    call_command("poll_releases")
    _cool_down_over()
    tasks.poll_releases.delay()
    labels = list(
        AuditEvent.objects.filter(action="release.poll").order_by("seq").values_list("actor_label", flat=True)
    )
    assert labels == ["host", "system"]
    _cool_down_over()
    fake_github.answer(500)
    with pytest.raises(CommandError, match="poll failed: bad_response"):
        call_command("poll_releases")
    _cool_down_over()
    tasks.poll_releases.delay()  # a failure in beat is recorded in the state, not raised
    assert ReleasePollState.objects.get().consecutive_failures == 2


# --- withdraw and restore ---------------------------------------------------------------------------------------------


def test_withdraw_and_restore_with_versions(manager):
    row = _make()
    path = f"/api/releases/{row.pk}/"
    missing = manager.send("post", f"{path}withdraw/", {})
    assert missing.status_code == 428 and _error(missing) == "version_required"
    done = manager.send("post", f"{path}withdraw/", {"version": 1})
    assert done.status_code == 200 and done.json()["withdrawn"] and done.json()["version"] == 2
    stale = manager.send("post", f"{path}restore/", {"version": 1})
    assert stale.status_code == 409 and _error(stale) == "stale_version"
    assert stale.json()["version"] == 2 and stale.json()["current"]["withdrawn"] is True
    assert manager.send("post", f"{path}withdraw/", {"version": 2}).json()["code"] == "already_withdrawn"
    assert [r["tag"] for r in manager.get("/api/releases/?withdrawn=true").json()["results"]] == ["v1.0.0"]
    restored = manager.send("post", f"{path}restore/", {"version": 2})
    assert restored.status_code == 200 and not restored.json()["withdrawn"]
    assert manager.send("post", f"{path}withdraw/", {"version": 3, "tag": "v9.0.0"}).status_code == 400
    actions = list(
        AuditEvent.objects.filter(action__startswith="release.").order_by("seq").values_list("action", "outcome")
    )
    assert actions == [("release.withdraw", "success"), ("release.restore", "refused"), ("release.restore", "success")]
    assert AuditEvent.objects.get(action="release.withdraw").details == {"release_id": str(row.pk)}


def test_a_withdrawn_release_stays_in_history_and_polls_keep_it(manager, fake_github):
    row = _make(commit_sha=SHA_A, withdrawn=True)
    fake_github.serve({"v1.0.0": SHA_A}, [release("v1.0.0")])
    assert manager.send("post", "/api/releases/poll/", {}).json()["unchanged"] == 1
    row.refresh_from_db()
    assert row.withdrawn and Release.objects.count() == 1


def test_services_refuse_without_the_permission(clock):
    viewer = sign_in(clock, "viewer.r@example.test", {"releases.view": "all"})
    row = _make()
    with pytest.raises(Forbidden, match=r"releases\.manage"):
        services.withdraw(viewer.user, row, version=1)
    with pytest.raises(Forbidden, match=r"releases\.manage"):
        services.poll(viewer.user)


def test_an_older_poll_finishing_late_does_not_overwrite_a_newer_polls_state(db):
    services.poll_state()
    older = services.timezone.now()
    ReleasePollState.objects.filter(pk=1).update(
        last_attempt_at=older + services.COOLDOWN, last_error_code="network", consecutive_failures=3
    )  # a newer poll claimed and failed meanwhile
    services.record_releases(services.github.Fetched([], 0), services.SYSTEM, claimed_at=older)
    services._failed("bad_response", claimed_at=older)
    state = ReleasePollState.objects.get()
    assert state.consecutive_failures == 3 and state.last_success_at is None
    assert state.last_error_code in {"network"}  # the newer failure, untouched
