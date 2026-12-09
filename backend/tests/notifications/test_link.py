"""An alert's link (FQ12): a path of this panel where the condition is handled, shown with the alert and in its
messages; never another host, a scheme, a query or a fragment. An alert without one links to the alerts page."""

from __future__ import annotations

import pytest
from django.db import DatabaseError, connection, transaction

from notifications import services
from notifications.models import Alert, Notification

from .conftest import sign_in

pytestmark = pytest.mark.django_db
PATH = "/finance/conflicts/2b1c7c64-6a1d-4b55-9f3c-1f2e3d4c5b6a"


def _open(link: str = "", dedupe: str = "finance.example:one") -> Alert:
    with transaction.atomic():
        return services.open_alert(
            "finance.example", "critical", subject_type="panel", text="An example.", dedupe=dedupe, link=link
        )


def test_the_link_is_kept_shown_and_used_in_the_messages(clock):
    sign_in(clock, "boss@example.test", owner=True)
    alert = _open(PATH)
    assert alert.link == PATH
    (email,) = Notification.objects.filter(alert=alert, channel="email")  # guard: unscoped-ok: test
    assert email.body.rstrip().endswith(PATH)
    assert _open("/somewhere/else").link == PATH  # kept from the first opening


def test_without_a_link_the_messages_point_to_the_alerts_page(clock):
    sign_in(clock, "boss@example.test", owner=True)
    alert = _open()
    (email,) = Notification.objects.filter(alert=alert, channel="email")  # guard: unscoped-ok: test
    assert alert.link == "" and email.body.rstrip().endswith("/alerts")


@pytest.mark.parametrize(
    "link",
    ["//evil.example/x", "https://evil.example/", "/a?b=1", "/a#b", "relative/path", "/A", "/a b", "/" + "a" * 200],
)
def test_a_link_that_is_not_a_panel_path_is_refused(link):
    with pytest.raises(ValueError, match="link"):
        _open(link)


def test_the_database_refuses_a_link_that_is_not_a_panel_path():
    alert = _open(PATH)
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("UPDATE notifications_alert SET link = 'https://evil.example/' WHERE id = %s", [alert.pk])
