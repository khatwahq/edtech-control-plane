import pytest
from django.contrib.auth.models import AnonymousUser
from django.db import models
from django.test.utils import isolate_apps

from accounts.models import StaffUser as User
from core.checks import check_scoped_managers
from core.models import BaseModel
from tests.scopedapp.models import Note, Unscoped

pytestmark = pytest.mark.django_db


@pytest.fixture
def users():
    alice = User.objects.create(email="alice@example.test", name="alice")
    bob = User.objects.create(email="bob@example.test", name="bob")
    Note.objects.create(owner=alice, title="a1")
    Note.objects.create(owner=alice, title="a2")
    Note.objects.create(owner=bob, title="b1")
    return alice, bob


def test_user_sees_only_own_rows(users):
    alice, bob = users
    assert sorted(Note.objects.for_user(alice).values_list("title", flat=True)) == ["a1", "a2"]
    assert list(Note.objects.for_user(bob).values_list("title", flat=True)) == ["b1"]


def test_anonymous_and_inactive_users_see_nothing(users):
    alice, _ = users
    assert Note.objects.for_user(AnonymousUser()).count() == 0
    alice.is_active = False
    alice.save()
    assert Note.objects.for_user(alice).count() == 0


def test_missing_user_is_a_programming_error():
    with pytest.raises(TypeError):
        Note.objects.for_user(None)


def test_model_without_scope_rule_cannot_be_listed(users):
    alice, _ = users
    with pytest.raises(NotImplementedError):
        Unscoped.objects.for_user(alice)


def test_base_model_has_uuid_pk_and_timestamps(users):
    note = Note.objects.for_user(users[0]).first()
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
