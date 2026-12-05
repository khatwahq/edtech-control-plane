"""Items moved from PR 2: an Owner ends a waiting period; the notice when suspended dangerous permissions return. And
the catalog's own rules."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.core import mail
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone

from accounts import services as accounts
from accounts.models import StaffUser
from audit.models import AuditEvent
from rbac import catalog
from tests.accounts.conftest import make_user

from .conftest import give, make_role, sign_in

pytestmark = pytest.mark.django_db

REASON = {"reason": "verified the person on a video call"}


def _suspend(user, hours: int = 48):
    StaffUser.objects.filter(pk=user.pk).update(
        dangerous_suspended_until=timezone.now() + timedelta(hours=hours), dangerous_return_notice_pending=True
    )
    user.refresh_from_db()


# --- cancel the waiting period ----------------------------------------------------------------------------------------


def test_an_owner_ends_another_users_wait_with_step_up_and_reason(owner, clock, caplog):
    other_owner, _ = make_user("owner2@example.test", owner=True)
    target = sign_in(clock, "target@example.test", {"users.view": "all", "users.manage": "all"})
    _suspend(target.user)
    assert target.get("/api/me/").json()["permissions"] == {"users.view": "all"}
    path = f"/api/users/{target.user.pk}/cancel-wait/"
    assert owner.send("post", path, REASON).json()["purpose"] == "users.cancel_wait"
    owner.step_up(clock, purpose="users.cancel_wait")
    mail.outbox.clear()
    with caplog.at_level("INFO"):
        assert owner.send("post", path, REASON).status_code == 204
    target.user.refresh_from_db()
    assert target.user.dangerous_suspended_until is None and not target.user.dangerous_return_notice_pending
    assert target.get("/api/me/").json()["permissions"] == {"users.view": "all", "users.manage": "all"}
    assert {m.to[0] for m in mail.outbox} == {target.user.email, other_owner.email, owner.user.email}
    [event] = AuditEvent.objects.filter(action="users.dangerous_wait_cancelled")
    assert event.actor_id == owner.user.pk and event.details["reason_given"] is True


def test_wait_cancel_needs_a_reason_and_a_wait_and_never_on_yourself(owner, clock):
    target, _ = make_user("target@example.test")
    path = f"/api/users/{target.pk}/cancel-wait/"
    owner.step_up(clock, purpose="users.cancel_wait")
    assert owner.send("post", path, {"reason": "short"}).status_code == 400
    owner.step_up(clock, purpose="users.cancel_wait")
    assert owner.send("post", path, REASON).status_code == 404  # no wait to end
    own_path = f"/api/users/{owner.user.pk}/cancel-wait/"
    owner.step_up(clock, purpose="users.cancel_wait")
    assert owner.send("post", own_path, REASON).status_code == 403  # never on yourself
    _suspend(owner.user)
    owner.step_up(clock, purpose="users.cancel_wait")
    assert owner.send("post", own_path, REASON).status_code == 403
    owner.user.refresh_from_db()
    assert owner.user.dangerous_suspended_until is not None


def test_only_an_owner_ends_a_wait_even_with_users_manage(clock):
    manager = sign_in(clock, "manager@example.test", {"users.manage": "all"})
    target, _ = make_user("target@example.test")
    _suspend(target)
    response = manager.send("post", f"/api/users/{target.pk}/cancel-wait/", REASON)
    assert response.status_code == 403
    target.refresh_from_db()
    assert target.dangerous_suspended_until is not None


# --- the notice when dangerous permissions return ---------------------------------------------------------------------


def test_a_recovery_code_suspension_is_announced_once_when_it_ends(owner, caplog):
    user, _ = make_user("recovered@example.test")
    accounts._suspend_dangerous(user, hours=24)
    assert accounts.announce_returned_permissions() == 0  # not over yet
    StaffUser.objects.filter(pk=user.pk).update(dangerous_suspended_until=timezone.now() - timedelta(minutes=1))
    mail.outbox.clear()
    with caplog.at_level("INFO"):
        assert accounts.announce_returned_permissions() == 1
        assert accounts.announce_returned_permissions() == 0  # once
    assert {m.to[0] for m in mail.outbox} == {user.email, owner.user.email}
    [event] = AuditEvent.objects.filter(action="users.dangerous_permissions_returned")
    assert (event.actor_id, event.actor_label, event.target_id) == (None, "system", str(user.pk))


def test_the_beat_tasks_are_scheduled():
    from django.conf import settings

    tasks = {entry["task"] for entry in settings.CELERY_BEAT_SCHEDULE.values()}
    assert {"rbac.tasks.record_effective_grants", "accounts.tasks.announce_returned_permissions"} <= tasks


def test_the_beat_schedule_file_is_outside_the_source_tree():
    from pathlib import Path

    from django.conf import settings

    from config.celery import app

    path = Path(app.conf.beat_schedule_filename).resolve()
    assert path.is_absolute()
    assert not path.is_relative_to(Path(settings.BASE_DIR).resolve())


def test_a_recovery_code_login_sets_the_notice(clock):
    from tests.accounts.test_recovery import _codes_for, _recovery_login

    user, secret = make_user("staff@example.test")
    _, codes = _codes_for(user, clock, secret)
    _recovery_login(user, codes[0])
    user.refresh_from_db()
    assert user.dangerous_return_notice_pending and user.dangerous_suspended_until > timezone.now()


# --- the catalog ------------------------------------------------------------------------------------------------------


def test_catalog_entries_have_labels_scopes_and_a_dangerous_flag():
    for permission in catalog.permissions():
        assert permission.label and permission.scopes and set(permission.scopes) <= {"all", "own"}
        assert isinstance(permission.dangerous, bool)
    assert catalog.get("roles.manage").dangerous and catalog.get("users.manage").dangerous
    assert not catalog.get("users.view").dangerous
    assert catalog.get("sessions.revoke_any").reserved
    # PR 4: audit.view is used (GET /api/audit/), not dangerous, scopes all and own (own: the events you did).
    audit_view = catalog.get("audit.view")
    assert not audit_view.reserved and not audit_view.dangerous and audit_view.scopes == ("all", "own")


def test_catalog_is_frozen_after_startup_and_refuses_bad_entries(monkeypatch):
    with pytest.raises(ImproperlyConfigured, match="frozen"):
        catalog.register("clients.live_approval", "x", app="later_app", dangerous=True)
    monkeypatch.setattr(catalog, "_frozen", False)
    monkeypatch.setattr(catalog, "_registry", dict(catalog._registry))
    for kwargs in (
        {"key": "Clients", "label": "x"},
        {"key": "clients.view", "label": "x", "scopes": ("everything",)},
        {"key": "clients.view", "label": "x", "scopes": ()},
        {"key": "clients.view", "label": " "},
        {"key": "clients.view", "label": "x", "reserved": "later"},
        {"key": "roles.manage", "label": "x"},  # a duplicate
    ):
        with pytest.raises(ImproperlyConfigured):
            catalog.register(app="later_app", **kwargs)
    # how a later app adds a dangerous permission of its own (DECISIONS.md 15 (b)):
    added = catalog.register(
        "clients.live_approval", "Set a client's live-approval mode", app="later_app", dangerous=True
    )
    assert catalog.get("clients.live_approval") is added and added.widest == "all"


def test_apps_register_through_their_permission_catalog_module():
    entry = catalog.get("scopedapp.notes_view")  # tests/scopedapp/permission_catalog.py
    assert entry.app == "scopedapp" and entry.scopes == ("all", "own")


def test_unknown_keys_fail_loudly(clock):
    from rbac import services

    user = sign_in(clock, "x@example.test", {}).user
    with pytest.raises(catalog.UnknownPermission):
        services.has_permission(user, "nothing.registered")
    with pytest.raises(catalog.UnknownPermission):
        services.scope_of(user, "nope.nope")


def test_a_role_row_with_a_key_removed_from_the_code_grants_nothing(clock):
    user, _ = make_user("old@example.test")
    role = make_role({"users.view": "all"})
    role.grants.create(permission="removed.permission", scope="all")  # guard: unscoped-ok: test setup
    give(user, role)
    from rbac import services

    assert services.effective_permissions(user) == {"users.view": "all"}


def test_covers():
    assert catalog.covers("all", "own") and catalog.covers("all", "all") and catalog.covers("own", "own")
    assert not catalog.covers("own", "all") and not catalog.covers(None, "own")


def test_request_restores_expired_suspension_before_notice_job(clock):
    target = sign_in(clock, "return@example.test", {"roles.manage": "all"})
    _suspend(target.user)
    assert target.get("/api/me/").json()["permissions"] == {}
    _suspend(target.user, hours=-1)
    assert target.get("/api/me/").json()["permissions"] == {"roles.manage": "all"}
    assert target.user.dangerous_return_notice_pending


@pytest.mark.parametrize(
    ("action", "purpose"), [("reset-totp", "users.reset_totp"), ("cancel-wait", "users.cancel_wait")]
)
def test_suspended_owner_refused_before_spending_step_up(owner, clock, action, purpose):
    from accounts.models import UserSession

    target, _ = make_user()
    _suspend(target)
    _suspend(owner.user)
    owner.step_up(clock, purpose)
    session = UserSession.objects.get(user=owner.user, stage="full", revoked_at__isnull=True)
    proof_at = session.step_up_at
    assert proof_at and session.step_up_purpose == purpose
    response = owner.send("post", f"/api/users/{target.pk}/{action}/", REASON)
    assert response.status_code == 403
    session.refresh_from_db()
    assert session.step_up_at == proof_at and session.step_up_purpose == purpose


def test_suspended_owner_authority_and_membership(owner, clock):
    from rbac import services
    from rbac.exceptions import Forbidden

    manager = sign_in(clock, "manager@example.test", {"users.manage": "all"})
    _suspend(owner.user)
    assert services.holds_owner_role(owner.user)
    assert not services.is_owner(owner.user)
    with pytest.raises(Forbidden, match="Only an Owner can act on an Owner"):
        services.check_can_act_on(manager.user, owner.user)
    with pytest.raises(Forbidden, match="Only an Owner can make"):
        services._check_immediate(owner.user, True, REASON["reason"], ["users.manage"])


@pytest.mark.parametrize("viewer", ["users.view", "users.manage", "Owner"])
def test_staff_countdown_visibility(clock, viewer):
    from django.utils.dateparse import parse_datetime

    actor = sign_in(
        clock, "reader@example.test", None if viewer == "Owner" else {viewer: "all"}, owner=viewer == "Owner"
    )
    target, _ = make_user()
    _suspend(target)
    detail = actor.get(f"/api/users/{target.pk}/")
    listing = actor.get("/api/users/")
    assert detail.status_code == listing.status_code == 200
    for row in [detail.json(), next(item for item in listing.json() if item["id"] == str(target.pk))]:
        assert row["email"] == target.email
        if viewer == "users.view":
            assert "dangerous_suspended_until" not in row
        else:
            assert parse_datetime(row["dangerous_suspended_until"]) == target.dangerous_suspended_until
