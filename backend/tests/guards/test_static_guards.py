"""Static guard tests (they fail CI). Each guard has a repository scan and a proof on a known-bad example."""

import ast
import os
import re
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


# 2. querysets: every app module (views, serializers, mixins, services, tasks, commands) --------------------------


def _scan_apps(scanner) -> list[str]:
    violations: list[str] = []
    for path in s.app_python_files():
        violations += scanner(_read(path), path)
    return violations


def test_app_files_cover_every_kind_of_module():
    names = {str(p.relative_to(s.BACKEND_ROOT)) for p in s.app_python_files()}
    assert {"accounts/services.py", "accounts/serializers.py", "rbac/views.py", "rbac/services.py"} <= names
    assert {"rbac/management/commands/remove_owner.py", "accounts/tasks.py"} <= names
    assert not any("/migrations/" in n or n.startswith("tests/") for n in names)


def test_querysets_come_from_for_user():
    assert _scan_apps(s.scan_querysets) == []


def test_proof_queryset_guard_catches_bad_view_example():
    path = FIX / "views" / "views.py"
    violations = s.scan_querysets(_read(FIX / "views" / "views.py.txt"), path)
    # .objects.all(), .objects.filter(), ._default_manager; not for_user(), not the reviewed exception
    assert [v.split(":")[1] for v in violations] == ["5", "9", "10"], violations


def test_proof_queryset_guard_catches_services_mixins_related_managers_prefetch_and_serializers():
    violations = s.scan_querysets(_read(FIX / "bad_querysets.py.txt"), FIX / "bad_querysets.py")
    lines = sorted(int(v.split(":")[1]) for v in violations)
    # 6 service, 11 get_object_or_404 in a mixin, 15 .all(), 16 .filter(), 17 note_set, 18 .get(pk=),
    # 23 prefetch_related("notes"), 24 Prefetch with an unscoped queryset (and its .objects.all()),
    # 29 related field with an unscoped queryset (and a bare for_user is not a call), 30 _base_manager + related field
    assert lines == [6, 11, 15, 16, 17, 18, 23, 24, 24, 29, 30, 30], violations


def test_proof_queryset_guard_needs_a_reason():
    source = "def v(request):\n    # guard: unscoped-ok: short\n    return M.objects.all()\n"
    assert s.scan_querysets(source, Path("app/services.py")) != []


# 2b. permission keys ----------------------------------------------------------------------------------------------


def _project_catalog() -> dict[str, str]:
    from rbac import catalog

    own_apps = {app.split(".")[0] for app in s.APPS | {"core"}}
    return {p.key: p.reserved for p in catalog.permissions() if p.app in own_apps}


def test_every_permission_key_in_code_is_in_the_catalog_and_every_key_is_used_or_reserved():
    from rbac import catalog

    known = catalog.keys()
    used: set[str] = set()
    violations: list[str] = []
    for path in s.app_python_files():
        if path.name in {"catalog.py", "permission_catalog.py"}:
            continue  # the registrations themselves are not uses
        found, bad = s.scan_permission_keys(_read(path), path, known)
        used |= found
        violations += bad
    assert violations == []
    assert s.catalog_usage_violations(_project_catalog(), used) == []
    assert {"users.view", "users.manage", "roles.manage"} <= used


def test_catalog_is_exactly_what_is_built():
    """Phase 1 keys, phase 2 PR 2a's fleet keys, PR 2b's release keys and phase 3 PR 3a's alert keys; a new key is
    added here by its PR."""
    catalog = _project_catalog()
    assert catalog.keys() == {
        # decision 56: one export permission per data type
        "clients.export",
        "finance.export",
        "activity.export",
        "crm.export",
        "reports.export",
        "users.view",
        "users.manage",
        "roles.manage",
        "sessions.revoke_any",
        "audit.view",
        "clients.view",
        "clients.manage",
        "clients.business_metrics",
        "clients.suspend",
        "clients.go_live",
        "env_backups.view",
        "env_backups.upload",
        "env_backups.download",
        "env_backups.drill",
        "clients.onboard",
        "clients.domain.manage",
        "clients.brand.edit",
        "servers.view",
        "servers.manage",
        "servers.provider",
        "monitoring.limits",
        "servers.costs",
        "servers.secrets",
        "servers.set_host_key",
        "servers.access.manage",
        "releases.view",
        "releases.manage",
        "alerts.view",
        "alerts.ack",
        "features.manage",
        "features.sign",
        "deploy.uat",
        "deploy.live",
        "deploy.approve",
        "crm.view",
        "crm.manage",
        "crm.assign",
        "crm.erase",
        "pipeline.configure",
        "finance.view",
        "finance.manage",
        "finance.record_payment",
        "finance.revenue",
        "finance.expenses.view",
        "finance.expenses.manage",
        "finance.partners.view",
        "finance.partners.manage",
        "sales.view",
        "aireviewer.view",
        "aireviewer.manage",
        "aireviewer.keys",
        "aireviewer.costs",
        "video.view",
        "video.manage",
        "video.costs",
    }


def test_proof_permission_key_guard_catches_bad_example():
    known = {"roles.manage", "users.view", "users.manage", "audit.view"}
    used, violations = s.scan_permission_keys(
        _read(FIX / "bad_permission_keys.py.txt"), FIX / "bad_permission_keys.py", known
    )
    bad = sorted(v.split("permission ")[1].split(" ")[0] for v in violations)
    assert bad == ["'audit.veiw'", "'clients.edit'", "'role.manage'", "'roles.delete'", "'users.mange'"], violations
    assert used == {"roles.manage", "users.view"}  # "auth.login.failed" is an audit action, not a key position
    report = s.catalog_usage_violations({"roles.manage": "", "users.manage": "", "audit.view": "PR 4 builds it"}, used)
    assert report == ["catalog key 'users.manage' is used by no code and not reserved (give a reason or remove it)"]
    stale = s.catalog_usage_violations({"roles.manage": "reserved for later"}, used)
    assert stale == ["catalog key 'roles.manage' is used now: drop its reserved reason"]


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


# 6b. base images pinned by digest ----------------------------------------------------------------------------------


def test_every_base_image_is_pinned_by_digest():
    files = s.image_pin_files()
    names = {path.relative_to(s.REPO_ROOT).as_posix() for path in files}
    if "docker-compose.dev.yml" not in names:
        if os.environ.get("CI"):
            pytest.fail("the repository root is not mounted in CI")
        pytest.skip("only backend/ is mounted here (backend-only container)")
    # the images this repository builds or runs; a new one is added here when it is added to the repo
    assert {
        "backend/Dockerfile",
        "frontend/Dockerfile",
        "docker-compose.dev.yml",
        ".github/workflows/ci.yml",
        "deploy/compose.prod.yml",
        "deploy/compose.proxy.yml",
        "deploy/edge/Dockerfile",
        "deploy/smoke/compose.smoke-nginx.yml",
    } <= names
    violations: list[str] = []
    for path in files:
        violations += s.scan_image_pins(_read(path), path)
    assert violations == []


def test_proof_image_pin_guard_catches_bad_example():
    violations = s.scan_image_pins(_read(FIX / "bad_images.txt"), FIX / "bad_images.txt")
    # FROM tag only, FROM digest without a tag, FROM via build argument, image: latest, image: tag only, quoted image,
    # flow-style image, quoted keys in flow and block style (the pinned flow-style one passes)
    assert len(violations) == 9, violations


# 6c. no env file in a production image's build context -----------------------------------------------------------


def test_production_dockerignores_exclude_env_files_at_any_depth():
    if not (s.REPO_ROOT / "docker-compose.dev.yml").is_file():
        if os.environ.get("CI"):
            pytest.fail("the repository root is not mounted in CI")
        pytest.skip("only backend/ is mounted here (backend-only container)")
    violations: list[str] = []
    for name in s.PRODUCTION_DOCKERIGNORES:
        path = s.REPO_ROOT / name
        if not path.is_file():
            violations.append(f"{name}: missing (a production image's build context needs one)")
            continue
        violations += s.scan_dockerignore_env(_read(path), path)
    assert violations == []


def test_proof_dockerignore_guard_catches_bad_examples():
    root_only = s.scan_dockerignore_env(_read(FIX / "bad_dockerignore.txt"), FIX / "bad_dockerignore.txt")
    assert len(root_only) == 2, root_only  # root-only .env and .env.* miss nested files
    reinclude = s.scan_dockerignore_env("*\n!Caddyfile\n!config/.env\n", FIX / "allowlist")
    assert len(reinclude) == 1, reinclude  # allowlist that lets an env file back in
    assert s.scan_dockerignore_env("*\n!Caddyfile\n", FIX / "allowlist") == []
    assert s.scan_dockerignore_env("node_modules\n**/.env\n**/.env.*\n", FIX / "good") == []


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


def test_proof_raw_queries_and_constructors():
    path = Path("app/example.py")
    names = ["cursor", "cursor", "raw", "RawSQL", "extra", "QuerySet", "ScopedQuerySet", "QuerySet"]
    assert s.scan_querysets(_read(FIX / "raw_queries.py.txt"), path) == [
        f"{path}:{line}: {name}() bypasses for_user()" for line, name in enumerate(names, 1)
    ]


def test_proof_literal_key_keywords():
    path = Path("app/example.py")
    used, bad = s.scan_permission_keys(_read(FIX / "key_keywords.py.txt"), path, {"known.read"})
    assert used == {"known.read"}
    assert bad == [
        f"{path}:{line}: permission 'bad.{key}' is not in the catalog"
        for line, key in enumerate(["read", "check", "scope", "require", "any"], 1)
    ]


# credential writers: the account row is locked and its status checked first (docs/DEVELOPMENT.md) -----------------


def _credential_sources() -> dict[str, str]:
    paths = (*s.CREDENTIAL_MODULES, *s.CREDENTIAL_GATE_MODULES)
    return {name: _read(s.BACKEND_ROOT / name) for name in paths}


def test_every_credential_writer_takes_the_account_lock_first():
    sources = _credential_sources()
    gates = s.credential_gates(sources)
    violations = []
    for name in s.CREDENTIAL_MODULES:
        violations += s.scan_credential_writers(sources[name], s.BACKEND_ROOT / name, gates)
    assert violations == []


def test_the_credential_lists_name_real_functions():
    defined = {f.name for source in _credential_sources().values() for f in s._functions(s.ast.parse(source))}
    listed = s.CREDENTIAL_GATES | s.CREDENTIAL_SPENDERS | s.CREDENTIAL_PRIMITIVES
    assert listed - defined == set(), "update the credential lists in tests/guards/scanners.py"


def test_no_app_module_calls_a_credential_primitive_from_outside():
    inside = {s.BACKEND_ROOT / name for name in s.CREDENTIAL_MODULES}
    violations = []
    for path in s.app_python_files():
        if path not in inside:
            violations += s.scan_primitive_calls(_read(path), path)
    assert violations == []


def test_proof_credential_writer_guard_catches_bad_example():
    source = _read(FIX / "bad_credential_writer.py.txt")
    gates = s.credential_gates({"bad": source})
    assert "_begin" in gates
    violations = s.scan_credential_writers(source, FIX / "bad_credential_writer.py", gates)
    assert sorted(int(v.split(":")[1]) for v in violations) == [2, 8, 12, 16], violations
    assert s.scan_primitive_calls("def view(u):\n    services.create_link(u, 'x')\n", Path("app/views.py"))


# 10. the audit log ------------------------------------------------------------------------------------------------


def test_only_audit_record_writes_the_audit_log():
    violations: list[str] = []
    for path in s.app_python_files():
        violations += s.scan_audit_writers(_read(path), path)
    assert violations == []


def test_proof_audit_writer_guard_catches_other_apps():
    violations = s.scan_audit_writers(_read(FIX / "bad_audit_writers.py.txt"), FIX / "x.py", owner="rbac")
    lines = sorted({int(v.split(":")[1]) for v in violations})
    assert lines == [2, 7, 8, 9, 13], violations


def test_proof_audit_writer_guard_catches_writes_inside_the_audit_app():
    violations = s.scan_audit_writers(_read(FIX / "bad_audit_inside.py.txt"), FIX / "x.py", owner="audit")
    lines = sorted({int(v.split(":")[1]) for v in violations})
    assert lines == [6, 7, 8, 9, 13], violations


# 11. no credentials in models -----------------------------------------------------------------------------------------


def test_no_model_outside_accounts_has_a_credential_like_field():
    violations: list[str] = []
    for path in s.backend_python_files():
        if path.name == "models.py" and s._owning_app(path):
            violations += s.scan_credential_fields(_read(path), path)
    assert violations == []


@pytest.mark.django_db
def test_no_installed_model_outside_accounts_has_a_credential_like_field():
    from django.apps import apps

    found = [
        f"{model._meta.label}.{field.name}"
        for model in apps.get_models()
        if model._meta.app_label not in s.CREDENTIAL_APPS
        for field in model._meta.get_fields()
        if hasattr(field, "attname")
        and s.credential_like_field(model._meta.app_label, field.name, model._meta.object_name)
    ]
    assert found == []


def test_the_credential_guard_has_exactly_two_named_model_exceptions():
    """decision 25: fleet.ServerCredential; decision 36: features.SigningKey; a field of the same name on another model
    of those apps fails."""
    assert s.ALLOWED_CREDENTIAL_MODELS in ({("fleet", "ServerCredential"), ("features", "SigningKey")},)
    assert not s.credential_like_field("features", "private_ciphertext", "SigningKey")
    assert s.credential_like_field("features", "private_ciphertext", "FeatureFile")
    assert s.credential_like_field("fleet", "private_ciphertext", "SigningKey")
    assert not s.credential_like_field("fleet", "private_ciphertext", "ServerCredential")
    assert s.credential_like_field("fleet", "private_ciphertext", "Server")
    assert s.credential_like_field("fleet", "private_ciphertext")
    assert s.credential_like_field("monitoring", "private_ciphertext", "ServerCredential")
    source = "class Server(models.Model):\n    ssh_private_key = models.TextField()\n"
    assert s.scan_credential_fields(source, FIX / "x.py", app="fleet")


def test_proof_credential_field_guard_catches_bad_example():
    found = s.scan_credential_fields(_read(FIX / "bad_credential_fields.py.txt"), FIX / "x.py", app="fleet")
    assert [line.split(":")[1] for line in found] == ["6", "7", "8", "9", "10"]
    assert s.scan_credential_fields(_read(FIX / "bad_credential_fields.py.txt"), FIX / "x.py", app="accounts") == []


# 12. network code only in releases.github, notifications.telegram, monitoring.probes, remote.transport, remote.zot,
# releases.mirror and aireviewer.client


def test_no_module_but_the_listed_network_modules_imports_a_network_client():
    violations: list[str] = []
    for path in s.network_scan_files():
        violations += s.scan_network_imports(_read(path), path)
    assert violations == []
    scanned = {str(p.relative_to(s.BACKEND_ROOT)) for p in s.network_scan_files()}
    assert scanned >= s.NETWORK_MODULES_ALLOWED and "manage.py" in scanned  # every backend module but the tests
    assert {
        "releases/github.py",
        "notifications/telegram.py",
        "monitoring/probes.py",
        "remote/transport.py",
        "remote/zot.py",
        "releases/mirror.py",
        "monitoring/contabo.py",
        "aireviewer/client.py",
        "cloudflare/api.py",
        "remote/vstream.py",
        "video/usage_client.py",
    } == s.NETWORK_MODULES_ALLOWED
    assert not any(name.startswith("tests/") for name in scanned)


def test_the_mirror_connects_only_to_the_hosts_of_decision_34():
    """releases.mirror names its outbound hosts in one tuple: exactly decision 34's (D6, V8) and the GitHub API, which
    DECISIONS.md lists too. Its only http.client connections go to API_HOST and ASSET_HOST; skopeo's go to ghcr.io (its
    layers come from pkg-containers.githubusercontent.com)."""
    from releases import mirror

    assert set(mirror.OUTBOUND_HOSTS) == s.MIRROR_OUTBOUND_HOSTS
    decisions = (s.BACKEND_ROOT.parent / "docs" / "DECISIONS.md").read_text()
    entry = decisions[decisions.index("34. **The image registry") : decisions.index("35. **")]
    for host in s.MIRROR_OUTBOUND_HOSTS - {"api.github.com"}:
        assert host in entry, host
    source = _read(s.BACKEND_ROOT / "releases" / "mirror.py")
    tree = ast.parse(source)
    connections = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") in {"HTTPSConnection", "HTTPConnection"}
    ]
    assert len(connections) == 1 and getattr(connections[0].func, "attr", "") == "HTTPSConnection"
    assert "HTTPConnection(" not in source and "urlopen" not in source and "shell=True" not in source


def test_proof_network_import_guard_catches_bad_example():
    found = s.scan_network_imports(_read(FIX / "bad_network_import.py.txt"), FIX / "x.py", rel="fleet/x.py")
    assert [line.split(":")[1] for line in found] == ["2", "4", "5", "6", "9", "10"]
    for rel in s.NETWORK_MODULES_ALLOWED:
        assert s.scan_network_imports(_read(FIX / "bad_network_import.py.txt"), FIX / "x.py", rel=rel) == []
    # the other modules of the same apps are not allowed
    for rel in (
        "releases/services.py",
        "notifications/services.py",
        "monitoring/services.py",
        "remote/services.py",
        "remote/registry.py",
    ):
        assert s.scan_network_imports(_read(FIX / "bad_network_import.py.txt"), FIX / "x.py", rel=rel)


# 13. no data export from the frontend ---------------------------------------------------------------------------------


def _frontend_sources() -> list[Path]:
    if not s.FRONTEND_SRC.is_dir():
        if os.environ.get("CI"):
            pytest.fail("frontend/src not found in CI")
        pytest.skip("frontend/src is not mounted here (backend-only container)")
    return [p for p in sorted(s.FRONTEND_SRC.rglob("*")) if p.is_file() and p.suffix in {".ts", ".tsx", ".js", ".jsx"}]


def test_frontend_offers_no_export_or_download():
    violations: list[str] = []
    for path in _frontend_sources():
        violations += s.scan_frontend_exports(_read(path), path)
    violations += s.scan_frontend_export_dependencies(_read(s.FRONTEND_SRC.parent / "package.json"))
    assert violations == []


def test_the_only_download_is_a_file_the_server_made():
    """Nothing else in the frontend may export, not even the recovery codes (written down by hand since PR 2c). The one
    helper takes the export API's answer, and only the export API's own module uses it."""
    helper = "frontend/src/lib/exportFile.ts"
    word = {"a CSV, spreadsheet or PDF library"}  # "xlsx", said to the API; the package is refused everywhere
    feature = "frontend/src/features/exports/"
    assert s.EXPORT_EXCEPTIONS[helper] == {"URL.createObjectURL", "a download attribute"}
    assert {rel: what for rel, what in s.EXPORT_EXCEPTIONS.items() if rel != helper and ".test." not in rel} == {
        f"{feature}ExportButton.tsx": word,
        f"{feature}exportsApi.ts": word,
    }
    assert set(s.EXPORT_EXCEPTIONS) - {helper} <= {f"{feature}{n}" for n in ("ExportButton.tsx", "exportsApi.ts",
                                                                            "exports.test.tsx")}  # fmt: skip
    users = [path for path in _frontend_sources() if "lib/exportFile" in _read(path)]
    assert [path.name for path in users if ".test." not in path.name] == ["exportsApi.ts"]
    text = _read(s.FRONTEND_SRC / "lib" / "exportFile.ts")
    assert re.search(r"export async function \w+\(response: Response\)", text)


def test_proof_export_guard_catches_bad_example():
    found = s.scan_frontend_exports(_read(FIX / "bad_export.tsx.txt"), FIX / "x.tsx", rel="frontend/src/features/x.tsx")
    kinds = {line.split(": ")[1] for line in found}
    assert kinds == {
        "a Blob", "URL.createObjectURL", "a download attribute", "a save-file call",
        "window.print (printing a page is an export)", "a copy-to-clipboard call", "a data-URL file",
        "an export file type", "a CSV, spreadsheet or PDF library",
    }  # fmt: skip
    assert [line.split(":")[1] for line in found if "library" in line] == ["1", "2"]
    # the recovery codes' file, which once had a download, gets no allowance
    there = s.scan_frontend_exports(
        _read(FIX / "bad_export.tsx.txt"), FIX / "x.tsx", rel="frontend/src/features/auth/RecoveryCodes.tsx"
    )
    assert len(there) == len(found)
    deps = s.scan_frontend_export_dependencies('{"dependencies": {"react": "19.0.0", "xlsx": "0.18.5"}}')
    assert deps == ["frontend/package.json: depends on xlsx: the panel offers no export of any kind"]


# 13b. only the named backend modules hand out a file (decision 56) ----------------------------------------------


def test_only_the_named_backend_modules_hand_out_a_file():
    violations: list[str] = []
    scanned = set()
    for path in s.network_scan_files():  # every backend module but the tests
        rel = str(path.relative_to(s.BACKEND_ROOT))
        scanned.add(rel)
        violations += s.scan_backend_exports(_read(path), rel)
    assert violations == []
    assert scanned >= s.FILE_ANSWERS | s.TABLE_WRITERS  # no stale name in the lists


def test_proof_backend_export_guard_catches_bad_example():
    bad = """import csv
from openpyxl import Workbook
response = HttpResponse(rows, content_type="text/csv")
response["Content-Disposition"] = "attachment"
return FileResponse(handle, as_attachment=True)
"""
    found = s.scan_backend_exports(bad, "finance/views.py")
    assert [line.split(":")[1] for line in found] == ["1", "2", "3", "4", "5"]
    assert s.scan_backend_exports(bad, "exports/views.py") == []


# 12b. the probe connects only to the checked target, verified, with no credential (decision 18) -----------------


def test_the_probe_connects_only_to_a_checked_target_with_no_credential():
    assert s.scan_probe_targets(_read(s.BACKEND_ROOT / s.PROBES_PATH)) == []


def test_proof_probe_target_guard_catches_bad_example():
    bad = """
import socket, ssl, http.client
def _open(ip, host):
    return socket.create_connection((ip, 443))
def probe(address, domain):
    sock = _open(address, domain)
    socket.getaddrinfo(domain, 443)
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    http.client.HTTPSConnection(domain)
    headers = "Authorization: Bearer x"
    target(address, domain)
"""
    found = s.scan_probe_targets(bad, rel="x.py")
    lines = sorted({int(line.split(":")[1]) for line in found})
    assert lines == [5, 7, 9, 10, 11, 12]


# 14. the features signer (decision 36): SIGN_KEK is read in exactly one module, and the Ed25519 API for features files
# is imported by features.signer only (remote.keys has it for the SSH keys, finance.report_signature to verify the
# monthly report, releases.release_signature to verify the signed release.json)


def _settings_module(path) -> bool:
    return str(path.relative_to(s.BACKEND_ROOT)).startswith("config/settings/")


def test_sign_kek_is_read_in_exactly_one_module():
    readers = {
        str(path.relative_to(s.BACKEND_ROOT))
        for path in s.backend_python_files()
        if not str(path.relative_to(s.BACKEND_ROOT)).startswith("tests/")
        and not _settings_module(path)
        and s.reads_sign_kek(_read(path))
    }
    assert readers in (s.SIGN_KEK_READERS,)


def test_only_the_signer_imports_the_ed25519_api():
    importers = {
        str(path.relative_to(s.BACKEND_ROOT))
        for path in s.backend_python_files()
        if not str(path.relative_to(s.BACKEND_ROOT)).startswith("tests/") and s.imports_ed25519(_read(path))
    }
    assert importers == s.ED25519_IMPORTERS


def test_finance_verifies_monthly_reports_and_never_holds_a_private_key():
    """design/finance.md §2.3: the panel only verifies; a report key's private half never exists in the panel."""
    source = _read(s.BACKEND_ROOT / "finance" / "report_signature.py")
    assert "Ed25519PublicKey" in source and "PrivateKey" not in source and ".sign(" not in source
    for path in s.finance_python_files():
        assert "Ed25519PrivateKey" not in _read(path), path


def test_the_release_signature_module_only_verifies():
    """P10: the panel verifies the signed release.json; the release key's private half is never in the panel."""
    source = _read(s.BACKEND_ROOT / "releases" / "release_signature.py")
    assert "Ed25519PublicKey" in source and "PrivateKey" not in source and ".sign(" not in source


def test_proof_sign_kek_and_ed25519_guards_catch_bad_examples():
    assert s.reads_sign_kek("from django.conf import settings\nx = settings.SIGN_KEK\n")
    assert s.reads_sign_kek("import os\nx = os.environ.get('SIGN_KEK')\n")
    assert not s.reads_sign_kek("x = settings.SSH_KEK\n")
    assert s.imports_ed25519("from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey\n")
    assert s.imports_ed25519("from cryptography.hazmat.primitives.asymmetric import ed25519\n")
    assert s.imports_ed25519("import cryptography.hazmat.primitives.asymmetric.ed25519 as e\n")
    assert not s.imports_ed25519("from cryptography.hazmat.primitives.ciphers.aead import AESGCM\n")


# finance: integers of minor units, and no rate the contract does not carry (design/finance.md §3.3, §9.5) --------


def test_finance_has_no_float():
    files = list(s.finance_python_files())
    assert any(p.name == "models.py" for p in files) and any("migrations" in p.parts for p in files)
    assert [v for path in files for v in s.scan_finance_floats(_read(path), path)] == []


def test_server_cost_history_has_no_float():
    """The server cost history lives in fleet (written by its cost endpoint, PR F3) and feeds finance's cost per month:
    the same rule as finance, on its model, its writer and its migrations."""
    fleet = s.BACKEND_ROOT / "fleet"
    migrations = sorted((fleet / "migrations").glob("000[78]_server_cost_*.py"))
    files = [fleet / "models.py", fleet / "services.py", *migrations]
    assert len(files) == 4 and all(path.is_file() for path in files), files
    assert [v for path in files for v in s.scan_finance_floats(_read(path), path)] == []


def test_finance_writes_no_rate_and_settings_hold_none():
    from django.conf import settings

    files = list(s.finance_python_files())
    assert [v for path in files for v in s.scan_finance_literal_rates(_read(path), path)] == []
    # the one finance setting is the issuing switch (PR F5a, design/finance.md §11.3): a boolean, never a number
    named = [name for name in dir(settings) if re.search(r"COMMISSION|FINANCE|RATE_BP", name)]
    assert named == ["FINANCE_ISSUING_ENABLED"] and type(settings.FINANCE_ISSUING_ENABLED) is bool, named


def test_proof_finance_float_guard_catches_bad_examples():
    bad = (
        "x = 0.5\n"
        "y = float(amount)\n"
        "class M(models.Model):\n"
        "    a = models.FloatField()\n"
        "from django.db.models import FloatField\n"
        "b = FloatField()\n"
    )
    lines = sorted(int(v.split(":")[1]) for v in s.scan_finance_floats(bad, Path("finance/bad.py")))
    assert lines == [1, 2, 4, 6], lines
    assert s.scan_finance_floats("x = 5\ny = Decimal(amount)\nz = int(v)\n", Path("finance/ok.py")) == []


def test_proof_finance_rate_guard_catches_bad_examples():
    bad = (
        "rate_bp = 500\n"  # 1
        "DEFAULT_COMMISSION_RATE: int = 250\n"  # 2
        "rate_bp = models.PositiveIntegerField(default=500, null=True)\n"  # 3
        "fields = [('rate_bp', models.PositiveIntegerField(default=500))]\n"  # 4
        "CommissionTerms.objects.create(rate_bp=500)\n"  # 5
        "terms = {'rate_bp': 500}\n"  # 6
        "rate = data.get('rate_bp', 500)\n"  # 7
        "rate = terms.rate_bp or 500\n"  # 8
        "rate = 500 if terms.rate_bp is None else terms.rate_bp\n"  # 9
        "minimum_minor = 100000\n"  # 10
        "tiers = [{'from_minor': 0, 'rate_bp': 300}]\n"  # 11
        "rate = getattr(terms, 'rate_bp', 500)\n"  # 12
        "per_order_minor = 2000\n"  # 13
    )
    lines = sorted({int(v.split(":")[1]) for v in s.scan_finance_literal_rates(bad, Path("finance/bad.py"))})
    assert lines == list(range(1, 14)), lines
    ok = (
        "MAX_BASIS_POINTS = 10_000\n"
        "rate_bp = WholeNumber(min_value=0, max_value=MAX_BASIS_POINTS, required=False, allow_null=True)\n"
        "version = models.PositiveIntegerField(default=1)\n"
        "MAX_TIERS = 10\n"
        "c = models.CheckConstraint(condition=Q(rate_bp__lte=MAX_BASIS_POINTS) | Q(cap_minor__gte=0), name='n')\n"
        "q = models.Q(('minimum_minor__gte', 0), ('rate_bp__lte', 10000), _connector='OR')\n"
        "rate = terms.rate_bp\n"
        "if terms.rate_bp is None:\n    pass\n"
    )
    assert s.scan_finance_literal_rates(ok, Path("finance/ok.py")) == []


# 16. the Contabo client can only read (decision 49) -----------------------------------------------------------------


def test_the_contabo_client_can_only_read():
    from monitoring import contabo

    assert s.scan_contabo_client(_read(s.BACKEND_ROOT / "monitoring" / "contabo.py")) == []
    assert {contabo.API_HOST, contabo.AUTH_HOST} <= {"api.contabo.com", "auth.contabo.com"}
    assert contabo.TOKEN_PATH.endswith("/openid-connect/token")
    assert {pattern.pattern for pattern in contabo.READ_PATHS} == s.CONTABO_READ_PATHS


def test_proof_contabo_guard_catches_bad_example():
    violations = s.scan_contabo_client(_read(FIX / "bad_contabo_client.py.txt"))
    assert {int(v.split(":")[0]) for v in violations} == {6, 7, 8, 9, 10, 11}, violations


# 17. only the uat -> live transition writes a live stage ------------------------------------------------------------


def test_only_the_go_live_transition_writes_a_live_client():
    violations: list[str] = []
    for path in s.app_python_files():
        violations += s.scan_live_writes(_read(path), path.relative_to(s.BACKEND_ROOT).as_posix())
    assert violations == []


def test_proof_live_write_guard_catches_bad_examples():
    bad = "\n".join(
        [
            "client.stage = Client.Stage.LIVE",
            "client.stage = wanted",
            "row.stage = 'live'",
            "client.went_live_at = now",
            "Client.objects.filter(pk=1).update(stage=Client.Stage.LIVE)",
            "Client.objects.create(went_live_at=now)",
            "setattr(client, 'stage', value)",
            "fleet.mark_live(client, offsite_backup_waived=False)",
            "def mark_live(client):\n    client.went_live_at = now",  # the writer's name in another module
        ]
    )
    assert len({v.split(":")[1] for v in s.scan_live_writes(bad, "fleet/views.py")}) == 9
    ok = "Client.objects.filter(stage=Client.Stage.LIVE)\nrow.stage = other\n"
    assert s.scan_live_writes(ok, "fleet/views.py") == []
