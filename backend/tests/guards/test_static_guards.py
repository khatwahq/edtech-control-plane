"""Static guard tests (they fail CI). Each guard has a repository scan and a proof on a known-bad example."""

import os
from pathlib import Path

import pytest

from . import scanners as s

FIX = s.FIXTURES_DIR


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _scan_backend(scanner) -> list[str]:
    violations: list[str] = []
    for path in s.backend_python_files():
        violations += scanner(_read(path), path)
    return violations


# 1. serializers ---------------------------------------------------------------------------------------------------


def test_serializers_are_strict_with_explicit_fields():
    """Every ModelSerializer subclasses StrictModelSerializer; no '__all__'/ALL_FIELDS, exclude, depth or setattr."""
    assert _scan_backend(s.scan_serializer_fields) == []


def test_proof_serializer_guard_catches_bad_example():
    violations = s.scan_serializer_fields(_read(FIX / "bad_serializer.py.txt"), FIX / "bad_serializer.py")
    # both classes subclass ModelSerializer directly (2), plus '__all__' and exclude (2)
    assert len(violations) == 4
    assert any("'__all__'" in v for v in violations) and any("exclude" in v for v in violations)


# 2. view querysets ------------------------------------------------------------------------------------------------


def test_view_querysets_come_from_for_user():
    assert _scan_backend(s.scan_view_querysets) == []


def test_proof_queryset_guard_catches_bad_example():
    path = FIX / "views" / "views.py"
    violations = s.scan_view_querysets(_read(FIX / "views" / "views.py.txt"), path)
    # .objects.all(), .objects.filter(), ._default_manager; not for_user(), not the reviewed exception
    assert [v.split(":")[1] for v in violations] == ["5", "9", "10"], violations


def test_proof_queryset_guard_needs_a_reason():
    source = "def v(request):\n    # guard: unscoped-ok: short\n    return M.objects.all()\n"
    assert s.scan_view_querysets(source, Path("app/views.py")) != []


# 3. secrets and shell ---------------------------------------------------------------------------------------------


def test_no_equality_on_secrets_and_no_shell_true():
    assert _scan_backend(s.scan_secret_comparisons) == []


def test_proof_secret_guard_catches_bad_example():
    violations = s.scan_secret_comparisons(_read(FIX / "bad_secrets.py.txt"), FIX / "bad_secrets.py")
    lines = sorted(int(v.split(":")[1]) for v in violations)
    assert lines == [6, 8, 14], violations


# 4. app boundaries ------------------------------------------------------------------------------------------------


def test_apps_use_each_other_only_through_services_and_models():
    assert _scan_backend(s.scan_app_boundaries) == []


def test_proof_boundary_guard_catches_bad_example():
    violations = s.scan_app_boundaries(_read(FIX / "bad_boundaries.py.txt"), FIX / "x.py", owner="vault")
    assert len(violations) == 3, violations  # accounts.views, rbac.catalog, audit.shipper


# 5. CORS ----------------------------------------------------------------------------------------------------------

_CORS_SCAN_SUFFIXES = {".py", ".txt", ".in", ".toml", ".ts", ".tsx", ".js", ".json", ".yml", ".yaml", ".conf", ".html"}


def _cors_scan_files():
    skip = {"node_modules", ".git", "dist", "__pycache__", ".venv", "venv", "docs"}
    for path in sorted(s.REPO_ROOT.rglob("*")):
        rel_parts = set(path.relative_to(s.REPO_ROOT).parts)
        if not path.is_file() or rel_parts & skip or path.suffix not in _CORS_SCAN_SUFFIXES:
            continue
        if s.GUARDS_DIR in path.parents or path.name == "package-lock.json":
            continue
        yield path


def test_no_cors_anywhere():
    violations: list[str] = []
    for path in _cors_scan_files():
        violations += s.scan_cors(_read(path), path)
    assert violations == []


def test_proof_cors_guard_catches_bad_example():
    assert len(s.scan_cors(_read(FIX / "bad_cors.txt"), FIX / "bad_cors.txt")) == 3


# 6. frontend browser storage --------------------------------------------------------------------------------------


def test_frontend_keeps_no_tokens_in_browser_storage():
    if not s.FRONTEND_SRC.is_dir():
        if os.environ.get("CI"):
            pytest.fail("frontend/src not found in CI")
        pytest.skip("frontend/src is not mounted here (backend-only container)")
    violations: list[str] = []
    for path in sorted(s.FRONTEND_SRC.rglob("*")):
        if path.is_file() and path.suffix in {".ts", ".tsx", ".js", ".jsx"}:
            violations += s.scan_browser_storage(_read(path), path)
    assert violations == []


def test_proof_browser_storage_guard_catches_bad_example():
    violations = s.scan_browser_storage(_read(FIX / "bad_frontend.ts.txt"), FIX / "bad_frontend.ts")
    assert len(violations) == 4, violations  # localStorage, sessionStorage, Authorization, Bearer


# --- review of PR #2: snippets the first version missed ----------------------------------------------------------


def test_proof_serializer_guard_catches_review_snippets():
    violations = s.scan_serializer_fields(_read(FIX / "bad_serializer_more.py.txt"), FIX / "bad_serializer_more.py")
    lines = sorted(int(v.split(":")[1]) for v in violations)
    # 7 not Strict, 16 ALL_FIELDS, 23 depth, 26 Hyperlinked, 32 Meta.fields after the class, 33 setattr
    assert lines == [7, 16, 23, 26, 32, 33], violations


def test_proof_secret_guard_catches_review_snippets():
    violations = s.scan_secret_comparisons(_read(FIX / "bad_secrets_more.py.txt"), FIX / "bad_secrets_more.py")
    lines = sorted(int(v.split(":")[1]) for v in violations)
    # hexdigest, digest, header .get, META[...], header .get with default, code, recovery_code, otp + totp;
    # not the HTTP status code on line 21
    assert lines == [5, 7, 9, 11, 13, 15, 17, 19, 19], violations


def test_guard_app_list_matches_installed_apps():
    from django.conf import settings

    own = {
        app
        for app in settings.INSTALLED_APPS
        if (s.BACKEND_ROOT / app.split(".")[0]).is_dir() and not app.startswith("tests.")
    }
    assert own == s.APPS | {"core"}, f"update APPS in tests/guards/scanners.py: {sorted(own ^ (s.APPS | {'core'}))}"


def test_proof_process_guard_catches_os_calls():
    violations = s.scan_secret_comparisons(_read(FIX / "bad_process.py.txt"), FIX / "bad_process.py")
    assert sorted(int(v.split(":")[1]) for v in violations) == [5, 6, 7, 8], violations


def test_proof_process_guard_catches_aliases_and_getattr():
    violations = s.scan_secret_comparisons(_read(FIX / "bad_process_more.py.txt"), FIX / "bad_process_more.py")
    # from os import system / popen / execv, o.system, getattr(o, "spawnl"), getattr(os, "system"); not o.path.join
    assert sorted(int(v.split(":")[1]) for v in violations) == [2, 3, 4, 8, 9, 10], violations
