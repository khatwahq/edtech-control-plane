"""The data migration that replaces the temporary is_owner flag with the Owner role, both ways."""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

BEFORE = [("accounts", "0001_initial"), ("rbac", "0001_initial")]
AFTER = [("accounts", "0002_owner_role_replaces_flag"), ("rbac", "0002_owner_role")]


def _migrate(targets):
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(targets)
    executor.loader.build_graph()
    return executor.loader.project_state(targets).apps


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_flagged_owners_move_to_the_owner_role_and_back():
    old = _migrate(BEFORE)
    StaffUser = old.get_model("accounts", "StaffUser")
    StaffUser.objects.create(email="owner@example.test", name="o", is_owner=True)
    StaffUser.objects.create(email="staff@example.test", name="s", is_owner=False)

    new = _migrate(AFTER)
    UserRole = new.get_model("rbac", "UserRole")
    Role = new.get_model("rbac", "Role")
    owner_role = Role.objects.get(is_system=True)
    assert owner_role.name == "Owner"
    assert list(UserRole.objects.values_list("user__email", "role_id")) == [("owner@example.test", owner_role.pk)]

    old = _migrate(BEFORE)
    StaffUser = old.get_model("accounts", "StaffUser")
    assert set(StaffUser.objects.filter(is_owner=True).values_list("email", flat=True)) == {"owner@example.test"}
    assert not old.get_model("rbac", "Role").objects.filter(is_system=True).exists()

    _migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_existing_assignments_keep_identity_grantor_and_dates():
    latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
    old = _migrate(AFTER)
    try:
        staff = old.get_model("accounts", "StaffUser")
        grantor = staff.objects.create(email="grantor@example.test")
        user = staff.objects.create(email="recipient@example.test")
        role = old.get_model("rbac", "Role").objects.create(name="Existing")
        row = old.get_model("rbac", "UserRole").objects.create(user=user, role=role, granted_by=grantor)
        new = _migrate(latest)
        assignments = new.get_model("rbac", "UserRole").objects
        saved = assignments.get(pk=row.pk)
        assert (saved.user_id, saved.role_id, saved.assigned_by_id) == (user.pk, role.pk, grantor.pk)
        assert (saved.assigned_at, saved.effective_at) == (row.granted_at, row.effective_at)
        second = new.get_model("rbac", "Role").objects.create(name="Additional")
        assignments.create(user_id=user.pk, role=second)
        assert assignments.filter(user_id=user.pk).count() == 2
    finally:
        _migrate(latest)


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_dangerous_snapshot_backfills_existing_grants():
    latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
    old = _migrate([("rbac", "0003_many_roles_per_user")])
    try:
        role = old.get_model("rbac", "Role").objects.create(name="Pre-existing")
        rows = old.get_model("rbac", "RolePermission").objects
        for key in ("users.view", "users.manage"):
            rows.create(role=role, permission=key, scope="all")
        new = _migrate(latest)
        snapshots = new.get_model("rbac", "RolePermission").objects.filter(role_id=role.pk)
        assert dict(snapshots.values_list("permission", "dangerous")) == {"users.manage": True, "users.view": False}
    finally:
        _migrate(latest)
