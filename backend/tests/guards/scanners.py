"""Static scanners behind the guard tests.

Each scanner takes source text (and a path, for messages and for deciding what kind of module it is) and returns a
list of violations as ``"path:line: message"`` strings. The guard tests run them over the repository and, as a proof,
over the known-bad examples in ``fixtures/``.

Exception markers (a reviewed exception must give a reason of at least 10 characters, on the same line or the line
above):

- ``# guard: unscoped-ok: <reason>``   a view queryset that is not built from ``for_user``
- ``# guard: not-a-secret: <reason>``  an ``==``/``!=`` on a name that looks secret but is not
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
# In the dev container only backend/ is mounted (at /app): the repository scans then cover backend/ alone, and the
# frontend scans skip (CI, which has the whole checkout, makes them mandatory).
REPO_ROOT = BACKEND_ROOT.parent if (BACKEND_ROOT.parent / "docker-compose.dev.yml").is_file() else BACKEND_ROOT
FRONTEND_SRC = REPO_ROOT / "frontend" / "src"
GUARDS_DIR = Path(__file__).resolve().parent
FIXTURES_DIR = GUARDS_DIR / "fixtures"

_SKIP_DIRS = {".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache", "staticfiles", "dist"}


def backend_python_files() -> Iterator[Path]:
    for path in sorted(BACKEND_ROOT.rglob("*.py")):
        parts = set(path.relative_to(BACKEND_ROOT).parts)
        if parts & _SKIP_DIRS or FIXTURES_DIR in path.parents:
            continue
        yield path


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def _marker_reason(lines: list[str], lineno: int, marker: str) -> bool:
    pattern = re.compile(rf"#\s*guard:\s*{re.escape(marker)}:\s*(.{{10,}})")
    return any(0 <= index < len(lines) and pattern.search(lines[index]) for index in (lineno - 1, lineno - 2))


# --- 1. serializers: explicit fields only, no depth, every ModelSerializer is a StrictModelSerializer ------------

_MODEL_SERIALIZER_BASES = {"ModelSerializer", "HyperlinkedModelSerializer"}
_STRICT_DEFINITION = BACKEND_ROOT / "core" / "serializers.py"


def _is_all_fields(value: ast.AST) -> bool:
    if isinstance(value, ast.Constant):
        return value.value == "__all__"
    if isinstance(value, ast.Name):
        return value.id == "ALL_FIELDS"
    return isinstance(value, ast.Attribute) and value.attr == "ALL_FIELDS"


def _target_name(target: ast.AST) -> str | None:
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        return target.attr  # Meta.fields = ... / Serializer.Meta.fields = ...
    return None


def scan_serializer_fields(source: str, path: Path) -> list[str]:
    where = _rel(path)
    violations = []
    for node in ast.walk(ast.parse(source, filename=str(path))):
        if isinstance(node, ast.ClassDef) and path.resolve() != _STRICT_DEFINITION:
            for base in node.bases:
                name = base.attr if isinstance(base, ast.Attribute) else getattr(base, "id", None)
                if name in _MODEL_SERIALIZER_BASES:
                    violations.append(
                        f"{where}:{node.lineno}: {node.name} subclasses {name}; "
                        "use core.serializers.StrictModelSerializer"
                    )
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = {_target_name(target) for target in targets}
            if "fields" in names and node.value is not None and _is_all_fields(node.value):
                violations.append(f"{where}:{node.lineno}: fields = '__all__' (list the fields explicitly)")
            if "exclude" in names:
                violations.append(f"{where}:{node.lineno}: exclude = ... (list the fields explicitly)")
            if "depth" in names and not (isinstance(node.value, ast.Constant) and node.value.value == 0):
                violations.append(f"{where}:{node.lineno}: depth = ... (declare nested StrictModelSerializers)")
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "setattr"
            and len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant)
            and node.args[1].value in {"fields", "exclude", "depth"}
        ):
            violations.append(f"{where}:{node.lineno}: setattr(..., {node.args[1].value!r}, ...) on a serializer Meta")
    return violations


# --- 2. views: querysets only from Model.objects.for_user(user) ---------------------------------------------------

_VIEW_FILE_NAMES = {"views.py", "viewsets.py", "api.py"}
_VIEW_DIR_NAMES = {"views", "api"}


def is_view_module(path: Path) -> bool:
    return path.name in _VIEW_FILE_NAMES or bool(set(path.parent.parts[-1:]) & _VIEW_DIR_NAMES)


def scan_view_querysets(source: str, path: Path) -> list[str]:
    if not is_view_module(path):
        return []
    lines = source.splitlines()
    violations = []
    tree = ast.parse(source, filename=str(path))
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        problem = None
        if node.attr in {"_default_manager", "_base_manager"}:
            problem = f"{node.attr} bypasses for_user()"
        elif node.attr == "objects":
            parent = parents.get(node)
            used = parent.attr if isinstance(parent, ast.Attribute) and parent.value is node else None
            if used != "for_user":
                problem = f"Model.objects.{used or ''}... in a view; build it from Model.objects.for_user(request.user)"
        if problem and not _marker_reason(lines, node.lineno, "unscoped-ok"):
            violations.append(f"{_rel(path)}:{node.lineno}: {problem}")
    return violations


# --- 3. no == / != on secrets; no shell=True ----------------------------------------------------------------------

SENSITIVE_WORDS = {
    "token",
    "secret",
    "signature",
    "sig",
    "password",
    "passwd",
    "pwd",
    "hmac",
    "digest",
    "totp",
    "otp",
    "apikey",
    "nonce",
    "pepper",
    "csrf",
    "credential",
    "credentials",
    "kek",
    "dek",
    "mac",
    "hexdigest",
    "code",
    "recoverycode",
    "auth",
    "authorization",
}


# Whole identifiers that look secret-like by word but are not secrets (HTTP and process status codes).
NON_SECRET_NAMES = {"status_code", "exit_code", "return_code", "returncode", "http_status"}

# Header / mapping keys that carry a credential: request.headers.get("X-Hub-Signature-256"), META["HTTP_AUTHORIZATION"]
_SENSITIVE_KEY_PARTS = ("signature", "token", "secret", "auth", "password", "otp", "hmac", "csrf", "api-key", "api_key")


def _identifier_words(node: ast.AST) -> set[str]:
    names: list[str] = []
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            names.append(sub.id)
        elif isinstance(sub, ast.Attribute):
            names.append(sub.attr)
    words: set[str] = set()
    for name in names:
        if name.lower() in NON_SECRET_NAMES:
            continue
        snake = re.sub(r"([a-z])([A-Z])", r"\1_\2", name).lower()
        words.update(part for part in re.split(r"[^a-z0-9]+", snake) if part)
        words.add(name.lower().replace("_", ""))
    return words


def _sensitive_keys(node: ast.AST) -> set[str]:
    """String keys read from a mapping inside ``node`` (``x.get("...")``, ``x["..."]``) that name a credential."""
    keys: list[str] = []
    for sub in ast.walk(node):
        if (
            isinstance(sub, ast.Call)
            and isinstance(sub.func, ast.Attribute)
            and sub.func.attr == "get"
            and sub.args
            and isinstance(sub.args[0], ast.Constant)
            and isinstance(sub.args[0].value, str)
        ):
            keys.append(sub.args[0].value)
        elif (
            isinstance(sub, ast.Subscript) and isinstance(sub.slice, ast.Constant) and isinstance(sub.slice.value, str)
        ):
            keys.append(sub.slice.value)
    return {f"key {key!r}" for key in keys if any(part in key.lower() for part in _SENSITIVE_KEY_PARTS)}


def _is_harmless_operand(node: ast.AST) -> bool:
    """None, numbers, booleans and empty literals reveal nothing through timing. String literals are NOT harmless:
    comparing a secret with a hardcoded string is exactly what the guard is for."""
    if isinstance(node, ast.Constant):
        return node.value is None or isinstance(node.value, (bool, int, float))
    return isinstance(node, (ast.List, ast.Tuple, ast.Set, ast.Dict)) and not (
        getattr(node, "elts", None) or getattr(node, "keys", None)
    )


def _is_process_function(name: str) -> bool:
    return name in {"system", "popen"} or name.startswith(("exec", "spawn"))


def scan_secret_comparisons(source: str, path: Path) -> list[str]:
    lines = source.splitlines()
    violations = []
    tree = ast.parse(source, filename=str(path))
    # every name bound to the os module: "os" itself and "import os as o"
    os_names = {"os"} | {
        alias.asname
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
        if alias.name == "os" and alias.asname
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "os":
            for alias in node.names:
                if _is_process_function(alias.name):
                    violations.append(f"{_rel(path)}:{node.lineno}: from os import {alias.name}; forbidden")
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in os_names
            and _is_process_function(node.func.attr)
        ):
            violations.append(f"{_rel(path)}:{node.lineno}: os.{node.func.attr}() runs a process; forbidden")
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
            and len(node.args) >= 2
            and isinstance(node.args[0], ast.Name)
            and node.args[0].id in os_names
            and isinstance(node.args[1], ast.Constant)
            and isinstance(node.args[1].value, str)
            and _is_process_function(node.args[1].value)
        ):
            violations.append(f"{_rel(path)}:{node.lineno}: getattr(os, {node.args[1].value!r}); forbidden")
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg == "shell" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True:
                    violations.append(f"{_rel(path)}:{node.lineno}: shell=True is forbidden")
        if not isinstance(node, ast.Compare):
            continue
        operands = [node.left, *node.comparators]
        for index, op in enumerate(node.ops):
            if not isinstance(op, (ast.Eq, ast.NotEq)):
                continue
            pair = operands[index], operands[index + 1]
            if any(_is_harmless_operand(side) for side in pair):
                continue
            # len(token) == 32 compares a length, not the secret
            sides = [
                side
                for side in pair
                if not (isinstance(side, ast.Call) and isinstance(side.func, ast.Name) and side.func.id == "len")
            ]
            words = set().union(set(), *(_identifier_words(side) for side in sides))
            hits = sorted((words & SENSITIVE_WORDS) | set().union(set(), *(_sensitive_keys(side) for side in sides)))
            if hits and not _marker_reason(lines, node.lineno, "not-a-secret"):
                violations.append(
                    f"{_rel(path)}:{node.lineno}: '{'==' if isinstance(op, ast.Eq) else '!='}' on a secret-like value "
                    f"({', '.join(hits)}); use core.security.constant_time_equals"
                )
    return violations


# --- 3b. Celery: no pickle in code (docstrings and comments may mention it) ------------------------------------


def scan_pickle(source: str, path: Path) -> list[str]:
    tree = ast.parse(source, filename=str(path))
    docstrings = {
        id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
    }
    violations = []
    for node in ast.walk(tree):
        hit = (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and "pickle" in node.value.lower()
            and id(node) not in docstrings
        ) or (
            (
                isinstance(node, (ast.Import, ast.ImportFrom))
                and any("pickle" in (alias.name or "") for alias in node.names)
            )
            or (isinstance(node, ast.ImportFrom) and "pickle" in (node.module or ""))
        )
        if hit:
            violations.append(f"{_rel(path)}:{node.lineno}: pickle is forbidden (Celery and caches use JSON)")
    return violations


# --- 4. app boundaries: another app only through <app>.services / <app>.models ------------------------------------

APPS = {"accounts", "rbac", "audit", "vault"}  # core is the base layer and may be imported freely
_ALLOWED_SUBMODULES = {"services", "models"}


def _owning_app(path: Path) -> str | None:
    try:
        first = path.relative_to(BACKEND_ROOT).parts[0]
    except ValueError:
        return None
    return first if first in APPS | {"core"} else None


def scan_app_boundaries(source: str, path: Path, owner: str | None = None) -> list[str]:
    owner = owner if owner is not None else _owning_app(path)
    if owner is None:
        return []
    violations = []
    for node in ast.walk(ast.parse(source, filename=str(path))):
        modules: list[str] = []
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules = [node.module]
            if node.module in APPS:
                modules = [f"{node.module}.{alias.name}" for alias in node.names]
        for module in modules:
            parts = module.split(".")
            if parts[0] not in APPS or parts[0] == owner:
                continue
            if len(parts) < 2 or parts[1] not in _ALLOWED_SUBMODULES:
                violations.append(
                    f"{_rel(path)}:{node.lineno}: {owner} imports {module}; "
                    f"use {parts[0]}.services or {parts[0]}.models"
                )
    return violations


# --- 5. CORS: closed by having none -------------------------------------------------------------------------------

_CORS_PATTERNS = [
    re.compile(r"corsheaders", re.IGNORECASE),
    re.compile(r"django-cors-headers", re.IGNORECASE),
    re.compile(r"access-control-allow-origin", re.IGNORECASE),
    re.compile(r"CORS_(ALLOWED|ALLOW|ORIGIN)", re.IGNORECASE),
]


def scan_cors(text: str, path: Path) -> list[str]:
    violations = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for pattern in _CORS_PATTERNS:
            if pattern.search(line):
                violations.append(f"{_rel(path)}:{lineno}: CORS is not allowed ({pattern.pattern})")
    return violations


# --- 6. frontend: no tokens in browser storage, no bearer headers -------------------------------------------------

_BROWSER_STORAGE_PATTERNS = [
    (re.compile(r"\blocalStorage\b"), "localStorage"),
    (re.compile(r"\bsessionStorage\b"), "sessionStorage"),
    (re.compile(r"\bindexedDB\b"), "indexedDB"),
    (re.compile(r"""["']Authorization["']"""), "an Authorization header (sessions are cookies)"),
    (re.compile(r"\bBearer\s"), "a bearer token"),
]


def scan_browser_storage(text: str, path: Path) -> list[str]:
    violations = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for pattern, what in _BROWSER_STORAGE_PATTERNS:
            if pattern.search(line):
                violations.append(f"{_rel(path)}:{lineno}: {what} is forbidden in the frontend")
    return violations
