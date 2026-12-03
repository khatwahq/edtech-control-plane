"""The Owner role on the host: create_owner assigns it, remove_owner moves an Owner off it, and at least one active
Owner always remains, also under two concurrent attempts (rule 5)."""

from __future__ import annotations

import contextlib
import threading
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.db import connection

from rbac import services
from rbac.exceptions import HostError
from rbac.models import Role
from tests.accounts.conftest import make_user

from .conftest import make_role


@pytest.mark.django_db
def test_remove_owner_moves_an_owner_to_another_role_but_never_the_last(clock):
    first, _ = make_user("first@example.test", owner=True)
    second, _ = make_user("second@example.test", owner=True)
    viewer = make_role({"users.view": "all"}, name="Viewer")
    call_command("remove_owner", "--email", second.email, "--role", "viewer", stdout=StringIO())
    assert not services.holds_owner_role(second) and services.roles_of(second) == [viewer]
    with pytest.raises(CommandError, match="last active Owner"):
        call_command("remove_owner", "--email", first.email, "--no-role", stdout=StringIO())
    assert services.holds_owner_role(first)


@pytest.mark.django_db
def test_remove_owner_refuses_unknown_users_and_the_owner_role_as_target(clock):
    first, _ = make_user("first@example.test", owner=True)
    make_user("second@example.test", owner=True)
    staff, _ = make_user("staff@example.test")
    with pytest.raises(CommandError, match="no active Owner"):
        call_command("remove_owner", "--email", staff.email, "--no-role", stdout=StringIO())
    with pytest.raises(CommandError, match="no such role"):
        call_command("remove_owner", "--email", first.email, "--role", "Owner", stdout=StringIO())
    with pytest.raises(HostError):
        services.remove_owner_on_host(first, Role.objects.get(is_system=True))


@pytest.mark.django_db
def test_an_inactive_owner_does_not_count_as_the_remaining_one(clock):
    first, _ = make_user("first@example.test", owner=True)
    second, _ = make_user("second@example.test", owner=True)
    second.is_active = False
    second.save()
    with pytest.raises(HostError, match="last active Owner"):
        services.remove_owner_on_host(first, None)


@pytest.mark.django_db
def test_create_owner_assigns_the_owner_role_and_refuses_a_second(monkeypatch):
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "a-long-owner-passphrase-1")
    call_command("create_owner", "--email", "first@example.test", "--name", "First", stdout=StringIO())
    from accounts.models import StaffUser

    owner = StaffUser.objects.get(email="first@example.test")
    assert owner.enrolment_link_required
    assert services.holds_owner_role(owner) and services.roles_of(owner) == [services.owner_role()]
    with pytest.raises(CommandError, match="already exists"):
        call_command("create_owner", "--email", "second@example.test", "--name", "Second", stdout=StringIO())


# transaction=True: the two threads need real, separate transactions. serialized_rollback=True: the flush after the
# test would otherwise also delete the Owner role the migration created, which later tests rely on.
@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_two_concurrent_removals_cannot_leave_no_owner(monkeypatch):
    """Two Owners, two host sessions each removing the other at the same moment. Without the row locks both would see
    "another Owner remains" and both would succeed. The barrier holds the first transaction inside the locked section:
    with the locks the second cannot get there, the barrier times out, the first commits, and the second then sees
    one Owner left and refuses."""
    from accounts.models import StaffUser

    owner_role = Role.objects.get(is_system=True)  # created by the migration
    a, _ = make_user("a@example.test", owner=True)
    b, _ = make_user("b@example.test", owner=True)
    barrier = threading.Barrier(2, timeout=2)

    original = services._active_user_ids

    def wait_for_the_other(user_ids):
        # with the fix the other transaction is blocked on the lock, so the barrier breaks after its timeout
        with contextlib.suppress(threading.BrokenBarrierError):
            barrier.wait()

        return original(user_ids)

    monkeypatch.setattr(services, "_active_user_ids", wait_for_the_other)
    results: dict[str, str] = {}

    def remove(user):
        try:
            services.remove_owner_on_host(StaffUser.objects.get(pk=user.pk), None)
            results[user.email] = "removed"
        except HostError as exc:
            results[user.email] = str(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=remove, args=(user,)) for user in (a, b)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(results.values()) == ["removed", "the last active Owner cannot be removed"], results
    assert services.active_owners().count() == 1
    assert owner_role.pk == Role.objects.get(is_system=True).pk
