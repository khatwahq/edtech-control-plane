"""The panel's copy of the platform's feature catalog (design/phase-3.md §3.5): internally consistent, and it names
where it was copied from. Updated by a PR until P10 puts the catalog in the signed release.json."""

from __future__ import annotations

import re

import pytest

from features import catalog, signer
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
        "ai_speaking": (("exams",), True, False),
        "vstream_video": (("lecture_studio",), False, False),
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
        ((Feature("a", "A", "a", opt_in=True),), "can be opt-in"),
        ((Feature("a", "A", "a", released=True, core=True, opt_in=True),), "can be opt-in"),
        (
            (
                Feature("a", "A", "a", released=True, requires=("b",)),
                Feature("b", "B", "b", released=True, opt_in=True),
            ),
            "must be opt-in too",
        ),
        ((Feature("a", "A", "a"),), "known groups"),
        ((Feature("a", "A", "a", group="nowhere"),), "known groups"),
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
    assert by_key["suspended_mode"]["choosable"] is False and by_key["payment_gateway"]["choosable"] is False
    assert by_key["exams"]["choosable"] is True and by_key["ai_speaking"]["requires"] == ["exams"]
    assert by_key["ai_speaking"]["choosable"] is True and by_key["ai_speaking"]["gated_since"] == "v1.4.0"
    assert body["groups"][0] == {"key": "learning", "label": "Learning", "label_ar": "التعليم"}
    assert {row["group"] for row in body["features"]} <= {group["key"] for group in body["groups"]}
    assert by_key["exams"]["group"] == "learning" and by_key["parent_portal"]["group"] == "communication"


def test_every_feature_has_a_group_and_every_group_is_named_and_used():
    """A new catalog key without a group fails here (and at import: ``problems``). Moving one is a deliberate edit."""
    assert {f.key: f.group for f in catalog.FEATURES} == {
        "interactive_questions": "learning",
        "lecture_chapters": "learning",
        "ai_speaking": "learning",
        "vstream_video": "learning",
        "lecture_studio": "learning",
        "exams": "learning",
        "parent_portal": "communication",
        "online_sales": "sales",
        "payment_gateway": "sales",
        "student_tracking": "follow_up",
        "student_notes": "follow_up",
        "reports": "follow_up",
        "suspended_mode": "control",
    }
    keys = [group.key for group in catalog.GROUPS]
    assert len(set(keys)) == len(keys) and set(keys) == {feature.group for feature in catalog.FEATURES}
    assert all(re.fullmatch(r"[a-z][a-z_]*", key) for key in keys)
    assert all(group.label.strip() and re.search(r"[\u0600-\u06ff]", group.label_ar) for group in catalog.GROUPS)
    # a control switch, which no package may name, is never shown among the product features
    assert {f.key for f in catalog.FEATURES if f.group == "control"} == {f.key for f in catalog.FEATURES if f.control}


def test_three_modules_are_gated_from_v1_3_0_as_on_the_platform():
    """The platform gates exams, online_sales and student_tracking from v1.3.0 (its flags PRs 5-7). A release at or
    after it needs a confirmed features file before it deploys; an earlier one does not."""
    from features.services import gating_keys

    gated = {f.key: f.gated_since for f in catalog.FEATURES if f.gated_since}
    assert gated.pop("ai_speaking") == "v1.4.0"  # new in that release, not a module that existed before its gate
    assert gated == {"exams": "v1.3.0", "online_sales": "v1.3.0", "student_tracking": "v1.3.0"}
    assert sorted(gating_keys("v1.3.0")) == ["exams", "online_sales", "student_tracking"]
    assert sorted(gating_keys("v1.4.2")) == ["ai_speaking", "exams", "online_sales", "student_tracking"]
    assert gating_keys("v1.2.0") == []
    assert gating_keys("not-a-tag") == []


def test_a_paid_extra_can_be_chosen_but_is_in_nothing_that_means_every_module():
    assert [feature.key for feature in catalog.FEATURES if feature.opt_in] == ["ai_speaking"]
    assert "ai_speaking" in {feature.key for feature in catalog.choosable()}
    assert {f.key for f in catalog.choosable()} - {f.key for f in catalog.included()} == {"ai_speaking"}
    assert signer.every_module() == [feature.key for feature in catalog.included()]
