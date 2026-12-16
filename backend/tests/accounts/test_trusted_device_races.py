"""A trusted device used at the moment it is revoked: the revocation wins (two connections, real commits)."""

from __future__ import annotations

import pytest
from django.core.cache import cache

from accounts import services
from accounts.models import TrustedDevice, UserSession

from .conftest import make_user
from .test_review_blockers import _in_another_connection
from .test_trusted_devices import DEVICE, _browser_with, _sign_in, _trusted


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
@pytest.mark.parametrize("by", ["person", "admin_or_system"])
def test_a_revocation_that_commits_mid_login_still_asks_for_the_code(clock, monkeypatch, by):
    staff, secret = make_user("race@example.test")
    cookie = _trusted(staff, secret, clock).cookies[DEVICE].value
    real = services._presented_device

    def read_then_revoke(user, request):
        device = real(user, request)  # the sign-in has read a live device ...
        assert device is not None
        if by == "person":
            _in_another_connection(lambda: services.revoke_device(device, "revoked_by_user", None))
        else:
            _in_another_connection(lambda: services.revoke_devices(staff, "revoked_by_admin", None))
        return device  # ... and its stale copy is what the login now holds

    monkeypatch.setattr(services, "_presented_device", read_then_revoke)
    cache.clear()
    browser = _browser_with(cookie)
    response = _sign_in(browser, staff)
    assert response.json() == {"next": "mfa_pending"}  # fail closed: the code is asked
    assert browser.get("/api/me/").status_code == 401
    assert TrustedDevice.objects.get(user=staff).revoked_at is not None
    assert not UserSession.objects.filter(user=staff, stage=UserSession.Stage.FULL, revoked_at__isnull=True).exists()
