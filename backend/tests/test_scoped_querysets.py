"""for_user(user, permission): all / own / none scopes, SELF, and the startup rules for owner fields."""

from datetime import timedelta

import pytest
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ImproperlyConfigured
from django.db import models
from django.test.utils import isolate_apps
from django.utils import timezone

from accounts.models import StaffUser as User
from core.checks import check_scoped_managers
from core.models import BaseModel
from core.querysets import SELF, ScopedManager, ScopedQuerySet
from rbac import checks as rbac_checks
from rbac.models import Role, RolePermission, UserRole
from tests.scopedapp.models import Note, Unscoped

pytestmark = pytest.mark.django_db

KEY = "scopedapp.notes_view"


def _role(name: str, scope: str | None, **grant) -> Role:
    role = Role.objects.create(name=name)
    if scope:
        RolePermission.objects.create(role=role, permission=KEY, scope=scope, **grant)
    return role


def _give(user, role, **fields):
    UserRole.objects.get_or_create(user=user, role=role, defaults=fields)


@pytest.fixture
def users():
    # activated accounts: an invited one (activated_at null) holds no permission at all
    alice = User.objects.create(email="alice@example.test", name="alice", activated_at=timezone.now())
    bob = User.objects.create(email="bob@example.test", name="bob", activated_at=timezone.now())
    Note.objects.create(owner=alice, title="a1")
    Note.objects.create(owner=alice, title="a2")
    Note.objects.create(owner=bob, title="b1")
    return alice, bob


def _titles(qs):
    return sorted(qs.values_list("title", flat=True))


def test_own_scope_sees_only_own_rows(users):
    alice, bob = users
    reader = _role("Reader (own)", "own")
    _give(alice, reader)
    _give(bob, reader)
    assert _titles(Note.objects.for_user(alice, KEY)) == ["a1", "a2"]
    assert _titles(Note.objects.for_user(bob, KEY)) == ["b1"]


def test_all_scope_sees_every_row(users):
    alice, _ = users
    _give(alice, _role("Reader (all)", "all"))
    assert _titles(Note.objects.for_user(alice, KEY)) == ["a1", "a2", "b1"]


def test_idor_own_scope_cannot_reach_another_users_row_by_id(users):
    alice, bob = users
    _give(bob, _role("Reader (own)", "own"))
    scoped = Note.objects.for_user(bob, KEY)
    # Verify the owner restriction is present before reading any note through this queryset.
    _, params = scoped.query.sql_with_params()
    assert bob.pk in params
    assert _titles(scoped) == ["b1"]
    alices_note = Note.objects.for_user(alice, SELF).get(title="a1")
    assert not Note.objects.for_user(bob, KEY).filter(pk=alices_note.pk).exists()
    assert Note.objects.for_user(bob, KEY).filter(title="a1").count() == 0


def test_no_permission_no_role_or_a_pending_grant_sees_nothing(users):
    alice, bob = users
    assert Note.objects.for_user(alice, KEY).count() == 0  # no role
    _give(bob, _role("Empty", None))
    assert Note.objects.for_user(bob, KEY).count() == 0  # a role without the permission
    later = timezone.now() + timedelta(hours=24)
    _give(alice, _role("Delayed", "all", effective_at=later))
    assert Note.objects.for_user(alice, KEY).count() == 0  # not effective yet


def test_owner_role_holds_every_permission_at_its_widest_scope(users):
    alice, _ = users
    _give(alice, Role.objects.get(is_system=True))
    assert _titles(Note.objects.for_user(alice, KEY)) == ["a1", "a2", "b1"]


def test_self_lists_own_rows_without_a_permission(users):
    alice, _ = users
    assert _titles(Note.objects.for_user(alice, SELF)) == ["a1", "a2"]


def test_anonymous_and_inactive_users_see_nothing(users):
    alice, _ = users
    _give(alice, _role("Reader (all)", "all"))
    assert Note.objects.for_user(AnonymousUser(), KEY).count() == 0
    alice.is_active = False
    alice.save()
    assert Note.objects.for_user(alice, KEY).count() == 0


def test_missing_user_or_permission_is_a_programming_error(users):
    alice, _ = users
    with pytest.raises(TypeError):
        Note.objects.for_user(None, KEY)
    with pytest.raises(TypeError):
        Note.objects.for_user(alice)
    with pytest.raises(TypeError):
        Note.objects.for_user(alice, "")


def test_a_permission_the_model_does_not_declare_is_refused(users):
    alice, _ = users
    with pytest.raises(ImproperlyConfigured):
        Note.objects.for_user(alice, "users.view")


def test_model_without_scope_rule_cannot_be_listed(users):
    alice, _ = users
    with pytest.raises(NotImplementedError):
        Unscoped.objects.for_user(alice, KEY)
    with pytest.raises(NotImplementedError):
        Unscoped.objects.for_user(alice, SELF)


def test_base_model_has_uuid_pk_and_timestamps(users):
    note = Note.objects.for_user(users[0], SELF).first()
    assert len(str(note.pk)) == 36 and note.created_at and note.updated_at


def test_project_models_pass_the_scoped_manager_check():
    assert check_scoped_managers() == []


@isolate_apps("tests.scopedapp")
def test_check_flags_a_plain_default_manager():
    class Leaky(BaseModel):
        objects = models.Manager()

        class Meta:
            app_label = "scopedapp"

    errors = check_scoped_managers(models=[Leaky])
    assert [e.id for e in errors] == ["core.E001"]


# --- startup: "own" needs an explicit owner field --------------------------------------------------------------------


def test_installed_models_pass_the_startup_validation():
    from django.apps import apps

    assert rbac_checks.scoped_model_errors(apps.get_models()) == []


@isolate_apps("tests.scopedapp")
def test_startup_validation_refuses_own_without_an_owner_field():
    class NoOwnerQuerySet(ScopedQuerySet):
        scope_permissions = frozenset({KEY})  # allows "own"

    class NoOwner(BaseModel):
        objects = ScopedManager.from_queryset(NoOwnerQuerySet)()

        class Meta:
            app_label = "scopedapp"

    class BadOwnerQuerySet(ScopedQuerySet):
        scope_permissions = frozenset({KEY, "nope.unknown"})
        owner_field = "title"  # not a relation to the user

    class BadOwner(BaseModel):
        title = models.CharField(max_length=10)
        objects = ScopedManager.from_queryset(BadOwnerQuerySet)()

        class Meta:
            app_label = "scopedapp"

    errors = rbac_checks.scoped_model_errors([NoOwner, BadOwner])
    assert any("NoOwner" in e and "declares no owner_field" in e for e in errors), errors
    assert any("BadOwner" in e and "owner_field 'title'" in e for e in errors), errors
    assert any("BadOwner" in e and "'nope.unknown' is not in the catalog" in e for e in errors), errors


def test_startup_raises_on_an_invalid_model(monkeypatch):
    from django.apps import apps

    from rbac import catalog
    from rbac.apps import RbacConfig

    monkeypatch.setattr(rbac_checks, "scoped_model_errors", lambda models: ["x: declares no owner_field"])
    monkeypatch.setattr(catalog, "_frozen", True)
    with pytest.raises(ImproperlyConfigured, match="declares no owner_field"):
        RbacConfig("rbac", __import__("rbac")).ready()
    assert apps.ready
