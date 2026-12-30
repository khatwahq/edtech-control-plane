"""The Prepare dry run: the Prepare GET's ``blockers`` and the wizard's prepare step."""

import pytest

from deployments import provisioning
from deployments.models import ServerPrepare
from fleet.models import Server, ServerCredential
from onboarding.models import Onboarding
from tests.fleet.conftest import make_server
from tests.onboarding.conftest import ONBOARDER
from tests.rbac.conftest import sign_in

from .test_prepare import LABEL, boss, url, world  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db


def onboarding_of(client, user):
    return Onboarding.objects.create(client=client, created_by=user)


def step(actor, row):
    response = actor.client.get(f"/api/onboarding/{row.pk}/checks/")
    assert response.status_code == 200, response.content
    found = next(item for item in response.json()["results"] if item["step"] == "prepare")
    return found["code"], found["status"]


def test_nothing_in_the_way(boss, world):  # noqa: F811
    assert boss.get(url(world)).json()["blockers"] == []
    assert step(boss, onboarding_of(world.client, boss.user)) == ("ready_to_prepare", "warn")
    assert not ServerPrepare.objects.exists()  # guard: unscoped-ok: test


STEP_CODES = ["no_access_key", "no_recovery_key", "endpoints_not_configured", "no_features_key", "no_contact_email"]


def test_every_blocker_is_listed_and_the_first_is_the_request_s(boss, clock, world, settings):  # noqa: F811
    settings.REMOTE_PREPARE_FROM = ""
    Server.objects.filter(pk=world.server.pk).update(address="")  # guard: unscoped-ok: test
    ServerCredential.objects.filter(server=world.server).delete()  # guard: unscoped-ok: test
    world.release.delete()

    codes = boss.get(url(world)).json()["blockers"]
    assert codes == [
        "no_address",
        "not_configured",
        "no_usable_release",
        *STEP_CODES,  # known before a release that needs them is here (QA on #429)
        "no_provisioning_key",
        "no_edtech_ops_key",
    ]
    assert step(boss, onboarding_of(world.client, boss.user)) == ("no_address", "blocked")
    body = {"release": "00000000-0000-0000-0000-000000000000", "confirm": LABEL}
    assert boss.send("post", url(world), body).json()["code"] == codes[0]


@pytest.mark.parametrize(
    ("state", "expected"),
    [("ok", ("prepared", "ok")), ("key_left", ("prepared_key_left", "warn")), ("failed", ("ready_to_prepare", "warn"))],
)
def test_the_newest_prepare(boss, world, state, expected):  # noqa: F811
    ServerPrepare.objects.create(  # guard: unscoped-ok: test
        server=world.server, client=world.client, release=world.release, requested_by=boss.user, state=state,
        deadline="2030-01-01T00:00:00Z",
    )  # fmt: skip
    assert step(boss, onboarding_of(world.client, boss.user)) == expected


def test_a_server_past_prepare_wins_over_a_blocked_one(boss, world):  # noqa: F811
    row = onboarding_of(world.client, boss.user)
    make_server(label="second", status="planned", client=world.client)
    assert step(boss, row) == ("ready_to_prepare", "warn")
    Server.objects.filter(pk=world.server.pk).update(status="ready")  # guard: unscoped-ok: test
    assert step(boss, row) == ("server_in_service", "ok")


def test_no_server(boss):  # noqa: F811
    from tests.fleet.conftest import make_client

    assert step(boss, onboarding_of(make_client(slug="bare-co"), boss.user)) == ("server_missing", "blocked")


def test_only_an_owner_learns_about_prepare(clock, boss, world):  # noqa: F811
    staff = sign_in(clock, "onboarder@example.test", ONBOARDER)
    assert step(staff, onboarding_of(world.client, boss.user)) == ("hidden", "off")


def test_the_release_rule_is_the_request_s(world):  # noqa: F811
    assert provisioning.has_usable_release()
    world.release.withdrawn = True
    world.release.save()
    assert not provisioning.has_usable_release()
