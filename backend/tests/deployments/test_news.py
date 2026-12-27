"""The inbox message that a deployment succeeded: once, after the server itself reported the version, and never for a
run that ended any other way."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from deployments import services
from deployments.models import Deployment
from notifications import services as notifications
from notifications.models import Alert, Notification
from remote import registry

from .conftest import line, result, run, to_queued
from .test_flow import _report

pytestmark = pytest.mark.django_db
WARNED = [line("preflight"), line("backup"), line("switch"), line("verify"), line("prune", "warning"),
          result("deployed", 0)]  # fmt: skip


def told() -> list[Alert]:
    return list(Alert.objects.filter(kind=services.SUCCEEDED))  # guard: unscoped-ok: test


def test_a_verified_deployment_is_told_once(deployer, clock, world, fake):
    row = run(fake, to_queued(deployer, clock, fake, world))
    services.tick()
    assert told() == []  # finished, but the server has not said so yet
    _report(world.server, "v1.1.0")
    services.tick()
    services.tick()
    (news,) = told()
    assert news.message and (news.subject_type, news.subject_id) == ("server", world.server.pk)
    assert news.link == f"/deployments/{row.pk}"
    assert "v1.1.0" in news.text and world.server.label in news.text and world.server.address not in news.text
    assert not Notification.objects.filter(alert=news).exists()  # guard: unscoped-ok: test


def test_a_deployment_that_ended_with_a_warning_keeps_its_alert_and_no_message(deployer, clock, world, fake):
    row = run(fake, to_queued(deployer, clock, fake, world), lines=WARNED)
    _report(world.server, "v1.1.0")
    services.tick()
    row.refresh_from_db()
    assert row.state == "verified" and told() == []
    assert Alert.objects.filter(kind=services.FAILED, resolved_at=None).exists()  # guard: unscoped-ok: test


def test_a_deployment_whose_pull_password_may_still_work_is_not_told(deployer, clock, world, fake, monkeypatch):
    """Its run opened a critical alert, and that is what people should read."""

    def stuck(slug, password=None):
        raise registry.RegistryRefused("revoke_not_confirmed")

    row = to_queued(deployer, clock, fake, world)
    monkeypatch.setattr(registry, "revoke", stuck)
    row = run(fake, row)
    _report(world.server, "v1.1.0")
    services.tick()
    row.refresh_from_db()
    assert row.state == "verified" and told() == []
    assert Alert.objects.filter(kind=services.NOT_REVOKED, resolved_at=None).exists()  # guard: unscoped-ok: test


@pytest.mark.parametrize(
    "lines, exit_status, running",
    [([line("preflight"), result("aborted", 10)], 10, "v1.0.0"),
     ([line("switch"), line("rollback"), result("rolled_back", 20)], 20, "v1.0.0")],
)  # fmt: skip
def test_a_failed_or_rolled_back_deployment_is_not_told(deployer, clock, world, fake, lines, exit_status, running):
    run(fake, to_queued(deployer, clock, fake, world), lines=lines, exit_status=exit_status)
    _report(world.server, running)
    services.tick()
    assert told() == []


def test_a_version_the_server_never_reported_is_not_told(deployer, clock, world, fake):
    row = run(fake, to_queued(deployer, clock, fake, world))
    services.tick(timezone.now() + timedelta(minutes=11))
    row.refresh_from_db()
    assert row.state == "degraded" and told() == []


def test_a_message_that_cannot_be_written_changes_nothing_and_is_tried_again(deployer, clock, world, fake, monkeypatch):
    row = run(fake, to_queued(deployer, clock, fake, world))
    _report(world.server, "v1.1.0")
    with monkeypatch.context() as patch:
        patch.setattr(notifications, "_clean", lambda *args, **kwargs: 1 / 0)
        services.tick()
    row.refresh_from_db()
    assert row.state == "verified" and told() == []
    services.tick()
    assert len(told()) == 1


def test_an_old_deployment_is_not_told(deployer, clock, world, fake, monkeypatch):
    row = run(fake, to_queued(deployer, clock, fake, world))
    _report(world.server, "v1.1.0")
    with monkeypatch.context() as patch:
        patch.setattr(services, "_tell_succeeded", lambda now: None)  # as the release before this one
        services.tick()
    long_ago = timezone.now() - services.TELL_WINDOW - timedelta(minutes=1)
    old = Deployment.objects.filter(pk=row.pk, state="verified")  # guard: unscoped-ok: test
    assert old.update(settled_at=long_ago) == 1
    services.tick()
    assert told() == []
