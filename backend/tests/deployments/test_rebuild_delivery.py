"""GAP 8b: delivering an accepted client rebuild to a server that already runs the version (platform PR #205, its
DEPLOY_SCRIPT.md "Same version, new signed images"). Every case goes through the deploy request, its pre-checks, the
dry-run, the confirmation and the run, with SSH faked (tests/deployments/conftest.py)."""

from __future__ import annotations

import hashlib
from datetime import timedelta

import pytest
from django.utils import timezone

from deployments import services
from deployments.models import Deployment
from fleet.models import Server
from notifications.models import Alert
from releases.models import ReleaseRebuild

from .conftest import ask, confirm, dry, events, line, result, run
from .test_flow import _report

TAG = "v1.1.0"
CHANGED = [line("verify"), line("same_version_check", "planned"), line("update_images", "planned"),
           result("dry-run", 0, version=TAG, changed_services=["frontend", "dashboard"])]  # fmt: skip
UPDATED = [line("verify"), line("images"), line("same_version_check"), line("verify_images"), line("update_images"),
           line("verify"), result("updated_images", 0, version=TAG, changed_services=["frontend"])]  # fmt: skip


def digest(name: str) -> str:
    return "sha256:" + hashlib.sha256(name.encode()).hexdigest()


def accept_rebuild(world, user, *, when=None, number=1) -> ReleaseRebuild:
    """An Owner's accepted rebuild of client-a's images for v1.1.0 (the row as releases.rebuilds leaves it)."""
    return ReleaseRebuild.objects.create(
        release=world.release, client=world.client, slug="client-a", number=number, tag=f"{TAG}-r{number}",
        old_frontend_digest=digest("old-frontend"), old_dashboard_digest=digest("old-dashboard"),
        new_frontend_digest=digest("new-frontend"), new_dashboard_digest=digest("new-dashboard"),
        base_sha256=hashlib.sha256(b"old").hexdigest(), release_json_sha256=hashlib.sha256(b"new").hexdigest(),
        release_json=b'{"version":"v1.1.0"}', release_json_sig=b"made-up signature",
        state=ReleaseRebuild.State.ACCEPTED, accepted_by=user, accepted_at=when or timezone.now(),
    )  # fmt: skip


@pytest.fixture
def on_version(world):
    """The server already runs v1.1.0 (its old images)."""
    Server.objects.filter(pk=world.server.pk).update(installed_release=world.release)
    world.server.refresh_from_db()
    return world


def requested(deployer, clock, world) -> Deployment:
    response = ask(deployer, clock, world)
    assert response.status_code == 202, response.content
    return Deployment.objects.get(pk=response.json()["deployments"][0]["id"])


def queued(deployer, clock, fake, world, dry_lines=CHANGED) -> Deployment:
    row = dry(fake, requested(deployer, clock, world), dry_lines)
    assert row.state == "awaiting_confirmation", row.dry_run_result
    assert confirm(deployer, clock, row).status_code == 200
    assert deployer.send("post", f"/api/deployments/{row.pk}/run/").status_code == 202
    return Deployment.objects.get(pk=row.pk)


def settle():
    services.tick(now=timezone.now() + timedelta(minutes=11))


def test_without_an_accepted_rebuild_the_same_version_is_refused(deployer, clock, on_version, fake):
    response = ask(deployer, clock, on_version)
    assert response.status_code == 409 and response.json()["code"] == "same_version"


def test_images_that_change_are_delivered_and_verified_then_the_same_version_is_refused_again(
    deployer, clock, on_version, fake
):
    accept_rebuild(on_version, deployer.user)
    row = queued(deployer, clock, fake, on_version)
    assert (row.kind, row.from_version) == ("update", TAG)
    services.chain_events()
    assert events("deployment.dry_run_finished")[-1].details["changed_services"] == ["frontend", "dashboard"]
    row = run(fake, row, UPDATED)
    assert (row.state, row.result, row.expected_version) == ("verifying", "updated_images", TAG)
    services.chain_events()
    assert events("deployment.finished")[-1].details["changed_services"] == ["frontend"]
    _report(on_version.server, TAG)
    services.tick()
    row.refresh_from_db()
    assert row.state == "verified"
    response = ask(deployer, clock, on_version)  # delivered: nothing more to deploy
    assert response.status_code == 409 and response.json()["code"] == "same_version"


def test_a_dry_run_with_an_empty_changed_services_stops(deployer, clock, on_version, fake):
    accept_rebuild(on_version, deployer.user)
    lines = [line("verify"), result("dry-run", 0, version=TAG, changed_services=[])]
    row = dry(fake, requested(deployer, clock, on_version), lines)
    assert (row.state, row.dry_run_result) == ("dry_run_failed", "rebuild_images_unchanged")


def test_a_dry_run_from_a_deploy_sh_without_the_re_pull_stops(deployer, clock, on_version, fake):
    accept_rebuild(on_version, deployer.user)
    lines = [line("unchanged", "planned"), line("verify", "planned"), result("dry-run", 0, version=TAG)]
    row = dry(fake, requested(deployer, clock, on_version), lines)
    assert (row.state, row.dry_run_result) == ("dry_run_failed", "deploy_script_too_old")


def test_a_run_that_answers_unchanged_is_not_a_delivery(deployer, clock, on_version, fake):
    accept_rebuild(on_version, deployer.user)
    row = run(fake, queued(deployer, clock, fake, on_version), [line("verify"), result("unchanged", 0, version=TAG)])
    assert (row.state, row.result) == ("failed_nothing_changed", "rebuild_not_delivered")
    services.chain_events()
    (alert,) = Alert.objects.filter(kind=services.FAILED)
    assert alert.severity == "warning"
    assert "This server's deploy.sh is too old to pick up rebuilt images; re-run the v1.3.0 setup" in alert.text
    settle()
    assert ask(deployer, clock, on_version).status_code == 202  # still owed: it can be deployed again


def test_a_differing_backend_stops_the_dry_run_and_the_run_with_nothing_changed(deployer, clock, on_version, fake):
    accept_rebuild(on_version, deployer.user)
    refused = [line("verify"), line("same_version_check", "failed", 11), result("dry-run", 11, version=TAG)]
    row = dry(fake, requested(deployer, clock, on_version), refused, exit_status=11)
    assert (row.state, row.dry_run_result) == ("dry_run_failed", "same_version_check")
    settle()
    aborted = [line("images"), line("same_version_check", "failed", 11), result("aborted", 11, version=TAG)]
    row = run(fake, queued(deployer, clock, fake, on_version), aborted, 11)
    assert (row.state, row.result) == ("failed_nothing_changed", "same_version_check")


def test_a_rolled_back_update_verifies_the_old_images_and_is_not_retried(deployer, clock, on_version, fake, sent):
    accept_rebuild(on_version, deployer.user)
    back = [line("update_images"), line("verify", "failed", 1), line("rollback"), line("rollback_verify"),
            result("rolled_back", 20, version=TAG, changed_services=["frontend"])]  # fmt: skip
    row = run(fake, queued(deployer, clock, fake, on_version), back, 20)
    assert (row.state, row.result, row.expected_version) == ("verifying", "rolled_back", TAG)
    _report(on_version.server, TAG)
    services.tick()
    row.refresh_from_db()
    assert row.state == "verified_rolled_back"
    sent.clear()
    settle()
    assert sent == [] and Deployment.objects.count() == 1  # nothing retries it
    assert ask(deployer, clock, on_version).status_code == 202  # a person may deploy it again


def test_a_deploy_from_an_older_version_after_the_acceptance_delivers_the_rebuild(deployer, clock, world, fake):
    accept_rebuild(world, deployer.user, when=timezone.now() - timedelta(minutes=5))
    row = dry(fake, requested(deployer, clock, world))
    assert confirm(deployer, clock, row).status_code == 200
    assert deployer.send("post", f"/api/deployments/{row.pk}/run/").status_code == 202
    run(fake, Deployment.objects.get(pk=row.pk))
    _report(world.server, TAG)
    services.tick()
    world.server.refresh_from_db()
    assert world.server.installed_release_id == world.release.pk
    response = ask(deployer, clock, world)
    assert response.status_code == 409 and response.json()["code"] == "same_version"


def test_an_acceptance_after_the_last_delivery_makes_the_same_version_due_again(deployer, clock, on_version, fake):
    accept_rebuild(on_version, deployer.user, when=timezone.now() - timedelta(hours=2))
    row = run(fake, queued(deployer, clock, fake, on_version), UPDATED)
    _report(on_version.server, TAG)
    services.tick()
    assert Deployment.objects.get(pk=row.pk).state == "verified"
    assert ask(deployer, clock, on_version).status_code == 409
    accept_rebuild(on_version, deployer.user, number=2)
    assert ask(deployer, clock, on_version).status_code == 202
