"""Scrub of every audit call site in app code (PR 4, rule (f)): each names a catalog action, each literal detail field
is declared by that action and is not a forbidden (secret-like or personal) name, and every catalog action is used.
The run-time check in ``audit.services.clean_details`` refuses the same at the first call; this sees calls no test
reaches."""

from __future__ import annotations

import ast

from audit import catalog
from tests.guards import scanners

RECORDERS = {"record", "_record", "ssh_event"}  # ssh_event: the ssh-worker's outbox, recorded later as is


def _calls():
    for path in scanners.app_python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
            if name in RECORDERS and node.args and isinstance(node.args[0], ast.Constant):
                yield path, node


def _details(call: ast.Call) -> ast.AST | None:
    for keyword in call.keywords:
        if keyword.arg == "details":
            return keyword.value
    dicts = [arg for arg in call.args[1:] if isinstance(arg, ast.Dict)]  # rbac.staff._record(..., target, {...})
    return dicts[0] if dicts else None


def test_every_call_site_names_a_catalog_action_with_declared_safe_fields():
    seen, problems = set(), []
    for path, call in _calls():
        action = call.args[0].value
        where = f"{path.relative_to(scanners.BACKEND_ROOT)}:{call.lineno}"
        try:
            declared = catalog.get(action).details | {"refusal"}
        except KeyError:
            problems.append(f"{where}: unknown action {action!r}")
            continue
        seen.add(action)
        details = _details(call)
        if isinstance(details, ast.Dict):
            for key in details.keys:
                if key is None:  # {**other}: the spread's keys are checked where they are built
                    continue
                field = key.value if isinstance(key, ast.Constant) else None
                if field is None or catalog.forbidden_field(field) or field not in declared:
                    problems.append(f"{where}: {action} detail {field!r}")
    assert problems == []
    assert {a.key for a in catalog.actions() if not a.legacy} - seen == set(), "catalog actions never recorded"
    assert {a.key for a in catalog.actions() if a.legacy} & seen == set(), "a legacy action recorded again"
    assert len(seen) >= 30
