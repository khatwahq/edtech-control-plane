"""The alerts API (phase 3 PR 3a): permissions per endpoint, the list filters, the delivery state, and acknowledging
with a version (428 without one, 409 when stale, resolved or already acknowledged), audited; no route opens, resolves
or deletes an alert."""

from __future__ import annotations

import uuid

import pytest

from audit.models import AuditEvent
from notifications import services
from notifications.models import Alert, Notification

from .conftest import sign_in

pytestmark = pytest.mark.django_db
SERVER = uuid.UUID("00000000-0000-4000-8000-000000000003")


def _open(kind="health.down", severity="critical", text="Server example-3 is down", subject_id=SERVER):
    return services.open_alert(kind, severity, subject_type="server", subject_id=subject_id, text=text)


@pytest.fixture
def viewer(db, clock):
    return sign_in(clock, "viewer@example.test", {"alerts.view": "all"})


@pytest.fixture
def acker(db, clock):
    return sign_in(clock, "acker@example.test", {"alerts.ack": "all"})


@pytest.mark.parametrize("held", [None, "alerts.view", "alerts.ack", "servers.view"])
def test_every_endpoint_answers_403_without_its_permission(clock, held):
    actor = sign_in(clock, f"a-{held or 'none'}@example.test", {held: "all"} if held else {})
    alert = _open()
    readers, ackers = {"alerts.view", "alerts.ack"}, {"alerts.ack"}
    routes = [
        ("get", "/api/alerts/", None, readers),
        ("get", f"/api/alerts/{alert.pk}/", None, readers),
        ("post", f"/api/alerts/{alert.pk}/acknowledge/", {"version": alert.version}, ackers),
    ]
    for method, path, body, opens in routes:
        response = actor.get(path) if method == "get" else actor.send(method, path, body)
        if held in opens:
            assert response.status_code == 200, (held, path, response.content)
        else:
            assert response.status_code == 403, (held, path, response.content)


def test_no_route_opens_resolves_or_deletes_an_alert(owner):
    alert = _open()
    assert owner.send("post", "/api/alerts/", {"kind": "health.down"}).status_code == 405
    assert owner.send("delete", f"/api/alerts/{alert.pk}/").status_code == 405
    assert owner.send("patch", f"/api/alerts/{alert.pk}/", {"text": "x"}).status_code == 405
    assert owner.send("post", f"/api/alerts/{alert.pk}/resolve/", {}).status_code == 404
    assert Alert.objects.get().resolved_at is None


def test_the_list_shows_the_alerts_with_their_state_and_filters(viewer):
    down = _open()
    tls = _open("tls.expiring", "warning", "Certificate of example-3 expires in 10 days")
    gone = _open("health.down", "critical", "Server example-4 is down", uuid.UUID(int=4))
    services.resolve_alert(gone.dedupe)
    body = viewer.get("/api/alerts/").json()
    assert body["count"] == 3
    first = body["results"][0]
    assert set(first) == {
        "id",
        "kind",
        "severity",
        "subject_type",
        "subject_id",
        "subject_name",
        "text",
        "link",
        "state",
        "opened_at",
        "last_seen_at",
        "times_seen",
        "resolved_at",
        "acknowledged_by",
        "acknowledged_by_name",
        "acknowledged_at",
        "version",
        "delivery_failed",
    }

    def ids(query):
        response = viewer.get(f"/api/alerts/?{query}")
        assert response.status_code == 200, response.content
        return {row["id"] for row in response.json()["results"]}

    assert ids("state=active") == {str(down.pk), str(tls.pk)}
    assert ids("state=open") == {str(down.pk), str(tls.pk)}
    assert ids("state=resolved") == {str(gone.pk)}
    assert ids("state=acknowledged") == set()
    assert ids("severity=warning") == {str(tls.pk)}
    assert ids("subject_type=panel") == set()
    assert ids("search=certificate") == {str(tls.pk)}
    for bad in ("state=closed", "severity=urgent", "subject_type=planet"):
        response = viewer.get(f"/api/alerts/?{bad}")
        assert response.status_code == 400 and response.json()["code"] == "invalid", bad


def test_the_detail_counts_each_channels_messages_and_flags_a_failed_one(viewer, owner):
    alert = _open()
    Notification.objects.filter(alert=alert, channel="telegram").update(state="failed", last_error="network")
    body = viewer.get(f"/api/alerts/{alert.pk}/").json()
    assert body["delivery_failed"] is True
    assert body["delivery"]["telegram"] == {"pending": 0, "sent": 0, "failed": 1, "cancelled": 0}
    assert body["delivery"]["email"]["pending"] == 2  # the owner and the viewer
    assert viewer.get("/api/alerts/").json()["results"][0]["delivery_failed"] is True
    assert viewer.get(f"/api/alerts/{uuid.uuid4()}/").status_code == 404


def test_acknowledging_records_who_and_when_and_is_audited(acker):
    alert = _open()
    response = acker.send("post", f"/api/alerts/{alert.pk}/acknowledge/", {"version": 1})
    assert response.status_code == 200, response.content
    body = response.json()
    assert (body["state"], body["version"], body["acknowledged_by"]) == ("acknowledged", 2, str(acker.user.pk))
    assert body["acknowledged_by_name"] == "acker" and body["acknowledged_at"]
    (event,) = AuditEvent.objects.filter(action="alert.acknowledged")
    assert (event.actor_id, event.target_type, event.target_id) == (acker.user.pk, "alert", str(alert.pk))
    assert event.details == {"kind": "health.down", "severity": "critical"}


def test_an_acknowledgement_silences_nothing(acker):
    alert = _open("health.down", "warning")
    acker.send("post", f"/api/alerts/{alert.pk}/acknowledge/", {"version": 1})
    _open("health.down", "critical")  # escalated after the acknowledgement: still sent
    assert Notification.objects.filter(alert=alert, event="escalated", channel="telegram").exists()
    services.resolve_alert(alert.dedupe)
    assert Notification.objects.filter(alert=alert, event="resolved").exists()


def test_an_acknowledgement_needs_the_current_version(acker):
    alert = _open()
    missing = acker.send("post", f"/api/alerts/{alert.pk}/acknowledge/", {})
    assert (missing.status_code, missing.json()["code"]) == (428, "version_required")
    _open("health.down", "critical")  # seen again: the version does not move
    _open("health.down", "critical")
    Alert.objects.filter(pk=alert.pk).update(version=3)  # changed meanwhile (an escalation, say)
    stale = acker.send("post", f"/api/alerts/{alert.pk}/acknowledge/", {"version": 1})
    assert (stale.status_code, stale.json()["code"]) == (409, "stale_version")
    assert stale.json()["version"] == 3 and stale.json()["current"]["state"] == "open"
    assert Alert.objects.get().acknowledged_at is None
    refused = AuditEvent.objects.get(action="alert.acknowledged", outcome="refused")
    assert refused.details == {"refusal": "stale_version"}
    unknown = acker.send("post", f"/api/alerts/{alert.pk}/acknowledge/", {"version": 3, "note": "x"})
    assert unknown.status_code == 400


def test_a_resolved_or_already_acknowledged_alert_cannot_be_acknowledged(acker):
    alert = _open()
    assert acker.send("post", f"/api/alerts/{alert.pk}/acknowledge/", {"version": 1}).status_code == 200
    again = acker.send("post", f"/api/alerts/{alert.pk}/acknowledge/", {"version": 2})
    assert (again.status_code, again.json()["code"]) == (409, "already_acknowledged")
    services.resolve_alert(alert.dedupe)
    other = _open("tls.expiring", "warning", "Certificate expires soon")
    services.resolve_alert(other.dedupe)
    resolved = acker.send("post", f"/api/alerts/{other.pk}/acknowledge/", {"version": 2})
    assert (resolved.status_code, resolved.json()["code"]) == (409, "alert_resolved")


def test_a_reader_without_alerts_ack_is_refused(viewer):
    alert = _open()
    response = viewer.send("post", f"/api/alerts/{alert.pk}/acknowledge/", {"version": 1})
    assert response.status_code == 403
    assert Alert.objects.get().acknowledged_at is None


def test_the_service_checks_the_permission_again_under_its_locks(acker, viewer):
    """The view's check runs before the transaction; the service decides on the actor as it is after the lock."""
    from notifications.exceptions import Forbidden
    from tests.rbac.conftest import as_request

    alert = _open()
    with pytest.raises(Forbidden):
        services.acknowledge(viewer.user, alert, version=1, request=as_request(viewer.user))
    assert AuditEvent.objects.filter(action="alert.acknowledged", outcome="refused").count() == 1
