"""Runtime checks behind the guard tests: they inspect the configured app, not the source text."""

from __future__ import annotations

import re
import uuid
from contextlib import nullcontext

from django.core.cache import cache
from django.test import Client, override_settings
from django.urls import URLPattern, URLResolver, get_resolver, resolve
from django.urls.exceptions import Resolver404
from django.urls.resolvers import RoutePattern

# SECURITY_AND_PERMISSIONS.md §2: the complete list of unauthenticated endpoints, as URL paths. Login, TOTP verify and
# the two signed webhooks are added by the PRs that build them.
UNAUTHENTICATED_ALLOWLIST = {"/api/health/"}

METHODS = ("get", "head", "options", "post", "put", "patch", "delete")
DENIED = {401, 403}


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


# --- every route, every method, as an anonymous user ---------------------------------------------------------------

_SAMPLE_BY_CONVERTER = {
    "int": "1",
    "str": "x",
    "slug": "x",
    "path": "x",
    "uuid": str(uuid.UUID(int=1)),
    "drf_format_suffix": ".json",  # DRF's format-suffix converter includes the dot
}
_NAMED_GROUP = re.compile(r"\(\?P<(?P<name>\w+)>(?P<body>(?:[^()]|\([^()]*\))*)\)")


def _sample_from_route(route: str) -> str:
    return re.sub(r"<(?:(\w+):)?\w+>", lambda m: _SAMPLE_BY_CONVERTER.get(m.group(1) or "str", "x"), route)


def _sample_from_regex(regex: str) -> str:
    text = regex.lstrip("^").rstrip("$")
    # DRF format-suffix routes: "\.(?P<format>[a-z0-9]+)/?" -> ".json"
    text = re.sub(r"\\\.\(\?P<format>[^)]*\)", ".json", text)
    text = _NAMED_GROUP.sub(lambda m: "1", text)
    text = text.replace("/?", "/").replace("\\.", ".").replace("\\/", "/")
    return text


def _walk(patterns, prefix=""):
    for entry in patterns:
        piece = (
            _sample_from_route(str(entry.pattern))
            if isinstance(entry.pattern, RoutePattern)
            else _sample_from_regex(entry.pattern.regex.pattern)
        )
        if isinstance(entry, URLResolver):
            yield from _walk(entry.url_patterns, prefix + piece)
        elif isinstance(entry, URLPattern):
            yield prefix + piece, entry


def unauthenticated_endpoint_violations(urlconf: str | None = None, allowlist=UNAUTHENTICATED_ALLOWLIST) -> list[str]:
    """Sends an anonymous request with every method to every route of ``urlconf`` and reports each answer that is
    not 401/403, outside ``allowlist``. Whatever decides access (permission classes, ``|`` combinations,
    ``get_permissions()``, per-action permissions, plain Django views), only the actual answer counts."""
    violations: list[str] = []
    with override_settings(ROOT_URLCONF=urlconf) if urlconf else nullcontext():
        resolver = get_resolver(urlconf)
        client = Client(raise_request_exception=False)  # a crash for an anonymous user is a 500, still flagged
        for sample, pattern in _walk(resolver.url_patterns):
            path = "/" + sample.lstrip("/")
            try:
                match = resolve(path, urlconf)
            except Resolver404:
                violations.append(f"route {path} cannot be sampled ({pattern.pattern}); add a sample rule")
                continue
            if match.func is not pattern.callback:
                violations.append(f"route {path} resolves to another view; add a sample rule")
                continue
            if path in allowlist:
                continue
            for method in METHODS:
                cache.clear()  # throttling must not mask an open endpoint
                status = getattr(client, method)(path).status_code
                if status not in DENIED:
                    violations.append(f"{method.upper()} {path} -> {status} for an anonymous user")
    return violations
