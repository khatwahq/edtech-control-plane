"""Celery application.

JSON only, never pickle (ARCHITECTURE.md §3). The serializer settings are applied after the Django settings, so no
setting can turn pickle back on.
"""

import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

JSON_ONLY = {
    "task_serializer": "json",
    "result_serializer": "json",
    "event_serializer": "json",
    "accept_content": ["json"],
    "result_accept_content": ["json"],
}

app = Celery("control_plane")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.conf.update(JSON_ONLY)
app.autodiscover_tasks()
