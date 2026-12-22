import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from threading import Barrier, BrokenBarrierError

import pytest
from django.core import mail
from django.db import connection

from rbac import services
from rbac.exceptions import StaleVersion
from tests.accounts.conftest import make_user

from .conftest import as_request, give, make_role, role_version, roles_version, sign_in

pytestmark = pytest.mark.django_db
KEY = "scopedapp.notes_view"


def test_union_uses_widest_scope_regardless_of_grant_order(clock):
    actor = sign_in(clock, "reader@example.test", {KEY: "all", "users.view": "all"})
    narrower = make_role({KEY: "own", "audit.view": "all"})
    give(actor.user, narrower)
    me = actor.get("/api/me/").json()
    assert me["permissions"] == {KEY: "all", "users.view": "all", "audit.view": "all"}
    assert {r["name"] for r in me["roles"]} == {actor.role.name, narrower.name}
    grants = services._grants(services.assignments_of(actor.user))
    assert services._union(grants) == services._union(reversed(grants)) == me["permissions"]


def test_me_marks_only_the_owner_role_as_system(owner, clock):
    """The SPA shows an Owner's controls (the host-key revert) from ``is_system``; it is a read field only."""
    staff = sign_in(clock, "staff@example.test", {"servers.set_host_key": "all"})
    assert [r["is_system"] for r in owner.get("/api/me/").json()["roles"]] == [True]
    roles = staff.get("/api/me/").json()["roles"]
    assert [(r["name"], r["is_system"]) for r in roles] == [(staff.role.name, False)]


def test_combined_request_cannot_escalate(clock):
    manager = sign_in(clock, "manager@example.test", {"users.manage": "all"})
    give(manager.user, make_role({KEY: "own"}))
    target, _ = make_user()
    allowed = make_role({KEY: "own"})
    wider = make_role({KEY: "all"})
    response = manager.send(
        "put",
        f"/api/users/{target.pk}/roles/",
        {"version": roles_version(target), "roles": [str(allowed.pk), str(wider.pk)]},
    )
    assert response.status_code == 403 and response.json()["code"] == "escalation"
    assert services.roles_of(target) == []


def test_duplicate_ids_refused(owner):
    target, _ = make_user()
    role = make_role({})
    response = owner.send(
        "put", f"/api/users/{target.pk}/roles/", {"version": roles_version(target), "roles": [str(role.pk)] * 2}
    )
    assert response.status_code == 400 and services.roles_of(target) == []


def test_overlapping_grants_only_last_loss_revokes(owner, clock, django_capture_on_commit_callbacks):
    actor = sign_in(clock, "holder@example.test", {"users.manage": "all"})
    second = make_role({"users.manage": "all"})
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        services.set_roles(
            owner.user,
            actor.user,
            [actor.role, second],
            version=roles_version(actor.user),
            request=as_request(owner.user),
        )
    assert not mail.outbox
    assert services.assignments_of(actor.user)[0].effective_at <= services.timezone.now()
    services.set_roles(
        owner.user, actor.user, [second], version=roles_version(actor.user), request=as_request(owner.user)
    )
    assert actor.get("/api/me/").json()["permissions"] == {"users.manage": "all"}
    services.set_roles(owner.user, actor.user, [], version=roles_version(actor.user), request=as_request(owner.user))
    assert actor.get("/api/me/").status_code == 401


def test_mixed_role_swap_preserves_effective_keys(owner, clock):
    actor = sign_in(clock, "holder@example.test", {"users.manage": "all"})
    mixed = make_role({"users.manage": "all", "roles.manage": "all"})
    owner.step_up(clock)
    response = owner.send(
        "put", f"/api/users/{actor.user.pk}/roles/", {"version": roles_version(actor.user), "roles": [str(mixed.pk)]}
    )
    assert response.status_code == 200
    me = actor.get("/api/me/").json()
    assert me["permissions"] == {"users.manage": "all"}
    assert [p["key"] for p in me["pending_permissions"]] == ["roles.manage"]


def test_shared_role_edit_revokes_only_real_losers(owner, clock):
    loser = sign_in(clock, "single@example.test", {"roles.manage": "all"})
    keeper = sign_in(clock, "overlap@example.test", {"roles.manage": "all"})
    give(keeper.user, loser.role)
    services.update_role(
        owner.user, loser.role, permissions={}, version=role_version(loser.role), request=as_request(owner.user)
    )
    assert loser.get("/api/me/").status_code == 401
    assert keeper.get("/api/me/").json()["permissions"] == {"roles.manage": "all"}


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_concurrent_assignments_replace_full_list(monkeypatch):
    actor, _ = make_user("owner@example.test", owner=True)
    target, _ = make_user()
    roles = [make_role({}), make_role({})]
    barrier = Barrier(2, timeout=2)
    original = services.check_can_act_on

    def synchronized(*args, **kwargs):
        with suppress(BrokenBarrierError):
            barrier.wait()
        return original(*args, **kwargs)

    monkeypatch.setattr(services, "check_can_act_on", synchronized)
    seen = roles_version(target)  # both requests were made on the same read

    def assign(role):
        try:
            services.set_roles(actor, target, [role], version=seen, request=as_request(actor))
        except StaleVersion:
            return "stale"
        finally:
            connection.close()
        return "saved"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(assign, roles))
    assert sorted(outcomes) == ["saved", "stale"]  # the second one does not replace the first one's list
    assert services.roles_of(target) == [roles[outcomes.index("saved")]]
    assert roles_version(target) == seen + 1


def test_shared_grant_keeps_existing_access_after_removing_overlap(owner, clock):
    keeper = sign_in(clock, "keeper@example.test", {"roles.manage": "all"})
    newcomer, _ = make_user()
    shared = make_role({})
    give(keeper.user, shared)
    give(newcomer, shared)
    owner.step_up(clock)
    response = owner.send(
        "patch", f"/api/roles/{shared.pk}/", {"version": role_version(shared), "permissions": {"roles.manage": "all"}}
    )
    assert response.status_code == 200
    services.set_roles(
        owner.user, keeper.user, [shared], version=roles_version(keeper.user), request=as_request(owner.user)
    )
    assert keeper.get("/api/me/").json()["permissions"] == {"roles.manage": "all"}
    assert services.effective_permissions(newcomer) == {}


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_concurrent_role_edits_revoke_on_last_loss(clock, monkeypatch):
    from accounts.models import UserSession

    actor, _ = make_user("owner@example.test", owner=True)
    holder = sign_in(clock, "holder@example.test", {"users.manage": "all"})
    other = make_role({"users.manage": "all"})
    give(holder.user, other)
    live = UserSession.objects.get(user=holder.user, stage="full", revoked_at__isnull=True)
    barrier = Barrier(2, timeout=2)
    holders = services._holders

    first_reads = set()

    def check_serialized(role):
        # update_role reads the holders twice: once before step 1 (to lock their account rows) and once under the
        # role-edit lock. Only the second read is the protected section.
        if threading.get_ident() not in first_reads:
            first_reads.add(threading.get_ident())
            return holders(role)
        # A second editor entering here before the first commits violates the lock contract.
        # Abort before either transaction changes a grant.
        try:
            barrier.wait()
        except BrokenBarrierError:
            return holders(role)
        pytest.fail("two role edits entered the protected section together")

    monkeypatch.setattr(services, "_holders", check_serialized)

    def remove(role):
        try:
            services.update_role(actor, role, permissions={}, version=role_version(role), request=as_request(actor))
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(remove, [holder.role, other]))
    live.refresh_from_db()
    assert live.revoked_at and live.revoked_reason == "dangerous_permission_removed"
    assert not UserSession.objects.filter(user=holder.user, revoked_at__isnull=True).exists()


def test_a_holder_assigned_after_the_holders_were_locked_refuses_the_edit(clock, monkeypatch):
    """update_role locks the holders' account rows before the Role rows; a holder that appears between that read and
    the role-edit lock has no locked row, so the edit is refused (409) rather than revoking under the wrong order."""
    from rbac.exceptions import Conflict

    actor, _ = make_user("owner@example.test", owner=True)
    holder = sign_in(clock, "holder@example.test", {"users.manage": "all"})
    real, calls = services._holders, []

    def none_at_first(role):
        calls.append(role)
        return [] if len(calls) == 1 else real(role)

    monkeypatch.setattr(services, "_holders", none_at_first)
    with pytest.raises(Conflict) as refused:
        services.update_role(
            actor, holder.role, permissions={}, version=role_version(holder.role), request=as_request(actor)
        )
    assert refused.match("given this role meanwhile")
    assert services.role_permissions(holder.role) == {"users.manage": "all"}
