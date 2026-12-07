"""Alert limits (observability O3): monitoring.limits changes a rule's fleet value or a server's override, on its
version, inside the hard bounds; fixed rules cannot change; every change is audited with the values."""

from __future__ import annotations

import pytest

from audit.models import AuditEvent
from monitoring.models import AlertRule
from rbac import catalog

from .conftest import IP, make_client, make_server, sign_in

pytestmark = pytest.mark.django_db
FLEET = "/api/monitoring/limits/"


@pytest.fixture
def server(db):
    return make_server(client=make_client(), status="ready", address=IP)


@pytest.fixture
def editor(clock):
    return sign_in(clock, "limits@example.test", {"servers.view": "all", "monitoring.limits": "all"})


def body(warning=70, critical=90, sustained=300, version=0):
    return {"warning": warning, "critical": critical, "sustained": sustained, "version": version}


def rule_of(response, key):
    return next(item for item in response.json()["results"] if item["key"] == key)


def events(action):
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))  # guard: unscoped-ok: test


def test_monitoring_limits_is_in_the_catalog_and_not_dangerous():
    permission = catalog.get("monitoring.limits")
    assert not permission.dangerous and permission.scopes == ("all",)


def test_the_fleet_table_lists_every_rule_with_defaults_and_bounds(editor):
    response = editor.get(FLEET)
    assert response.status_code == 200
    cpu = rule_of(response, "cpu")
    assert cpu["default"] == {"warning": 80, "critical": 95, "sustained": 300}
    assert cpu["fleet"] is None and cpu["editable"] is True and cpu["bounds"]["critical"] == [70, 100]
    assert rule_of(response, "public_port")["editable"] is False


def test_setting_a_fleet_value_is_versioned_and_audited(editor):
    response = editor.send("post", f"{FLEET}cpu/", body())
    assert response.status_code == 200
    assert rule_of(response, "cpu")["fleet"] == {"warning": 70, "critical": 90, "sustained": 300, "version": 1}
    (event,) = events("alert_rule.updated")
    assert event.details == {
        "rule": "cpu",
        "server_id": None,
        **{f"{name}_before": None for name in ("warning", "critical", "sustained")},
        "warning_after": "70",
        "critical_after": "90",
        "sustained_after": "300",
    }
    stale = editor.send("post", f"{FLEET}cpu/", body(warning=75, version=0))
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"
    missing = editor.send("post", f"{FLEET}cpu/", {k: v for k, v in body().items() if k != "version"})
    assert missing.status_code == 409 and missing.json()["code"] == "version_required"
    assert editor.send("post", f"{FLEET}cpu/", body(warning=75, version=1)).status_code == 200


@pytest.mark.parametrize(
    ("values", "refusal"),
    [
        ({"critical": 101}, "out_of_bounds"),
        ({"warning": 10}, "out_of_bounds"),
        ({"sustained": 30}, "out_of_bounds"),
        ({"critical": None}, "out_of_bounds"),  # a limit can be moved, never removed
        ({"warning": 95, "critical": 80}, "warning_after_critical"),
        ({"warning": 90, "critical": 90}, "warning_after_critical"),  # equal levels: strictly ordered only
    ],
)
def test_a_limit_outside_its_hard_bounds_is_refused(editor, values, refusal):
    response = editor.send("post", f"{FLEET}cpu/", {**body(), **values})
    assert response.status_code == 400 and response.json()["code"] in (refusal,)
    assert not AlertRule.objects.exists()  # guard: unscoped-ok: test


@pytest.mark.parametrize(("warning", "critical"), [(90, 95), (95, 95)])
def test_lower_is_worse_needs_the_warning_above_the_critical(editor, warning, critical):
    response = editor.send("post", f"{FLEET}db_cache_hit/", body(warning, critical, 1800))
    assert response.status_code == 400 and response.json()["code"] == "warning_after_critical"
    assert editor.send("post", f"{FLEET}db_cache_hit/", body(96, 95, 1800)).status_code == 200


def test_one_save_moves_the_warning_past_the_old_critical(editor):
    """The pair is judged as saved: disk 80/90 becomes 92/95 in one request."""
    response = editor.send("post", f"{FLEET}disk/", body(92, 95, 0))
    assert response.status_code == 200
    assert rule_of(response, "disk")["fleet"] == {"warning": 92, "critical": 95, "sustained": 0, "version": 1}


def test_disk_critical_moves_only_between_85_and_98(editor):
    assert editor.send("post", f"{FLEET}disk/", body(80, 99, 0)).json()["code"] == "out_of_bounds"
    assert editor.send("post", f"{FLEET}disk/", body(80, 98, 0)).status_code == 200


def test_a_fixed_rule_cannot_change(editor):
    response = editor.send("post", f"{FLEET}public_port/", body(None, 1, 0))
    assert response.status_code == 409 and response.json()["code"] == "rule_fixed"
    unknown = editor.send("post", f"{FLEET}nope/", body())
    assert unknown.status_code == 400 and unknown.json()["code"] == "unknown_rule"


def test_a_server_override_and_its_removal(editor, server):
    path = f"/api/servers/{server.pk}/limits/"
    assert editor.send("post", f"{path}cpu/", body(60, 75, 600)).status_code == 200
    answer = editor.get(path).json()
    cpu = next(item for item in answer["results"] if item["key"] == "cpu")
    assert cpu["override"]["warning"] == 60 and cpu["effective"] == {"warning": 60, "critical": 75, "sustained": 600}
    assert "states" in answer and "drift" in answer
    (event,) = events("alert_rule.updated")
    assert event.details["server_id"] == str(server.pk)
    stale = editor.send("post", f"{path}cpu/clear/", {"version": 2})
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"
    cleared = editor.send("post", f"{path}cpu/clear/", {"version": 1})
    assert cleared.status_code == 200
    cpu = next(item for item in cleared.json()["results"] if item["key"] == "cpu")
    assert cpu["override"] is None and cpu["effective"]["warning"] == 80
    assert events("alert_rule.cleared")[-1].details == {
        "rule": "cpu",
        "server_id": str(server.pk),
        "warning_before": "60",
        "critical_before": "75",
        "sustained_before": "600",
        **{f"{name}_after": None for name in ("warning", "critical", "sustained")},
    }
    again = editor.send("post", f"{path}cpu/clear/", {"version": 1})
    assert again.status_code == 409 and again.json()["code"] == "no_override"


def test_a_version_never_repeats_after_an_override_is_removed(clock, editor, server):
    """Review blocker: A saw override v1; B removed it; C set a new one. A's write on v1 must be refused, never
    overwrite C's override unseen."""
    path = f"/api/servers/{server.pk}/limits/"
    assert editor.send("post", f"{path}cpu/", body(60, 75, 300, version=0)).status_code == 200  # v1, A reads it
    assert editor.send("post", f"{path}cpu/clear/", {"version": 1}).status_code == 200  # v2, removed
    again = editor.send("post", f"{path}cpu/", body(70, 80, 300, version=0))
    assert again.status_code == 409 and again.json()["code"] == "stale_version"  # the kept row names v2
    cpu = rule_of(editor.get(path), "cpu")
    assert cpu["override"] is None and cpu["override_version"] == 2
    assert editor.send("post", f"{path}cpu/", body(70, 80, 300, version=2)).status_code == 200  # C: v3
    stale = editor.send("post", f"{path}cpu/", body(90, 95, 300, version=1))  # A, still on v1
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"
    cpu = rule_of(editor.get(path), "cpu")
    assert cpu["override"]["warning"] == 70 and cpu["override"]["version"] == 3


def test_who_may_read_and_change(clock, server):
    reader = sign_in(clock, "reader@example.test", {"servers.view": "all"})
    assert reader.get(FLEET).status_code == 200
    assert reader.get(f"/api/servers/{server.pk}/limits/").status_code == 200
    assert reader.send("post", f"{FLEET}cpu/", body()).status_code == 403
    assert reader.send("post", f"/api/servers/{server.pk}/limits/cpu/", body()).status_code == 403
    limits_only = sign_in(clock, "limits-only@example.test", {"monitoring.limits": "all"})
    assert limits_only.send("post", f"{FLEET}cpu/", body()).status_code == 200
    # a server's override also needs a server reader to find the server
    assert limits_only.send("post", f"/api/servers/{server.pk}/limits/cpu/", body(version=0)).status_code == 403
    nobody = sign_in(clock, "nobody@example.test", {"clients.view": "all"})
    assert nobody.get(FLEET).status_code == 403
