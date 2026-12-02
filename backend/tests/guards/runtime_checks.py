"""Runtime checks behind the guard tests: they inspect the configured app, not the source text."""

from __future__ import annotations

from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework.permissions import AllowAny

# SECURITY_AND_PERMISSIONS.md §2: the complete list of unauthenticated endpoints. Login, TOTP verify and the two
# signed webhooks are added by the PRs that build them.
UNAUTHENTICATED_ALLOWLIST = {"api/health/"}


def celery_violations(conf) -> list[str]:
    expected = {
        "task_serializer": "json",
        "result_serializer": "json",
        "event_serializer": "json",
        "accept_content": ["json"],
        "result_accept_content": ["json"],
    }
    violations = []
    for key, value in expected.items():
        actual = conf.get(key) if isinstance(conf, dict) else getattr(conf, key)
        if isinstance(value, list):
            actual = sorted(actual or [])
        if actual != value:
            violations.append(f"celery {key} = {actual!r}, expected {value!r}")
    return violations


def _walk(patterns, prefix=""):
    for entry in patterns:
        if isinstance(entry, URLResolver):
            yield from _walk(entry.url_patterns, prefix + str(entry.pattern))
        elif isinstance(entry, URLPattern):
            yield prefix + str(entry.pattern), entry.callback


def _view_permissions(callback):
    view_class = getattr(callback, "cls", None) or getattr(callback, "view_class", None)
    if view_class is None:
        return None  # a plain Django view: no DRF permission layer at all
    return list(getattr(view_class, "permission_classes", []))


def unauthenticated_endpoint_violations(patterns=None, allowlist=UNAUTHENTICATED_ALLOWLIST) -> list[str]:
    patterns = get_resolver().url_patterns if patterns is None else patterns
    violations = []
    for route, callback in _walk(patterns):
        permissions = _view_permissions(callback)
        if permissions is None:
            violations.append(f"{route}: plain Django view, no DRF permission check")
        elif (not permissions or any(p is AllowAny for p in permissions)) and route not in allowlist:
            violations.append(f"{route}: open to anonymous users and not in the allowlist")
    return violations
