"""The signed-in user's own display preferences: language, theme and sidebar (DS-1). Own row, strict values, audited."""

import pytest

from accounts.models import StaffUser
from audit.models import AuditEvent

from .conftest import PASSWORD, make_user, new_client

pytestmark = pytest.mark.django_db


def patch(client, body):
    return client.patch("/api/me/", body, content_type="application/json")


def test_a_new_account_follows_the_browser_and_the_system(signed_in):
    client, *_ = signed_in
    me = client.get("/api/me/").json()
    assert me["language"] is None and me["theme"] is None and me["sidebar"] is None


def test_the_user_sets_and_clears_their_own_preferences(signed_in):
    client, staff, _ = signed_in
    response = patch(client, {"language": "ar", "theme": "dark"})
    assert response.status_code == 200
    assert (response.json()["language"], response.json()["theme"]) == ("ar", "dark")
    assert client.get("/api/me/").json()["language"] == "ar"
    staff.refresh_from_db()
    assert (staff.language, staff.theme) == ("ar", "dark")
    # one field at a time; the other stays
    assert patch(client, {"theme": None}).json() == {**client.get("/api/me/").json(), "theme": None}
    staff.refresh_from_db()
    assert (staff.language, staff.theme) == ("ar", "")
    patch(client, {"language": None})
    staff.refresh_from_db()
    assert staff.language == ""


@pytest.mark.parametrize(
    "body",
    [
        {"language": "fr"},
        {"language": "AR"},
        {"language": ""},
        {"language": 1},
        {"theme": "system"},
        {"theme": "Dark"},
        {"theme": ["dark"]},
        {"sidebar": "narrow"},
        {"sidebar": True},
        {"sidebar": ""},
        {},
        {"nonsense": "x"},
    ],
)
def test_other_values_and_empty_bodies_are_refused_and_change_nothing(signed_in, body):
    client, staff, _ = signed_in
    assert patch(client, body).status_code == 400
    staff.refresh_from_db()
    assert (staff.language, staff.theme) == ("", "")


def test_only_the_own_row_changes_whatever_the_body_names(signed_in, clock):
    client, staff, _ = signed_in
    other, _ = make_user("other@example.test")
    response = patch(client, {"language": "en", "id": str(other.pk), "email": "x@example.test", "is_active": False})
    assert response.status_code == 400  # unknown keys are refused, not ignored
    assert "Unknown field" in response.content.decode()
    other.refresh_from_db()
    staff.refresh_from_db()
    assert other.language == ""
    assert (staff.language, staff.email, staff.is_active) == ("", "staff@example.test", True)
    # (not even the valid language changed)


def test_no_other_route_writes_a_preference(signed_in):
    client, *_ = signed_in
    other, _ = make_user("other@example.test")
    assert patch_to(client, f"/api/users/{other.pk}/", {"language": "ar"}).status_code in (403, 404, 405)
    other.refresh_from_db()
    assert other.language == ""


def patch_to(client, path, body):
    return client.patch(path, body, content_type="application/json")


def test_it_needs_a_full_session():
    assert patch(new_client(), {"language": "ar"}).status_code in (401, 403)


def test_a_session_still_waiting_for_the_second_factor_cannot_write_it(user):
    staff, _ = user
    client = new_client()
    client.post("/api/auth/login/", {"email": staff.email, "password": PASSWORD}, content_type="application/json")
    assert patch(client, {"language": "ar"}).status_code in (401, 403)
    staff.refresh_from_db()
    assert staff.language == ""


def test_a_write_without_a_csrf_token_is_refused(signed_in):
    client, staff, _ = signed_in
    # the same signed-in, fully verified session, but a client that enforces CSRF and sends no token
    strict = new_client(enforce_csrf_checks=True)
    strict.cookies = client.cookies
    assert strict.get("/api/me/").status_code == 200  # the session itself is good
    assert patch(strict, {"language": "ar"}).status_code == 403
    staff.refresh_from_db()
    assert (staff.language, staff.theme) == ("", "")


def test_a_change_is_audited_with_the_fields_and_never_a_secret(signed_in):
    client, staff, _ = signed_in
    patch(client, {"language": "ar"})
    event = AuditEvent.objects.filter(action="users.preferences_changed").get()
    assert str(event.target_id) == str(staff.pk) and str(event.actor_id) == str(staff.pk)
    assert event.details == {"language": "ar"}


def test_the_sidebar_is_kept_for_this_user_only_and_audited(signed_in):
    client, staff, _ = signed_in
    other, _ = make_user("other@example.test")
    patch(client, {"theme": "dark"})
    assert patch(client, {"sidebar": "closed"}).json()["sidebar"] == "closed"
    assert client.get("/api/me/").json()["sidebar"] == "closed"
    staff.refresh_from_db()
    other.refresh_from_db()
    assert (staff.sidebar, staff.theme, other.sidebar) == ("closed", "dark", "")
    event = AuditEvent.objects.filter(action="users.preferences_changed").order_by("-pk").first()
    assert str(event.actor_id) == str(staff.pk) and event.details == {"sidebar": "closed"}
    assert patch(client, {"sidebar": "open"}).json()["sidebar"] == "open"


def test_a_refused_change_is_not_audited(signed_in):
    client, *_ = signed_in
    patch(client, {"language": "fr"})
    assert not AuditEvent.objects.filter(action="users.preferences_changed").exists()


def test_the_values_are_the_two_languages_and_two_themes():
    assert StaffUser.LANGUAGES == ("ar", "en") and StaffUser.THEMES == ("light", "dark")
    assert StaffUser.SIDEBARS == ("open", "closed")
