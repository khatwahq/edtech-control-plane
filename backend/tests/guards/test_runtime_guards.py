"""Runtime guard tests (they fail CI)."""

from django.conf import settings

from config.celery import app as celery_app

from . import runtime_checks as rc
from . import scanners as s

# --- Celery: JSON only --------------------------------------------------------------------------------------------


def test_celery_uses_json_only():
    assert rc.celery_violations(celery_app.conf) == []


def test_no_pickle_in_backend_code():
    hits = [
        v for p in s.backend_python_files() if s.GUARDS_DIR not in p.parents for v in s.scan_pickle(p.read_text(), p)
    ]
    assert hits == []


def test_proof_pickle_scan_catches_bad_example():
    bad = 'import pickle\napp.conf.accept_content = ["json", "pickle"]\n"""docstring about pickle is fine"""\n'
    assert len(s.scan_pickle(bad, s.FIXTURES_DIR / "x.py")) == 2


def test_proof_celery_guard_catches_pickle():
    bad = {
        "task_serializer": "pickle",
        "result_serializer": "json",
        "event_serializer": "json",
        "accept_content": ["json", "pickle"],
        "result_accept_content": ["json"],
    }
    assert len(rc.celery_violations(bad)) == 2


# --- endpoints: deny by default, explicit allowlist ---------------------------------------------------------------


def test_only_listed_endpoints_are_unauthenticated():
    assert rc.unauthenticated_endpoint_violations() == []


def test_every_unlisted_route_uses_the_standard_access_rules():
    """Does not trust a 401/403: every route outside the allowlist has the default authentication and
    IsAuthenticated itself among its permissions, for every method and action (PHASES.md, phase 1 PR 2)."""
    assert rc.non_standard_access_violations() == []


def test_allowlist_entries_have_reasons_and_match_routes():
    assert all(len(reason.strip()) >= 10 for reason in rc.UNAUTHENTICATED_ALLOWLIST.values())
    assert not [v for v in rc.non_standard_access_violations() if v.startswith("allowlist entry")]


def test_proof_static_access_guard_sees_what_the_probe_cannot():
    urlconf = "tests.guards.fixtures.leaky_urls"
    violations = rc.non_standard_access_violations(urlconf=urlconf, allowlist={})
    static = {(v.split(" ")[1] if v.split(" ")[0].isupper() else v.split(" ")[0]).rstrip(":") for v in violations}
    probed = {v.split(" ")[1] for v in rc.unauthenticated_endpoint_violations(urlconf=urlconf, allowlist=set())}
    assert "/header-gate/" in static and "/header-gate/" not in probed  # 403 for the probe, open with a header
    assert {"/custom/", "/allow-or-admin/", "/read-only/", "/get-permissions/1/", "/function/", "/plain/x/"} <= static
    assert {"/api/things/reset/", "/api/things/reset.json/"} <= static
    assert not static & {"/protected/", "/api/things/", "/api/"}, static


def test_proof_allowlist_needs_a_reason():
    violations = rc.non_standard_access_violations(
        urlconf="tests.guards.fixtures.leaky_urls", allowlist={"/custom/": "ok"}
    )
    assert "allowlist entry /custom/ needs a written reason (10+ chars)" in violations


# --- who is an Owner: never exposed as a flag, never settable --------------------------------------------------------


def test_no_serializer_exposes_the_removed_owner_flag():
    assert rc.serializer_field_violations("is_owner") == []


def test_proof_owner_flag_guard_catches_bad_example():
    module = "tests.guards.fixtures.owner_serializers"
    assert rc.serializer_field_violations("is_owner", packages=[module]) == [
        f"{module}.Declared exposes is_owner",
        f"{module}.Listed exposes is_owner",
    ]


def test_staffuser_has_no_owner_flag_any_more():
    from accounts.models import StaffUser

    assert "is_owner" not in {f.name for f in StaffUser._meta.get_fields()}


# --- serializers: no unscoped related rows, no writable Owner marker ------------------------------------------------


def test_serializers_never_read_or_write_related_rows_unscoped():
    assert rc.serializer_scope_violations() == []


def test_proof_serializer_scope_guard_catches_bad_examples():
    module = "tests.guards.fixtures.rbac_serializers"
    assert rc.serializer_scope_violations(packages=[module]) == [
        f"{module}.Aliases.direct: is_system is writable",
        f"{module}.Aliases.nested: is_system is writable",
        f"{module}.Collections.ids: to-many related field (use SerializerMethodField with for_user)",
        f"{module}.Collections.names: to-many related field (use SerializerMethodField with for_user)",
        f"{module}.Collections.slugs: to-many related field (use SerializerMethodField with for_user)",
        f"{module}.Collections.writable: to-many related field (use SerializerMethodField with for_user)",
        f"{module}.DeclaredOwnerFlag.is_owner: exposes is_owner",
        f"{module}.DeclaredOwnerFlag.is_system: is_system is writable",
        f"{module}.ImplicitForeignKey.role: writable related field (unscoped queryset)",
        f"{module}.ImplicitForeignKey.user: writable related field (unscoped queryset)",
        f"{module}.NestedMany.sessions: nested list of SessionSerializer (unscoped related rows)",
        f"{module}.WritableRelated.user: writable related field (unscoped queryset)",
        f"{module}.WritableSystemFlag.is_system: is_system is writable",
    ]


# --- settings baseline ---------------------------------------------------------------------------------------------


def test_drf_is_deny_by_default_and_throttled():
    drf = settings.REST_FRAMEWORK
    assert drf["DEFAULT_PERMISSION_CLASSES"] == ["rest_framework.permissions.IsAuthenticated"]
    # The one authentication class: a full UserSession from accounts' middleware, CSRF on every unsafe request.
    # guard: not-a-secret: compares DRF setting names, not credentials
    assert drf["DEFAULT_AUTHENTICATION_CLASSES"] == ["accounts.authentication.StaffSessionAuthentication"]
    assert drf["DEFAULT_THROTTLE_CLASSES"] and drf["DEFAULT_THROTTLE_RATES"]["anon"]
    assert drf["DEFAULT_RENDERER_CLASSES"] == ["rest_framework.renderers.JSONRenderer"]


def test_cookies_and_headers():
    assert settings.SESSION_COOKIE_NAME.startswith("__Host-") and settings.CSRF_COOKIE_NAME.startswith("__Host-")
    assert settings.SESSION_COOKIE_SECURE and settings.SESSION_COOKIE_HTTPONLY
    # guard: not-a-secret: compares cookie attributes, not cookie values
    assert settings.SESSION_COOKIE_SAMESITE == "Strict" and settings.CSRF_COOKIE_SAMESITE == "Strict"
    assert settings.CSRF_COOKIE_SECURE
    assert settings.X_FRAME_OPTIONS == "DENY"
    assert settings.SECURE_REFERRER_POLICY == "same-origin"
    assert "default-src 'self'" in settings.CONTENT_SECURITY_POLICY


def test_no_wildcard_hosts_and_no_cors_app():
    assert not any("*" in host or host.startswith(".") for host in settings.ALLOWED_HOSTS)
    assert not any("cors" in app.lower() for app in settings.INSTALLED_APPS)
    assert not any("cors" in mw.lower() for mw in settings.MIDDLEWARE)
    assert "django.contrib.admin" not in settings.INSTALLED_APPS


def test_no_cors_headers_on_responses(client):
    evil = {"HTTP_ORIGIN": "https://evil.example"}
    for response in (
        client.get("/api/health/", **evil),
        client.options("/api/health/", HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET", **evil),
    ):
        assert not any(header.lower().startswith("access-control-") for header in response.headers)


def test_frontend_reads_the_same_csrf_cookie_name():
    import os

    import pytest

    csrf_ts = s.FRONTEND_SRC / "lib" / "api" / "csrf.ts"
    if not csrf_ts.is_file():
        if os.environ.get("CI"):
            pytest.fail("frontend/src/lib/api/csrf.ts not found in CI")
        pytest.skip("frontend is not mounted here")
    assert f'CSRF_COOKIE_NAME = "{settings.CSRF_COOKIE_NAME}"' in csrf_ts.read_text()


def test_proof_endpoint_guard_finds_every_anonymous_route():
    violations = rc.unauthenticated_endpoint_violations(urlconf="tests.guards.fixtures.leaky_urls", allowlist=set())
    routes = {v.split(" ")[1] for v in violations}
    assert routes == {
        "/custom/",
        "/allow-or-admin/",
        "/read-only/",
        "/get-permissions/1/",
        "/function/",
        "/plain/x/",
        "/api/things/reset/",
        "/api/things/reset.json/",
    }, violations
    assert not any(v.split(" ")[1] in {"/protected/", "/api/things/", "/api/"} for v in violations)


# --- every ModelSerializer is strict, whatever the import style -----------------------------------------------------


def test_every_project_model_serializer_is_strict():
    imported = rc.import_modules(rc.project_apps())
    assert "core.serializers" in imported  # every module of every project app is imported, not just a few
    assert rc.model_serializer_violations() == []


def test_proof_runtime_serializer_guard_catches_aliases_and_type():
    violations = rc.model_serializer_violations(packages=["tests.guards.fixtures.serializer_aliases"])
    module = "tests.guards.fixtures.serializer_aliases"
    assert violations == sorted(
        [
            f"{module}.Aliased: not a StrictModelSerializer",
            f"{module}.Built: not a StrictModelSerializer",
            f"{module}.StrictThenWidened: Meta.depth",
            f"{module}.StrictThenWidened: Meta.fields is '__all__'",
            f"{module}.ViaVariable: not a StrictModelSerializer",
        ]
    ), violations
