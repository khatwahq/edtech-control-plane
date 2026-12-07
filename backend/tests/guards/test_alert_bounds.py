"""Guard: every alert rule's bounds allow a strictly ordered limit at each edge (observability O3).

The limits API refuses equal or reversed levels (monitoring.limits.check). A bound whose edge has no valid partner
would make that edge impossible to save, so this loops over every rule and fails CI on the next such bound.
"""

from __future__ import annotations

import pytest

from monitoring import limits, rules


def _ordered(rule: rules.Rule, warning, critical) -> bool:
    return warning > critical if rule.low else warning < critical


def _edge_pairs(rule: rules.Rule):
    """(warning, critical) pairs, one per bound edge: the edge with the partner most likely to be in order."""
    default = rules.default(rule)
    w_bounds, c_bounds = rule.bounds.warning, rule.bounds.critical
    w_edges = w_bounds if w_bounds else (default.warning,)
    c_edges = c_bounds if c_bounds else (default.critical,)
    # the best partner: for a normal rule the highest critical / lowest warning, reversed when lower is worse
    best_c = (c_bounds[0] if rule.low else c_bounds[1]) if c_bounds else default.critical
    best_w = (w_bounds[1] if rule.low else w_bounds[0]) if w_bounds else default.warning
    return [(w, best_c) for w in w_edges] + [(best_w, c) for c in c_edges]


@pytest.mark.parametrize("rule", list(rules.RULES.values()), ids=list(rules.RULES))
def test_every_bound_edge_has_a_strictly_ordered_partner(rule):
    default = rules.default(rule)
    if default.warning is None or default.critical is None:
        return  # one level only: nothing to order
    for warning, critical in _edge_pairs(rule):
        assert _ordered(rule, warning, critical), (rule.key, warning, critical)
        limits.check(rule, warning, critical, default.sustained)  # inside the bounds and accepted


@pytest.mark.parametrize("rule", list(rules.RULES.values()), ids=list(rules.RULES))
def test_every_default_is_strictly_ordered_and_accepted(rule):
    default = rules.default(rule)
    if default.warning is not None and default.critical is not None:
        assert _ordered(rule, default.warning, default.critical), rule.key
    limits.check(rule, default.warning, default.critical, default.sustained)


@pytest.mark.parametrize("rule", list(rules.RULES.values()), ids=list(rules.RULES))
def test_a_one_level_rule_accepts_every_edge_of_its_editable_bounds_and_never_a_second_level(rule):
    """A rule with one level (warning only, or critical only) can be saved at each bound edge of that level and of its
    sustained time, and its missing level can never be set (it stays None)."""
    default = rules.default(rule)
    if (default.warning is None) == (default.critical is None):
        return  # two levels: covered above
    for warning in rule.bounds.warning or (default.warning,):
        limits.check(rule, warning, default.critical, default.sustained)
    for critical in rule.bounds.critical or (default.critical,):
        limits.check(rule, default.warning, critical, default.sustained)
    for sustained in rule.bounds.sustained or (default.sustained,):
        limits.check(rule, default.warning, default.critical, sustained)
    present = default.warning if default.warning is not None else default.critical
    with pytest.raises(limits.Invalid):
        if default.critical is None:
            limits.check(rule, default.warning, present + 1, default.sustained)
        else:
            limits.check(rule, present - 1, default.critical, default.sustained)


def test_proof_the_guard_catches_an_impossible_bound():
    """A critical minimum equal to the warning minimum (the pre-4f6ad33 bound) leaves the pair (1, 1): the guard's own
    order check fails on it, and the limits API refuses it for its order, not for its bounds."""
    bad = rules.Rule(
        "x", "x", "count", rules.RULES["db_locks"].value, 1, 5, bounds=rules.Bounds((1, 50), (1, 200), None)
    )
    pairs = _edge_pairs(bad)
    unordered = [pair for pair in pairs if not _ordered(bad, *pair)]
    assert unordered == [(1, 1)]
    with pytest.raises(limits.Invalid) as refused:
        limits.check(bad, 1, 1, 0)
    assert refused.value.code in ("warning_after_critical",)
