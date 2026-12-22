"""Deploys to a live client (decision 55): the go-live record, the release proof (panel and server) and rule 11."""

from __future__ import annotations

import hashlib
from datetime import timedelta

import pytest
from django.utils import timezone

from accounts.models import UserSession
from deployments import approval, exitmap, prechecks
from deployments.models import Deployment
from fleet.models import Client
from notifications.models import Alert
from rbac.models import RolePermission, UserRole
from releases.models import Release
from tests.rbac.conftest import give, make_role, sign_in

from .conftest import DRY_OK, PERMS, ask, confirm, dry, events, line, result, run

LIVE_PERMS = {**PERMS, "deploy.live": "all"}
APPROVER = {"deploy.approve": "all", "clients.view": "all"}


def dry_lines(signature="verified"):
    extra = {} if signature is None else {"release_signature": signature}
    return [line("preflight", **extra), line("migrate", "planned"), result("dry-run", 0)]


def go_live(world, *, recorded=True, signed=True):
    """What the go-live transition will write (not built yet), and a release whose pair the panel verified."""
    Client.objects.filter(pk=world.client.pk).update(stage="live", went_live_at=timezone.now() if recorded else None)
    if signed:
        Release.objects.filter(pk=world.release.pk).update(
            release_json=b"{}",
            release_json_sig=b"sig",
            release_json_sha256=hashlib.sha256(b"{}").hexdigest(),
            release_signature="verified",
        )


def requester(clock, email="ops@example.test"):
    return sign_in(clock, email, LIVE_PERMS)


def approver(clock, email="second@example.test"):
    return sign_in(clock, email, APPROVER)


def owner_actor(clock):
    return sign_in(clock, "boss@example.test", owner=True)


def dried(actor, clock, ssh, world) -> Deployment:
    response = ask(actor, clock, world)
    assert response.status_code == 202, response.content
    row = dry(ssh, Deployment.objects.get(pk=response.json()["deployments"][0]["id"]), dry_lines())
    assert (row.state, row.server_verified) == ("awaiting_confirmation", True), row.dry_run_result
    return row


def approve(actor, clock, row, *, digest=None, step_up=True):
    if step_up:
        actor.step_up(clock, "deploy.approve")
    body = {"confirm": "client-a", "dry_run_digest": row.dry_run_digest if digest is None else digest}
    return actor.send("post", f"/api/deployments/{row.pk}/approve/", body)


def start(actor, row):
    return actor.send("post", f"/api/deployments/{row.pk}/run/")


def confirm_alone(actor, clock, row, reason):
    actor.step_up(clock, "deploy.confirm")
    body = {"confirm": "client-a", "reason": reason}
    return actor.send("post", f"/api/deployments/{row.pk}/confirm/", body)


def reload(row):
    return Deployment.objects.get(pk=row.pk)


def refused(response, code, status=409):
    assert response.status_code == status and response.json()["code"] in (code,), response.content


# --- the gate and the release proof ---------------------------------------------------------------------------------


def test_a_live_client_without_the_go_live_record_stays_closed(clock, world, fake):
    go_live(world, recorded=False)
    refused(ask(requester(clock), clock, world), "live_gate_closed")


def test_a_live_client_gets_only_a_release_the_panel_verified(clock, world, fake):
    go_live(world, signed=False)
    refused(ask(requester(clock), clock, world), "release_not_signed")
    assert world.release not in prechecks.eligible_releases(Client.objects.get(pk=world.client.pk))


@pytest.mark.parametrize("signature", [None, "not_pinned", "not_provided", "refused", "not_checked"])
def test_a_live_dry_run_needs_the_servers_own_proof(clock, world, fake, signature):
    go_live(world)
    response = ask(requester(clock), clock, world)
    row = dry(fake, Deployment.objects.get(pk=response.json()["deployments"][0]["id"]), dry_lines(signature))
    assert (row.state, row.dry_run_result) == ("dry_run_failed", "server_release_unverified")


def test_the_proof_is_read_strictly():
    assert exitmap.parse(dry_lines()).server_verified
    assert not exitmap.parse(DRY_OK).server_verified
    assert not exitmap.parse([line("preflight", "failed", release_signature="verified")]).server_verified
    assert not exitmap.parse([*dry_lines(), line("preflight")]).server_verified
    assert not exitmap.parse([line("images", release_signature="verified")]).server_verified


# --- the second person ----------------------------------------------------------------------------------------------


def test_a_second_person_approves_and_then_it_runs(clock, world, fake, fake_zot):
    go_live(world)
    ops, second = requester(clock), approver(clock)
    row = dried(ops, clock, fake, world)
    assert confirm(ops, clock, row).status_code == 200
    assert reload(row).approval_rule == "second_person"
    refused(start(ops, row), "approval_missing")
    assert approve(second, clock, row, step_up=False).status_code == 403
    refused(approve(second, clock, row, digest="0" * 64), "dry_run_mismatch")
    assert approve(second, clock, row).status_code == 200
    assert reload(row).approved_by == second.user
    assert events("deployment.second_approved")[-1].outcome == "success"
    refused(approve(second, clock, row), "wrong_state")
    assert start(ops, row).status_code == 202
    assert run(fake, reload(row)).state == "verifying"


def test_nobody_approves_their_own_or_without_the_permission(clock, world, fake):
    go_live(world)
    ops = sign_in(clock, "ops@example.test", {**LIVE_PERMS, "deploy.approve": "all"})
    other = requester(clock, "other@example.test")
    approver(clock)
    row = dried(ops, clock, fake, world)
    assert confirm(ops, clock, row).status_code == 200
    refused(approve(ops, clock, row), "self_approval", 403)
    assert approve(other, clock, row).status_code == 403
    assert reload(row).approved_by is None


@pytest.mark.parametrize("change", ["deactivated", "permission", "session"])
def test_the_worker_checks_the_approver_again(clock, world, fake, fake_zot, change):
    go_live(world)
    ops, second = requester(clock), approver(clock)
    row = dried(ops, clock, fake, world)
    assert confirm(ops, clock, row).status_code == 200
    assert approve(second, clock, row).status_code == 200
    assert start(ops, row).status_code == 202
    if change == "deactivated":
        type(second.user).objects.filter(pk=second.user.pk).update(is_active=False)
    elif change == "permission":
        RolePermission.objects.filter(role=second.role).delete()
    else:
        UserSession.objects.filter(user=second.user).update(revoked_at=timezone.now())
    ended = run(fake, reload(row))
    assert (ended.state, ended.refusal) == ("failed_nothing_changed", "approver_not_eligible")
    assert len(fake.calls) == 1  # the dry-run only


def test_an_invitation_or_a_grant_within_30_days_links_two_people(clock, world, fake):
    go_live(world)
    ops, second = requester(clock), approver(clock)
    users = type(ops.user).objects
    assert approval.eligible(second.user, ops.user)
    users.filter(pk=second.user.pk).update(invited_by=ops.user, invited_at=timezone.now())
    second.user.refresh_from_db()
    assert not approval.eligible(second.user, ops.user)
    assert approval.recent_link(second.user, ops.user, timezone.now() + timedelta(days=29))
    assert not approval.recent_link(second.user, ops.user, timezone.now() + timedelta(days=31))
    users.filter(pk=second.user.pk).update(invited_by=None, invited_at=None)
    second.user.refresh_from_db()
    ops.user.invited_by = second.user  # the other way round, with no time at all: still linked
    assert approval.recent_link(second.user, ops.user, timezone.now()) is True
    ops.user.invited_by = None
    given = give(second.user, make_role({"deploy.approve": "all"}))
    UserRole.objects.filter(pk=given.pk).update(assigned_by=ops.user)
    assert not approval.eligible(second.user, ops.user)


# --- an Owner alone -------------------------------------------------------------------------------------------------


def test_only_an_owner_deploys_alone_when_nobody_is_eligible(clock, world, fake, fake_zot):
    go_live(world)
    ops = requester(clock)
    row = dried(ops, clock, fake, world)
    refused(confirm(ops, clock, row), "approver_required")
    assert reload(row).state == "awaiting_confirmation"


def test_an_owner_alone_gives_a_reason_and_raises_an_alert(clock, world, fake, fake_zot):
    go_live(world)
    boss = owner_actor(clock)
    row = dried(boss, clock, fake, world)
    assert confirm(boss, clock, row).status_code == 400
    assert confirm_alone(boss, clock, row, "urgent fix").status_code == 200
    row = reload(row)
    assert (row.approval_rule, row.approval_reason) == ("single_holder", "urgent fix")
    assert Alert.objects.filter(kind="deploy.live_without_second_person", severity="critical").count() == 1
    assert start(boss, row).status_code == 202
    assert run(fake, reload(row)).state == "verifying"


def test_single_holder_ends_when_someone_becomes_eligible(clock, world, fake, fake_zot):
    go_live(world)
    boss = owner_actor(clock)
    row = dried(boss, clock, fake, world)
    assert confirm_alone(boss, clock, row, "urgent fix").status_code == 200
    approver(clock)
    refused(start(boss, row), "approver_required")


def test_an_owner_may_bypass_an_approver_and_nobody_else(clock, world, fake):
    go_live(world)
    boss, ops = owner_actor(clock), requester(clock)
    approver(clock)
    row = dried(ops, clock, fake, world)
    refused(confirm_alone(ops, clock, row, "in a hurry"), "owner_required", 403)
    assert ops.send("post", f"/api/deployments/{row.pk}/cancel/").status_code == 200
    row = dried(boss, clock, fake, world)
    assert confirm_alone(boss, clock, row, "approver is away").status_code == 200
    assert reload(row).approval_rule == "owner_bypass"
    assert Alert.objects.filter(kind="deploy.live_without_second_person").count() == 1
