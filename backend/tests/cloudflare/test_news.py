"""The inbox message that a client's domain is connected: the wizard's own "ok" (an active zone, the four names at the
server), once, and never for one connected long ago."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from cloudflare import news, services, wizard_check
from cloudflare.models import DomainSetup
from notifications.models import Alert, Notification

from .conftest import ADDRESS, DOMAIN

pytestmark = pytest.mark.django_db


def told() -> list[Alert]:
    return list(Alert.objects.filter(kind=news.CONNECTED))  # guard: unscoped-ok: test


def test_it_is_told_once_when_the_zone_is_active_and_the_names_point_at_the_server(site):
    site.do("zone")
    site.do("records")
    services.tick(site.cf)
    assert told() == []  # the nameservers are not changed yet
    site.cf.activate(DOMAIN)
    services.tick(site.cf)  # finds the zone active
    services.tick(site.cf)
    (row,) = told()
    assert row.message and (row.subject_type, row.subject_id) == ("client", site.client.pk)
    assert site.client.name in row.text and row.link == f"/clients/{site.client.pk}"
    assert DOMAIN not in row.text and ADDRESS not in row.text
    services.tick(site.cf)
    site.do("check")
    old = timezone.now() - timedelta(hours=24)
    DomainSetup.objects.update(records_checked_at=old, records_tried_at=old)  # guard: unscoped-ok: test
    services.tick(site.cf)  # the daily read
    services.tick(site.cf)
    assert len(told()) == 1 and not Notification.objects.exists()


def test_an_active_zone_whose_names_are_not_all_at_the_server_says_nothing(site):
    site.do("zone")
    site.cf.activate(DOMAIN)
    site.cf.add_record(DOMAIN, "A", f"api.{DOMAIN}", ADDRESS)
    site.do("check")
    services.tick(site.cf)
    assert told() == []


def test_a_domain_connected_long_ago_says_nothing(site):
    site.do("zone")
    site.cf.activate(DOMAIN)
    site.do("check")
    site.do("records")
    long_ago = timezone.now() - news.RECENT - timedelta(days=1)
    DomainSetup.objects.update(created_at=long_ago)  # guard: unscoped-ok: test
    services.tick(site.cf)
    site.do("check")  # a later step does not make it news
    services.tick(site.cf)
    assert told() == []


def test_a_failure_here_never_stops_the_tick(site, monkeypatch):
    site.do("zone")
    site.cf.activate(DOMAIN)

    def broken(setups):
        raise RuntimeError

    monkeypatch.setattr(wizard_check, "connected", broken)
    services.tick(site.cf)
    assert site.state()["zone"]["status"] == "active"
