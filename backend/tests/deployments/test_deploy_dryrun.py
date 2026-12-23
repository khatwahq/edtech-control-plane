"""The wizard's first deploy step: the deploy pre-checks run dry."""

from datetime import timedelta

import pytest
from django.utils import timezone

from deployments.models import DeployJob, Deployment
from fleet.models import Client, Server
from onboarding.models import Onboarding
from releases.models import Release, ReleaseImage
from tests.onboarding.conftest import ONBOARDER
from tests.rbac.conftest import sign_in

from .conftest import PERMS, ask, world  # noqa: F401  (fixtures)
from .test_first_gated import boss, gated  # noqa: F401  (fixtures)
from .test_first_gated import fresh as gated_world  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db


@pytest.fixture
def actor(clock):
    return sign_in(clock, "wizard@example.test", {**ONBOARDER, **PERMS})


@pytest.fixture
def fresh(world):  # noqa: F811
    """The world's server before its first deploy: provisioned, nothing installed, no agent yet."""
    Server.objects.filter(pk=world.server.pk).update(  # guard: unscoped-ok: test
        status="provisioned", installed_release=None, installed_recorded_at=None
    )
    return world


def step(actor, client):
    row, _ = Onboarding.objects.get_or_create(client=client, defaults={"created_by": actor.user})
    response = actor.client.get(f"/api/onboarding/{row.pk}/checks/")
    assert response.status_code == 200, response.content
    found = next(item for item in response.json()["results"] if item["step"] == "deploy")
    return found["code"], found["status"]


def test_ready_and_nothing_is_created(actor, fresh):
    assert step(actor, fresh.client) == ("ready_to_deploy", "warn")
    assert not Deployment.objects.exists() and not DeployJob.objects.exists()  # guard: unscoped-ok: test


def test_a_server_that_runs_a_release(actor, world):  # noqa: F811
    assert step(actor, world.client) == ("release_running", "ok")


def test_what_is_missing_from_the_release(actor, fresh):
    ReleaseImage.objects.filter(app="dashboard").delete()
    assert step(actor, fresh.client) == ("release_not_built_for_client", "blocked")
    Release.objects.update(mirror_state="failed")
    assert step(actor, fresh.client) == ("release_not_mirrored", "blocked")
    Release.objects.update(withdrawn=True)
    assert step(actor, fresh.client) == ("no_release", "blocked")


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"status": "planned"}, "server_state"),
        ({"ssh_host_key_fingerprint": ""}, "host_key_not_pinned"),
        ({"host_hold_until": timezone.now() + timedelta(days=3650)}, "host_hold"),
    ],
)
def test_the_server_s_refusals(actor, fresh, change, problem):
    Server.objects.filter(pk=fresh.server.pk).update(**change)  # guard: unscoped-ok: test
    assert step(actor, fresh.client) == (problem, "blocked")


def test_no_server(actor, fresh):
    Server.objects.filter(pk=fresh.server.pk).update(status="decommissioned")  # guard: unscoped-ok: test
    assert step(actor, fresh.client) == ("server_missing", "blocked")


@pytest.mark.parametrize(
    ("stage", "perms"),
    [("uat", ONBOARDER), ("live", {**ONBOARDER, **PERMS})],
)
def test_without_the_client_s_deploy_permission(clock, fresh, stage, perms):
    Client.objects.filter(pk=fresh.client.pk).update(stage=stage)  # guard: unscoped-ok: test
    actor = sign_in(clock, "other@example.test", perms)
    assert step(actor, Client.objects.get(pk=fresh.client.pk)) == ("hidden", "off")


LIVE_PERMS = {**ONBOARDER, **PERMS, "deploy.live": "all"}


def go_live(client, *, opened=True):
    Client.objects.filter(pk=client.pk).update(  # guard: unscoped-ok: test
        stage="live", went_live_at=timezone.now() if opened else None
    )
    return Client.objects.get(pk=client.pk)


def nothing_created():
    return not Deployment.objects.exists() and not DeployJob.objects.exists()  # guard: unscoped-ok: test


PARITY = {
    "host_hold": lambda w: Server.objects.filter(pk=w.server.pk).update(  # guard: unscoped-ok: test
        host_hold_until=timezone.now() + timedelta(hours=1)
    ),
    "release_not_mirrored": lambda w: Release.objects.filter(pk=w.release.pk).update(mirror_state="failed"),
    "live_gate_closed": lambda w: go_live(w.client, opened=False),
}


@pytest.mark.parametrize("want", sorted(PARITY))
def test_the_dry_run_refuses_as_the_request_does(clock, fresh, want):
    actor = sign_in(clock, "wizard@example.test", LIVE_PERMS)
    PARITY[want](fresh)
    assert step(actor, fresh.client) == (want, "blocked")
    response = ask(actor, clock, fresh)
    assert response.status_code == 409 and response.json()["code"] == want, response.content
    assert nothing_created()


def test_a_live_client_needs_a_verified_release(clock, fresh):
    actor = sign_in(clock, "wizard@example.test", LIVE_PERMS)
    client = go_live(fresh.client)
    Release.objects.filter(pk=fresh.release.pk).update(release_signature="")
    assert step(actor, client) == ("release_not_signed", "blocked")


def test_an_owner_may_ship_the_file_with_the_first_deploy(boss, gated_world):  # noqa: F811
    assert step(boss, gated_world.client) == ("ready_with_features_file", "warn")
    assert nothing_created()


def test_anyone_else_needs_the_confirmed_file(actor, gated_world):  # noqa: F811
    assert step(actor, gated_world.client) == ("features_file_not_confirmed", "blocked")
