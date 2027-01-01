"""Feature packages (design/phase-3.md §3.3, §3.4), record only: features.manage (dangerous) and a fresh step-up for
every create, edit, archive and restore; only catalog keys, released, never a control switch, requirements met;
a version that goes up on every change, checked on every write; never deleted; audited with flat details."""

from __future__ import annotations

import pytest

from accounts.services import STEP_UP_PURPOSES
from features import catalog
from features.catalog import Feature
from features.models import Package
from rbac import catalog as permissions

from .conftest import PACKAGES, PURPOSE, create, events, package_path, sign_in

pytestmark = pytest.mark.django_db


def stored(package_id) -> Package:
    return Package.objects.get(pk=package_id)  # guard: unscoped-ok: test


def count() -> int:
    return Package.objects.count()  # guard: unscoped-ok: test


def test_features_manage_is_dangerous_scope_all_with_its_own_step_up_purpose():
    permission = permissions.get("features.manage")
    assert permission.dangerous and permission.scopes == ("all",)
    assert PURPOSE in STEP_UP_PURPOSES


@pytest.mark.parametrize(
    "perms", [{"clients.view": "all"}, {"clients.manage": "all", "servers.manage": "all"}, {"audit.view": "all"}]
)
def test_without_features_manage_nothing_is_read_or_written(clock, perms):
    actor = sign_in(clock, "no.features@example.test", perms)
    assert actor.get(PACKAGES).status_code == 403
    actor.step_up(clock, "step_up.test")
    response = actor.send("post", PACKAGES, {"name": "Everything", "features": ["exams"]})
    assert response.status_code == 403 and response.json()["code"] == "permission_denied"
    assert count() == 0


def test_create_needs_a_fresh_step_up_and_is_audited(manager, clock):
    body = {"name": "Courses only", "description": "Small teachers", "features": ["lecture_chapters", "exams"]}
    refused = manager.send("post", PACKAGES, body)
    assert refused.status_code == 403 and refused.json()["code"] == "step_up_required"
    assert refused.json()["purpose"] == PURPOSE
    assert count() == 0
    (refusal,) = events("features.package_created")
    assert refusal.outcome == "refused" and refusal.details == {"refusal": "step_up_required"}

    manager.step_up(clock, PURPOSE)
    response = manager.send("post", PACKAGES, body)
    assert response.status_code == 201, response.content
    data = response.json()
    assert data["version"] == 1 and data["archived"] is False
    assert data["features"] == ["lecture_chapters", "exams"]  # catalog order
    assert data["clients"] == 0 and data["outdated_clients"] == []
    _refusal, event = events("features.package_created")
    assert event.outcome == "success" and str(event.target_id) == data["id"]
    assert event.details == {"version": 1, "features": ["lecture_chapters", "exams"]}

    again = manager.send("post", PACKAGES, {**body, "name": "Second"})  # the proof was used once
    assert again.status_code == 403 and again.json()["code"] == "step_up_required"


@pytest.mark.parametrize(
    ("features", "refusal"),
    [
        (["exams", "no_such_key"], "unknown_feature"),
        (["exams", "suspended_mode"], "control_feature"),
        (["lecture_studio", "vstream_video"], "unreleased_feature"),
        (["ai_speaking"], "missing_requirement"),
        (["online_sales", "payment_gateway"], "unreleased_feature"),
        ([], "no_features"),
        (["exams", "exams"], "duplicate_feature"),
    ],
)
def test_only_released_catalog_keys_without_control_switches(manager, clock, features, refusal):
    manager.step_up(clock, PURPOSE)
    response = manager.send("post", PACKAGES, {"name": "Bad", "features": features})
    assert response.status_code == 400 and response.json()["code"] in (refusal,)
    assert count() == 0
    good = manager.send("post", PACKAGES, {"name": "Good", "features": ["exams"]})
    assert good.status_code == 201  # a refused set did not spend the step-up


def test_requirements_must_be_in_the_set_and_core_keys_are_always_included(manager, clock, monkeypatch):
    monkeypatch.setattr(
        catalog,
        "FEATURES",
        (
            Feature("base", "Base", "Always on", released=True, core=True),
            Feature("exams", "Exams", "Exams", released=True),
            Feature("bank", "Question bank", "Under exams", released=True, requires=("exams",)),
        ),
    )
    manager.step_up(clock, PURPOSE)
    missing = manager.send("post", PACKAGES, {"name": "P", "features": ["base", "bank"]})
    assert missing.status_code == 400 and missing.json()["code"] == "missing_requirement"
    no_core = manager.send("post", PACKAGES, {"name": "P", "features": ["exams"]})
    assert no_core.status_code == 400 and no_core.json()["code"] == "core_missing"
    ok = manager.send("post", PACKAGES, {"name": "P", "features": ["bank", "exams", "base"]})
    assert ok.status_code == 201 and ok.json()["features"] == ["base", "exams", "bank"]


def test_names_are_unique_whatever_the_case(manager, clock):
    create(manager, clock, name="Everything")
    manager.step_up(clock, PURPOSE)
    response = manager.send("post", PACKAGES, {"name": " everything ", "features": ["exams"]})
    assert response.status_code == 409 and response.json()["code"] == "name_taken"


def test_unknown_input_fields_are_refused(manager, clock):
    manager.step_up(clock, PURPOSE)
    response = manager.send("post", PACKAGES, {"name": "P", "features": ["exams"], "version": 7})
    assert response.status_code == 400 and count() == 0


def test_edit_names_its_version_and_each_change_raises_it(manager, clock):
    package = create(manager, clock)
    path = package_path(package["id"])
    assert manager.send("patch", path, {"name": "Renamed"}).json()["code"] == "version_required"
    manager.step_up(clock, PURPOSE)
    response = manager.send("patch", path, {"version": 1, "features": ["exams", "reports"]})
    assert response.status_code == 200, response.content
    assert response.json()["version"] == 2 and response.json()["features"] == ["exams", "reports"]
    (event,) = [e for e in events("features.package_changed") if e.outcome == "success"]
    assert event.details == {
        "version": 2,
        "fields": ["features"],
        "features_before": ["interactive_questions", "lecture_chapters"],
        "features_after": ["exams", "reports"],
    }

    manager.step_up(clock, PURPOSE)
    stale = manager.send("patch", path, {"version": 1, "name": "Late"})
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"
    assert stale.json()["version"] == 2 and stale.json()["current"]["name"] == "Courses only"
    assert stored(package["id"]).name == "Courses only"
    stale_refusal = events("features.package_changed")[-1]
    assert stale_refusal.outcome == "refused" and stale_refusal.details == {"refusal": "stale_version"}

    same = manager.send("patch", path, {"version": 2, "name": "Courses only"})
    assert same.status_code == 400  # nothing to change, and the step-up is still unspent
    renamed = manager.send("patch", path, {"version": 2, "name": "Renamed"})
    assert renamed.status_code == 200 and renamed.json()["version"] == 3


def test_edit_without_step_up_changes_nothing(manager, clock):
    package = create(manager, clock)
    response = manager.send("patch", package_path(package["id"]), {"version": 1, "name": "Other"})
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"
    assert stored(package["id"]).version == 1 and stored(package["id"]).name == "Courses only"


def test_archive_and_restore_never_delete(manager, clock):
    package = create(manager, clock)
    assert manager.send("delete", package_path(package["id"])).status_code == 405
    archive = package_path(package["id"], "archive")
    assert manager.send("post", archive, {"version": 1}).json()["code"] == "step_up_required"
    manager.step_up(clock, PURPOSE)
    archived = manager.send("post", archive, {"version": 1})
    assert archived.status_code == 200 and archived.json()["archived"] and archived.json()["version"] == 2
    assert [row["id"] for row in manager.get(PACKAGES).json()["results"]] == []
    assert [row["id"] for row in manager.get(f"{PACKAGES}?archived=true").json()["results"]] == [package["id"]]
    assert manager.get(f"{PACKAGES}?archived=maybe").status_code == 400

    manager.step_up(clock, PURPOSE)
    edit = manager.send("patch", package_path(package["id"]), {"version": 2, "name": "Other"})
    assert edit.status_code == 409 and edit.json()["code"] == "archived"
    again = manager.send("post", archive, {"version": 2})
    assert again.status_code == 409 and again.json()["code"] == "already_archived"
    restored = manager.send("post", package_path(package["id"], "restore"), {"version": 2})
    assert restored.status_code == 200 and not restored.json()["archived"] and restored.json()["version"] == 3
    assert [e.details for e in events("features.package_archived") if e.outcome == "success"] == [{"version": 2}]
    assert [e.details for e in events("features.package_restored") if e.outcome == "success"] == [{"version": 3}]
    assert count() == 1


def test_audit_details_are_flat_and_hold_no_free_text(manager, clock):
    create(manager, clock, name="Secret plan name", description="Words someone typed")
    for event in events("features.package_created"):
        for value in event.details.values():
            assert isinstance(value, (str, int, bool, type(None))) or all(
                isinstance(item, (str, int, bool)) for item in value
            )
        assert "Secret plan name" not in str(event.details) and "Words" not in str(event.details)


def test_an_owner_holds_features_manage(owner, clock):
    created = create(owner, clock, name="Everything", features=[f.key for f in catalog.choosable()])
    assert created["features"] == [f.key for f in catalog.choosable()]
