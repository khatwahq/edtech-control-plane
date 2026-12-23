"""The panel's copy of the platform's feature catalog (design/phase-3.md §3.5): internally consistent, and it names
where it was copied from. Updated by a PR until P10 puts the catalog in the signed release.json."""

from __future__ import annotations

import re

import pytest

from features import catalog
from features.catalog import Feature, problems

from .conftest import sign_in

KEYS = {feature.key for feature in catalog.FEATURES}


def test_the_catalog_is_consistent():
    assert problems(catalog.FEATURES) == []
    assert len(KEYS) == len(catalog.FEATURES)


def test_every_requirement_is_a_known_key_and_there_is_no_cycle():
    known = catalog.by_key()
    for feature in catalog.FEATURES:
        assert set(feature.requires) <= KEYS
        seen, todo = set(), list(feature.requires)
        while todo:  # walk every requirement chain: it never comes back to the start
            need = todo.pop()
            assert need != feature.key
            if need not in seen:
                seen.add(need)
                todo.extend(known[need].requires)


def test_it_names_the_platform_commit_it_was_copied_from_and_how_it_is_updated():
    assert re.fullmatch(r"[0-9a-f]{40}", catalog.PLATFORM_COMMIT)
    assert catalog.PLATFORM_SOURCE == "backend/core/features.py"
    assert catalog.PLATFORM_COMMIT in catalog.__doc__
    assert "Updated by a PR until P10" in catalog.__doc__


def test_the_copy_matches_the_platform_keys_and_rules():
    """The platform's keys at the commit above, with its requires, released and control values."""
    expected = {
        "interactive_questions": ((), True, False),
        "lecture_chapters": ((), True, False),
        "ai_speaking": (("exams",), False, False),
        "payment_gateway": (("online_sales",), False, False),
        "suspended_mode": ((), False, True),
        "lecture_studio": ((), True, False),
        "exams": ((), True, False),
        "online_sales": ((), True, False),
        "parent_portal": ((), True, False),
        "student_tracking": ((), True, False),
        "student_notes": ((), True, False),
        "reports": ((), True, False),
    }
    assert {f.key: (f.requires, f.released, f.control) for f in catalog.FEATURES} == expected
    assert not any(feature.core for feature in catalog.FEATURES)  # the core is outside the catalog (§3.8 item 2)
    assert "suspended_mode" not in {feature.key for feature in catalog.choosable()}


@pytest.mark.parametrize(
    ("features", "expected"),
    [
        ((Feature("a", "A", "a", requires=("b",)), Feature("b", "B", "b", requires=("a",))), "cycle"),
        ((Feature("a", "A", "a", requires=("missing",)),), "requires unknown"),
        ((Feature("a", "A", "a", requires=("a",)),), "requires itself"),
        ((Feature("a", "A", "a"), Feature("a", "A", "a")), "duplicate keys"),
        ((Feature("a", "A", "a", requires=("s",)), Feature("s", "S", "s", control=True)), "control switch"),
        ((Feature("s", "S", "s", control=True, released=True),), "never released"),
        ((Feature("a", "A", "a", released=True, requires=("b",)), Feature("b", "B", "b")), "unreleased"),
        ((Feature("Bad-Key", "A", "a"),), "lower_snake_case"),
        ((Feature("a", "A", "a", gated_since="1.0"),), "gated_since"),
        ((Feature("a", "A", "a", core=True, requires=("b",)), Feature("b", "B", "b")), "not core"),
    ],
)
def test_the_consistency_check_catches_broken_catalogs(features, expected):
    assert any(expected in problem for problem in problems(features)), problems(features)


@pytest.mark.django_db
def test_the_catalog_endpoint_needs_features_manage(clock):
    reader = sign_in(clock, "clients.reader@example.test", {"clients.view": "all"})
    assert reader.get("/api/features/catalog/").status_code == 403
    holder = sign_in(clock, "features.holder@example.test", {"features.manage": "all"})
    response = holder.get("/api/features/catalog/")
    assert response.status_code == 200
    body = response.json()
    assert body["platform_commit"] == catalog.PLATFORM_COMMIT
    assert [row["key"] for row in body["features"]] == [feature.key for feature in catalog.FEATURES]
    by_key = {row["key"]: row for row in body["features"]}
    assert by_key["suspended_mode"]["choosable"] is False and by_key["ai_speaking"]["choosable"] is False
    assert by_key["exams"]["choosable"] is True and by_key["ai_speaking"]["requires"] == ["exams"]


def test_three_modules_are_gated_from_v1_3_0_as_on_the_platform():
    """The platform gates exams, online_sales and student_tracking from v1.3.0 (its flags PRs 5-7). A release at or
    after it needs a confirmed features file before it deploys; an earlier one does not."""
    from features.services import gating_keys

    gated = {f.key: f.gated_since for f in catalog.FEATURES if f.gated_since}
    assert gated == {"exams": "v1.3.0", "online_sales": "v1.3.0", "student_tracking": "v1.3.0"}
    assert sorted(gating_keys("v1.3.0")) == ["exams", "online_sales", "student_tracking"]
    assert sorted(gating_keys("v1.4.2")) == ["exams", "online_sales", "student_tracking"]
    assert gating_keys("v1.2.0") == []
    assert gating_keys("not-a-tag") == []
