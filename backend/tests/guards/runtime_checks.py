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

# SECURITY_AND_PERMISSIONS.md §2 (amended in phase 1, PR 2): the complete list of unauthenticated endpoints, as URL
# paths, each with the reason it must be reachable without a full session. The two signed webhooks are added by the
# PR that builds them. A path listed here that no longer exists fails the guard, so the list cannot go stale.
UNAUTHENTICATED_ALLOWLIST: dict[str, str] = {
    "/api/health/": "the control plane's own health for monitoring; says only {'status': 'ok'}",
    "/api/auth/csrf/": "sets the CSRF cookie the SPA needs before its first POST (the login)",
    "/api/auth/login/": "login, password step; gives only an mfa_pending session",
    "/api/auth/totp/verify/": "TOTP verify (or a recovery code); needs the mfa_pending session from the password step",
    "/api/auth/totp/enrol/": "TOTP enrolment; needs an enrolment session (password at first sign-in, or an "
    "enrolment link plus the password)",
    "/api/auth/totp/enrol/confirm/": "TOTP enrolment confirmation; same enrolment session as above",
    "/api/auth/password-reset/": "password-reset link request; one answer whatever the email",
    "/api/auth/password-reset/confirm/": "password-reset link; single-use token plus a TOTP code",
    "/api/auth/enrolment-link/": "enrolment link; single-use token plus the account's email and password, or for "
    "an invitation the invited email and a new password",
    "/hooks/report/": "the agent's report (observability O2): a per-server report token, stored hashed, checked "
    "before the body is read; 204 or an error code, nothing read back (design/observability.md §5)",
    "/hooks/monthly/": "the signed monthly report (design/finance.md §2.1): the same per-server report token and "
    "source-address rule as /hooks/report/, then an Ed25519 signature by the server's trusted key; 204 or an error "
    "code, nothing read back",
    "/hooks/sales-totals/": "the platform's signed monthly sales totals (edtech-sales-totals/1): the same per-server "
    "report token, source-address rule, trusted Ed25519 key and switch as /hooks/sales/; 204 or an error code",
    "/hooks/learning/": "the platform's signed daily learning document (edtech-learning/1): the same per-server "
    "report token, source-address rule and trusted Ed25519 key as /hooks/sales/; off by default (410), and per client; answers "
    "204 or an error code, with the highest number held on a conflict",
    "/hooks/sales/": "the platform's signed sales events (edtech-sales/1): the same per-server report token, "
    "source-address rule and trusted Ed25519 key as /hooks/monthly/; off by default (410); answers only the last "
    "accepted sequence number or an error code",
}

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


# --- every view outside the allowlist uses the standard deny-by-default set -----------------------------------------
#
# A 401/403 for an anonymous request proves little: a custom permission can deny anonymous users and still let anyone
# with some header in. So the guard also inspects what decides access, per route and per method (and action): the
# authentication classes must be exactly the default ones, IsAuthenticated itself (not a subclass, not inside |, ~
# or &) must be among the permissions (others may only narrow it, DRF ANDs them), and the view must not override
# the methods that run those checks. Plain Django views are non-standard by definition.

_CHECK_METHODS = ("initial", "check_permissions", "perform_authentication", "get_authenticators")


def _default_authenticators() -> list[type]:
    from rest_framework.settings import api_settings

    return list(api_settings.DEFAULT_AUTHENTICATION_CLASSES)


def non_standard_access_violations(urlconf: str | None = None, allowlist=UNAUTHENTICATED_ALLOWLIST) -> list[str]:
    from rest_framework.permissions import IsAuthenticated
    from rest_framework.request import Request
    from rest_framework.test import APIRequestFactory
    from rest_framework.views import APIView

    violations: list[str] = []
    factory = APIRequestFactory()
    seen: set[str] = set()
    with override_settings(ROOT_URLCONF=urlconf) if urlconf else nullcontext():
        resolver = get_resolver(urlconf)
        default_auth = _default_authenticators()
        for sample, pattern in _walk(resolver.url_patterns):
            path = "/" + sample.lstrip("/")
            seen.add(path)
            if path in allowlist:
                continue
            callback = pattern.callback
            cls = getattr(callback, "cls", None)
            if cls is None or not issubclass(cls, APIView):
                violations.append(f"{path}: not a DRF view, so not deny-by-default; allowlist it with a reason")
                continue
            for name in _CHECK_METHODS:
                if getattr(cls, name) is not getattr(APIView, name):
                    violations.append(f"{path}: {cls.__name__} overrides {name}()")
            actions = getattr(callback, "actions", None) or {}
            try:
                kwargs = resolve(path, urlconf).kwargs
            except Resolver404:
                kwargs = {}
            for method in METHODS:
                view = cls(**getattr(callback, "initkwargs", {}))
                view.action_map = actions
                view.action = actions.get(method)
                view.args, view.kwargs, view.format_kwarg, view.headers = (), kwargs, None, {}
                view.request = Request(factory.generic(method.upper(), path))
                try:
                    permissions = view.get_permissions()
                    authenticators = view.get_authenticators()
                except Exception as exc:  # a view whose permissions cannot be read is not reviewed
                    violations.append(f"{method.upper()} {path}: permissions cannot be read ({exc!r})")
                    continue
                # guard: not-a-secret: compares authentication classes, not credentials
                if [type(a) for a in authenticators] != default_auth:
                    violations.append(f"{method.upper()} {path}: non-standard authentication classes")
                if not any(type(p) is IsAuthenticated for p in permissions):
                    names = ", ".join(type(p).__name__ for p in permissions) or "none"
                    violations.append(f"{method.upper()} {path}: no IsAuthenticated in its permissions ({names})")
    stale = sorted(set(allowlist) - seen) if allowlist is UNAUTHENTICATED_ALLOWLIST else []
    violations += [f"allowlist entry {path} matches no route; remove it" for path in stale]
    reasons = allowlist.items() if isinstance(allowlist, dict) else ()
    violations += [f"allowlist entry {p} needs a written reason (10+ chars)" for p, r in reasons if len(r.strip()) < 10]
    return sorted(set(violations))


# --- who is an Owner is never settable through the API ---------------------------------------------------------------
#
# The temporary is_owner flag is gone (phase 1 PR 3): no serializer may declare or list it again. The Owner role's
# marker, Role.is_system, may be shown (the roles list marks the Owner role as locked) but never written: any
# serializer field named is_system must be read-only. Assigning the Owner role is refused by rbac.services (tested
# per endpoint).


def serializer_field_violations(field_name: str, packages=None) -> list[str]:
    """Every Serializer class bound in a project module must not declare or list ``field_name``."""
    import sys

    from rest_framework.serializers import BaseSerializer

    packages = list(project_apps() if packages is None else packages)
    modules = import_modules(packages)
    violations = []
    for module_name in modules:
        for attr, value in vars(sys.modules[module_name]).items():
            if not (isinstance(value, type) and issubclass(value, BaseSerializer)):
                continue
            if not any(value.__module__ == p or value.__module__.startswith(f"{p}.") for p in packages):
                continue
            meta_fields = getattr(getattr(value, "Meta", None), "fields", ()) or ()
            if field_name in getattr(value, "_declared_fields", {}) or field_name in meta_fields:
                violations.append(f"{module_name}.{attr} exposes {field_name}")
    return sorted(set(violations))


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


# --- serializers never read or write related rows unscoped ----------------------------------------------------------


def _project_serializers(packages) -> list[tuple[str, type]]:
    import sys

    from rest_framework.serializers import BaseSerializer, ModelSerializer

    modules = import_modules(packages)
    found: dict[type, str] = {}
    for module_name in modules:
        for attr, value in vars(sys.modules[module_name]).items():
            if not (isinstance(value, type) and issubclass(value, BaseSerializer)):
                continue
            if not any(value.__module__ == p or value.__module__.startswith(f"{p}.") for p in packages):
                continue
            if issubclass(value, ModelSerializer) and getattr(value, "Meta", None) is None:
                continue  # an abstract base (StrictModelSerializer itself)
            found.setdefault(value, f"{module_name}.{attr}")
    return sorted(((label, cls) for cls, label in found.items()), key=lambda item: item[0])


def serializer_scope_violations(packages=None) -> list[str]:
    """Builds every serializer's fields (implicit ones included) and flags: a writable related field (DRF gives it a
    class-level ``queryset``, unscoped: take an id and resolve it with for_user in the view instead); a nested list of
    model serializers (it reads a related manager unscoped: use a SerializerMethodField with for_user); a writable
    ``is_system``; any ``is_owner``."""
    from rest_framework import serializers as drf

    packages = list(project_apps() if packages is None else packages)
    violations = []
    for label, cls in _project_serializers(packages):
        try:
            fields = cls().fields
        except Exception as exc:  # a serializer whose fields cannot be built is not reviewed
            violations.append(f"{label}: fields cannot be built ({exc!r})")
            continue
        for name, field in fields.items():
            if isinstance(field, drf.ManyRelatedField):
                violations.append(f"{label}.{name}: to-many related field (use SerializerMethodField with for_user)")
            elif isinstance(field, drf.RelatedField) and not field.read_only:
                violations.append(f"{label}.{name}: writable related field (unscoped queryset)")
            if isinstance(field, drf.ListSerializer) and isinstance(field.child, drf.ModelSerializer):
                violations.append(
                    f"{label}.{name}: nested list of {type(field.child).__name__} (unscoped related rows)"
                )
            if (name == "is_system" or field.source_attrs[-1:] == ["is_system"]) and not field.read_only:
                violations.append(f"{label}.{name}: is_system is writable")
            if name == "is_owner":
                violations.append(f"{label}.{name}: exposes is_owner")
    return sorted(violations)
