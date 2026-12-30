"""The vendor register and the expense categories: the two permissions, a fresh step-up for every write checked before
the request is read, versioned changes, names used once, card labels without numbers, and audit events that carry no
name, label or note."""

from __future__ import annotations

import pytest

from accounts.services import STEP_UP_PURPOSES
from expenses.models import ExpenseCategory, Vendor
from rbac import catalog as permissions

from .conftest import CATEGORIES, PURPOSE, VENDORS, add_vendor, category, events, sign_in, write

pytestmark = pytest.mark.django_db

MISSING = "00000000-0000-4000-8000-000000000042"


def vendors_stored() -> int:
    return Vendor.objects.count()  # guard: unscoped-ok: test


def test_permissions_and_step_up_purpose():
    view, manage = permissions.get("finance.expenses.view"), permissions.get("finance.expenses.manage")
    assert view.scopes == ("all",) and not view.dangerous
    assert manage.scopes == ("all",) and manage.dangerous
    assert PURPOSE in STEP_UP_PURPOSES


def test_the_owners_categories_are_seeded():
    # guard: unscoped-ok: test
    rows = dict(ExpenseCategory.objects.exclude(slug=None).values_list("slug", "name_ar"))
    assert set(rows) == {"servers", "video", "ai", "domains", "tools", "salaries", "marketing", "other"}
    assert all(rows.values())


@pytest.mark.parametrize(
    "perms",
    [{}, {"finance.view": "all", "finance.manage": "all"}, {"finance.expenses.view": "all"}],
)
def test_without_manage_a_write_is_403_before_any_400_or_404(clock, perms):
    actor = sign_in(clock, "no.manage@example.test", perms)
    for method, path, body in [
        ("post", VENDORS, {"nonsense": 1}),
        ("patch", f"{VENDORS}{MISSING}/", {}),
        ("post", CATEGORIES, {"name": "New"}),
        ("patch", f"{CATEGORIES}{MISSING}/", {}),
    ]:
        response = write(actor, clock, method, path, body)
        assert response.status_code == 403, (path, response.content)
        assert response.json()["code"] == "permission_denied"
    assert vendors_stored() == 0
    assert [e.outcome for e in events("finance.vendor_saved")] == ["refused", "refused"]


def test_reading_needs_view_or_manage(clock, manager, viewer):
    made = add_vendor(manager, clock, category=str(category().pk), currency="XXX", paid_from="Company card A")
    for actor in (manager, viewer):
        listed = actor.send("get", VENDORS).json()
        assert [row["id"] for row in listed["results"]] == [made["id"]] and listed["more"] is False
        assert actor.send("get", f"{VENDORS}{made['id']}/").json()["category"]["slug"] == "tools"
        assert actor.send("get", CATEGORIES).status_code == 200
    outsider = sign_in(clock, "outsider@example.test", {"finance.view": "all"})
    for path in (VENDORS, f"{VENDORS}{made['id']}/", CATEGORIES):
        assert outsider.send("get", path).status_code == 403


def test_a_write_needs_a_fresh_step_up(manager):
    response = manager.send("post", VENDORS, {"name": "Vendor A"})
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"
    assert response.json()["purpose"] == PURPOSE
    assert vendors_stored() == 0


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({}, "name_required"),
        ({"name": "V", "paid_from": "Card 1234 5678"}, "label_has_number"),
        ({"name": "V", "paid_from": "123456"}, "label_has_number"),
        ({"name": "V", "currency": "egp"}, "invalid_currency"),
        ({"name": "V", "category": MISSING}, "unknown_category"),
        ({"name": "V", "card_number": "1"}, "invalid"),
        ({"name": "V", "service": "email"}, "invalid"),
    ],
)
def test_refused_vendor_input(clock, manager, body, expected):
    response = write(manager, clock, "post", VENDORS, body)
    assert response.status_code == 400 and response.json()["code"] == expected, response.content
    assert vendors_stored() == 0


def test_a_label_may_hold_a_few_digits(clock, manager):
    assert add_vendor(manager, clock, paid_from="Company card 2 (ends 12)")["paid_from"] == "Company card 2 (ends 12)"


def test_a_name_is_used_once_whatever_its_case(clock, manager):
    add_vendor(manager, clock, "Vendor A")
    response = write(manager, clock, "post", VENDORS, {"name": "vendor a"})
    assert response.status_code == 409 and response.json()["code"] == "name_taken"


def test_a_change_is_versioned_and_audited_without_values(clock, manager):
    made = add_vendor(manager, clock, paid_from="Company card A", note="Private words")
    path = f"{VENDORS}{made['id']}/"
    missing = write(manager, clock, "patch", path, {"note": "x"})
    assert missing.status_code == 428 and missing.json()["code"] == "version_required"
    changed = write(manager, clock, "patch", path, {"paid_from": "Company card B", "active": False, "version": 1})
    assert changed.status_code == 200 and changed.json()["version"] == 2 and changed.json()["active"] is False
    stale = write(manager, clock, "patch", path, {"note": "y", "version": 1})
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"
    assert manager.send("get", f"{VENDORS}?active=true").json()["results"] == []
    assert manager.send("delete", path).status_code == 405

    created, updated = [e for e in events("finance.vendor_saved") if e.outcome == "success"]
    assert created.details["created"] is True and updated.details["created"] is False
    assert updated.details["fields"] == ["active", "paid_from"] and updated.details["vendor_id"] == made["id"]
    stored = str([created.details, updated.details])
    for secret in ("Company card", "Private words", "Vendor A"):
        assert secret not in stored


def test_an_unchanged_write_spends_and_records_nothing(clock, manager):
    made = add_vendor(manager, clock)
    response = manager.send("patch", f"{VENDORS}{made['id']}/", {"name": "Vendor A", "version": 1})
    assert response.status_code == 200 and response.json()["version"] == 1
    assert len(events("finance.vendor_saved")) == 1


def test_categories_are_added_renamed_and_switched_off(clock, manager):
    made = write(manager, clock, "post", CATEGORIES, {"name": "Travel", "name_ar": "السفر"})
    assert made.status_code == 201 and made.json()["slug"] is None
    path = f"{CATEGORIES}{made.json()['id']}/"
    off = write(manager, clock, "patch", path, {"name": "Trips", "active": False, "version": 1})
    assert off.json()["name"] == "Trips" and off.json()["active"] is False
    refused = write(manager, clock, "post", VENDORS, {"name": "V", "category": made.json()["id"]})
    assert refused.json()["code"] == "inactive_category"
    assert [e.details["created"] for e in events("finance.expense_category_saved")] == [True, False]
