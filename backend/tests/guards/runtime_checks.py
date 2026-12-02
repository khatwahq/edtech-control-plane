"""Runtime checks behind the guard tests: they inspect the configured app, not the source text."""

from __future__ import annotations

import importlib
import pkgutil
import re
import uuid
from contextlib import nullcontext
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.test import Client, override_settings
from django.urls import URLPattern, URLResolver, get_resolver, resolve
from django.urls.exceptions import Resolver404
from django.urls.resolvers import RoutePattern

# SECURITY_AND_PERMISSIONS.md §2: the complete list of unauthenticated endpoints, as URL paths. Login, TOTP verify and
# the two signed webhooks are added by the PRs that build them.
UNAUTHENTICATED_ALLOWLIST = {"/api/health/"}

METHODS = ("get", "head", "options", "post", "put", "patch", "delete", "trace")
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


# --- every ModelSerializer in the project is a StrictModelSerializer ------------------------------------------------

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def project_apps() -> list[str]:
    """The project's own apps (a top-level package in backend/), from INSTALLED_APPS; test apps excluded."""
    return [
        app
        for app in settings.INSTALLED_APPS
        if (BACKEND_ROOT / app.split(".")[0]).is_dir() and not app.startswith("tests.")
    ]


def import_modules(packages) -> list[str]:
    """Imports every module of ``packages`` (serializers, views, services, mixins, …). An import error fails loudly."""
    imported = []
    for name in packages:
        package = importlib.import_module(name)
        imported.append(name)
        for info in pkgutil.walk_packages(getattr(package, "__path__", []), prefix=f"{name}."):
            importlib.import_module(info.name)
            imported.append(info.name)
    return imported


def _subclasses(cls):
    for sub in cls.__subclasses__():
        yield sub
        yield from _subclasses(sub)


def model_serializer_violations(packages=None) -> list[str]:
    """Walks ModelSerializer.__subclasses__() after importing ``packages``: catches aliases (``ModelSerializer as MS``,
    ``Base = serializers.ModelSerializer``) and classes built with ``type()``, which no source scan sees."""
    import sys

    from rest_framework.serializers import ALL_FIELDS, HyperlinkedModelSerializer, ModelSerializer

    from core.serializers import StrictModelSerializer

    packages = list(project_apps() if packages is None else packages)
    modules = import_modules(packages)

    def ours(module: str) -> bool:
        return any(module == p or module.startswith(f"{p}.") for p in packages)

    # 1. classes whose __module__ is ours; 2. any class bound in one of our modules' namespaces, whatever its
    # __module__: a class built with type() through DRF's metaclass reports "rest_framework.serializers".
    found: dict[type, str] = {
        cls: f"{cls.__module__}.{cls.__qualname__}" for cls in _subclasses(ModelSerializer) if ours(cls.__module__)
    }
    for module_name in modules:
        for attr, value in vars(sys.modules[module_name]).items():
            if isinstance(value, type) and issubclass(value, ModelSerializer) and value not in found:
                found[value] = f"{module_name}.{attr}"
    for base in (ModelSerializer, HyperlinkedModelSerializer, StrictModelSerializer):  # imported names, not ours
        found.pop(base, None)

    violations = []
    for cls, label in found.items():
        if not issubclass(cls, StrictModelSerializer):
            violations.append(f"{label}: not a StrictModelSerializer")
        meta = getattr(cls, "Meta", None)
        if meta is None:
            continue
        fields = getattr(meta, "fields", None)
        if fields == ALL_FIELDS or (isinstance(fields, (list, tuple)) and ALL_FIELDS in fields):
            violations.append(f"{label}: Meta.fields is '__all__'")
        if hasattr(meta, "exclude"):
            violations.append(f"{label}: Meta.exclude")
        if getattr(meta, "depth", 0):
            violations.append(f"{label}: Meta.depth")
    return sorted(violations)
