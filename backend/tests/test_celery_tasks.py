"""Every Celery task of the code is one a worker knows. A worker loads each app's ``tasks`` module by itself, and any
other module only from ``CELERY_INCLUDE``: a task in a module that is in neither is sent, refused as unknown and lost,
while tests that call it directly still pass."""

import re
from pathlib import Path

from django.conf import settings

from config.celery import app

TASK = re.compile(r"^@(shared_task|app\.task)\b", re.MULTILINE)


def test_a_module_with_tasks_is_loaded_by_the_workers():
    root = Path(settings.BASE_DIR)
    found = {
        ".".join(path.relative_to(root).with_suffix("").parts)
        for path in root.rglob("*.py")
        if path.relative_to(root).parts[0] != "tests" and TASK.search(path.read_text())
    }
    assert "remote.purge_jobs" in found and "deployments.tasks" in found  # the search itself works
    by_itself = {name for name in found if name.count(".") == 1 and name.endswith(".tasks")}
    assert found - by_itself == set(settings.CELERY_INCLUDE)


def test_what_is_scheduled_or_sent_by_name_exists():
    from deployments import purge

    app.loader.import_default_modules()
    named = {entry["task"] for entry in settings.CELERY_BEAT_SCHEDULE.values()} | {purge.SSH_RUN, purge.SSH_LIVE}
    assert named - set(app.tasks) == set()
