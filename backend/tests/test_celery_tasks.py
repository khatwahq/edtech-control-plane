"""Every Celery task of the code is one a worker knows. A worker loads each app's ``tasks`` module by itself, and any
other module only from ``CELERY_INCLUDE``: a task in a module that is in neither is sent, refused as unknown and lost,
while tests that call it directly still pass."""

import ast
import re
from fnmatch import fnmatchcase
from pathlib import Path

from django.conf import settings

from config.celery import app

TASK = re.compile(r"^@(shared_task|app\.task)\b", re.MULTILINE)


def _sources():
    root = Path(settings.BASE_DIR)
    for path in root.rglob("*.py"):
        if path.relative_to(root).parts[0] not in ("tests", ".venv"):
            yield ".".join(path.relative_to(root).with_suffix("").parts), path.read_text()


def _modules_with_tasks() -> set[str]:
    return {name for name, source in _sources() if TASK.search(source)}


def _known() -> set[str]:
    app.loader.import_default_modules()
    return {name for name in app.tasks if not name.startswith("celery.")}


def test_a_module_with_tasks_is_loaded_by_the_workers():
    found = _modules_with_tasks()
    assert "remote.purge_jobs" in found and "deployments.tasks" in found  # the search itself works
    by_itself = {name for name in found if name.count(".") == 1 and name.endswith(".tasks")}
    assert found - by_itself == set(settings.CELERY_INCLUDE)


def test_every_scheduled_task_exists():
    assert {entry["task"] for entry in settings.CELERY_BEAT_SCHEDULE.values()} - _known() == set()


def test_every_route_leads_a_task_and_every_ssh_task_has_one():
    """A route that no task matches is a renamed or missing task, which would then run on the default worker. That
    worker cannot open SSH: a task of ``remote`` without a route would fail there."""
    known, routes = _known(), settings.CELERY_TASK_ROUTES
    assert [route for route in routes if not any(fnmatchcase(name, route) for name in known)] == []
    ssh = [route for route, where in routes.items() if where["queue"] == settings.SSH_QUEUE]
    lost = {name for name in known if name.startswith("remote.") and not any(fnmatchcase(name, route) for route in ssh)}
    assert lost == set()


def test_every_task_named_in_the_code_exists():
    """Web sends most tasks by name: any text in the code of the form ``<module with tasks>.<name>``."""
    modules = _modules_with_tasks() | set(settings.CELERY_INCLUDE)
    named = {
        node.value
        for _, source in _sources()
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and re.fullmatch(r"[a-z_.]+\.[a-z_]+", node.value)
        and node.value.rpartition(".")[0] in modules
    }
    assert "remote.purge_jobs.run" in named and "deployments.tasks.prepare_fetch" in named  # the search itself works
    assert named - _known() == set()
