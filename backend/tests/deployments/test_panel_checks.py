"""The wizard's panel-wide checks (GET /api/onboarding/panel-checks/)."""

from datetime import timedelta

import pytest
from django.utils import timezone

from deployments import panel_checks
from monitoring.models import ProviderSync
from tests.envbackup.conftest import public_key
from tests.onboarding.conftest import ONBOARDER, sign_in

from .test_prepare import FROM, verified_release

pytestmark = pytest.mark.django_db

URL = "/api/onboarding/panel-checks/"


@pytest.fixture(autouse=True)
def unset(settings):
    settings.REMOTE_PREPARE_FROM = ""
    settings.ENV_BACKUP_RECIPIENT = ""
    settings.CLOUDFLARE_ACCOUNT_ID = ""
    settings.CLOUDFLARE_PANEL_ADDRESSES = []


def checks(actor):
    response = actor.client.get(URL)
    assert response.status_code == 200, response.content
    assert response["Cache-Control"] == "no-store"
    rows = response.json()["results"]
    assert [(row["check"], row["step"]) for row in rows] == [(c, s) for c, s, _ in panel_checks.CHECKS]
    assert all(set(row) == {"check", "step", "code", "status"} for row in rows)
    return {row["check"]: (row["code"], row["status"]) for row in rows}


@pytest.fixture
def actor(clock):
    return sign_in(clock, "onboarder@example.test", ONBOARDER)


def test_a_panel_with_nothing_set(actor):
    assert checks(actor) == {
        "prepare_address": ("address_missing", "blocked"),
        "prepare_release": ("no_usable_release", "blocked"),
        "recovery_key": ("not_configured", "off"),
        "cloudflare": ("not_configured", "off"),
        "contabo": ("contabo_never_read", "warn"),
    }


def test_a_panel_set_up_and_no_value_in_the_answer(actor, settings):
    settings.REMOTE_PREPARE_FROM = FROM
    settings.ENV_BACKUP_RECIPIENT = public_key()
    settings.CLOUDFLARE_ACCOUNT_ID = "0" * 32
    settings.CLOUDFLARE_PANEL_ADDRESSES = ["198.51.100.7"]
    release = verified_release()
    now = timezone.now()
    ProviderSync.objects.create(pk=1, outcome="ok", attempted_at=now, succeeded_at=now)

    assert {status for _, status in checks(actor).values()} == {"ok"}
    body = actor.client.get(URL).content.decode()
    for value in (FROM, "ssh-ed25519", "0" * 32, "198.51.100.7", release.tag):
        assert value not in body


@pytest.mark.parametrize("account", ["", "0" * 32])
def test_values_that_are_there_but_unusable(actor, settings, account):
    settings.ENV_BACKUP_RECIPIENT = "not a key"
    settings.CLOUDFLARE_ACCOUNT_ID = account
    settings.CLOUDFLARE_PANEL_ADDRESSES = ["not an address"]
    verified_release(body=b'{"schema": 1}\n')  # no server scripts
    got = checks(actor)
    assert got["recovery_key"] == ("recovery_key_invalid", "warn")
    assert got["cloudflare"] == ("cloudflare_incomplete", "warn")
    assert got["prepare_release"] == ("no_usable_release", "blocked")


@pytest.mark.parametrize(
    ("outcome", "age", "expected"),
    [
        ("not_configured", None, ("not_configured", "off")),
        ("unauthorized", timedelta(), ("contabo_read_failed", "warn")),
        ("ok", timedelta(hours=2), ("contabo_read_old", "warn")),
        ("ok", timedelta(minutes=20), ("contabo_read", "ok")),
    ],
)
def test_the_last_contabo_read(actor, outcome, age, expected):
    succeeded = None if age is None else timezone.now() - age
    ProviderSync.objects.create(pk=1, outcome=outcome, succeeded_at=succeeded)
    assert checks(actor)["contabo"] == expected


@pytest.mark.parametrize(
    ("perms", "status"),
    [(None, 401), ({}, 403), ({"clients.view": "all", "clients.manage": "all", "servers.manage": "all"}, 403)],
)
def test_who_may_read_the_panel_checks(clock, client, perms, status):
    http = client if perms is None else sign_in(clock, "other@example.test", perms).client
    assert http.get(URL).status_code == status


def test_writes_are_refused(actor):
    assert actor.send("post", URL, {}).status_code == 405
