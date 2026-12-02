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

    _migrate(AFTER)  # back to the latest schema; the flush after the test removes the rows
