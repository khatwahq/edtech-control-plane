"""FQ8 (design/finance.md §11.4): the finance permissions are normal grantable permissions. This checks what the
existing roles API does with each of them; it changes no grant rule.

- An Owner puts each ``finance.*`` permission into a role and gives the role to a user. ``finance.manage`` is
  dangerous: both steps need a fresh step-up (``rbac.dangerous_grant``) and the grant waits 24 h (rule 6).
- A non-Owner who does not hold a finance permission cannot put it into a role or give a role holding it (rule 3, no
  escalation: 403 ``escalation`` / ``permission_denied``), even with ``roles.manage`` and ``users.manage``.
- A non-Owner who holds one may grant that one (the same rule 3)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from rbac import catalog
from rbac import services as rbac
from rbac.models import Role, UserRole
from tests.accounts.conftest import make_user
from tests.rbac.conftest import DANGEROUS, make_role, roles_version

from .conftest import sign_in

pytestmark = pytest.mark.django_db

FINANCE = sorted(p.key for p in catalog.permissions() if p.key.startswith("finance."))


def test_the_finance_permissions_are_the_design_s_the_expenses_and_partners_ones_and_the_export():
    assert FINANCE == [
        "finance.expenses.manage",
        "finance.expenses.view",
        "finance.export",
        "finance.manage",
        "finance.partners.manage",
        "finance.partners.view",
        "finance.record_payment",
        "finance.revenue",
        "finance.view",
    ]
    assert [key for key in FINANCE if catalog.get(key).dangerous] == [
        "finance.expenses.manage",
        "finance.export",
        "finance.manage",
        "finance.partners.manage",
    ]


@pytest.mark.parametrize("key", FINANCE)
def test_an_owner_grants_each_finance_permission_through_the_roles_api(owner, clock, key):
    dangerous = catalog.get(key).dangerous
    body = {"name": f"Role with {key}", "permissions": {key: "all"}}
    if dangerous:
        refused = owner.send("post", "/api/roles/", body)
        assert refused.status_code == 403 and refused.json()["purpose"] == DANGEROUS
        owner.step_up(clock, DANGEROUS)
    created = owner.send("post", "/api/roles/", body)
    assert created.status_code == 201, created.content
    target, _ = make_user(f"grantee.{key.replace('.', '-')}@example.test")
    assignment = {"version": roles_version(target), "roles": [created.json()["id"]]}
    if dangerous:
        owner.step_up(clock, DANGEROUS)
    response = owner.send("put", f"/api/users/{target.pk}/roles/", assignment)
    assert response.status_code == 200, response.content
    assert key in rbac.held_permissions(target)
    held = UserRole.objects.get(user=target)
    if dangerous:  # rule 6: a dangerous grant waits 24 h
        assert held.effective_at - timezone.now() > timedelta(hours=23)
        assert key not in rbac.effective_permissions(target)
    else:
        assert key in rbac.effective_permissions(target)


@pytest.mark.parametrize("key", FINANCE)
def test_a_non_owner_without_the_permission_cannot_grant_it(clock, key):
    admin = sign_in(clock, "admin@example.test", {"roles.manage": "all", "users.manage": "all", "users.view": "all"})
    admin.step_up(clock, DANGEROUS)
    created = admin.send("post", "/api/roles/", {"name": "Sneaky", "permissions": {key: "all"}})
    assert created.status_code == 403 and created.json()["code"] == "escalation", created.content
    assert not Role.objects.filter(name="Sneaky").exists()
    target, _ = make_user("target@example.test")
    role = make_role({key: "all"})
    admin.step_up(clock, DANGEROUS)
    given = admin.send(
        "put", f"/api/users/{target.pk}/roles/", {"version": roles_version(target), "roles": [str(role.pk)]}
    )
    assert given.status_code == 403 and given.json()["code"] in ("escalation", "permission_denied"), given.content
    assert not UserRole.objects.filter(user=target).exists()


def test_a_non_owner_holding_a_finance_permission_may_grant_that_one(clock):
    admin = sign_in(clock, "admin@example.test", {"roles.manage": "all", "finance.view": "all"})
    created = admin.send("post", "/api/roles/", {"name": "Finance readers", "permissions": {"finance.view": "all"}})
    assert created.status_code == 201, created.content
    wider = admin.send(
        "post", "/api/roles/", {"name": "Finance writers", "permissions": {"finance.record_payment": "all"}}
    )
    assert wider.status_code == 403 and wider.json()["code"] == "escalation"
