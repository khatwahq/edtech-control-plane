from io import StringIO

import pytest
from django.core import mail
from django.core.management import CommandError, call_command

from rbac import services
from tests.accounts.conftest import make_user

from .conftest import give, make_role

pytestmark = pytest.mark.django_db


def test_promotion_replaces_roles_and_notifies_after_commit(owner, django_capture_on_commit_callbacks):
    user, _ = make_user()
    give(user, make_role({}, name="Reader"))
    give(user, make_role({}, name="Writer"))
    mail.outbox.clear()
    output = StringIO()
    with django_capture_on_commit_callbacks(execute=True):
        call_command("make_owner", "--email", user.email.upper(), stdout=output)
        assert not mail.outbox
    assert {m.to[0] for m in mail.outbox} == {user.email, owner.user.email}
    assert output.getvalue().strip() == f"{user.email} is now an Owner. Replaced roles: Reader, Writer."
    assert services.roles_of(user) == [services.owner_role()]
    call_command("remove_owner", "--email", owner.user.email, "--no-role")
    with pytest.raises(CommandError, match="last active Owner"):
        call_command("remove_owner", "--email", user.email, "--no-role")


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        (None, "no staff user"),
        ({"is_active": False}, "not active"),
        ({"with_totp": False}, "TOTP"),
        ({"owner": True}, "already an Owner"),
    ],
)
def test_make_owner_refused(fields, message):
    email = "candidate@example.test"
    if fields is not None:
        user, _ = make_user(email, **fields)
        before = services.roles_of(user)
    with pytest.raises(CommandError, match=message):
        call_command("make_owner", "--email", email)
    if fields is not None:
        assert services.roles_of(user) == before
