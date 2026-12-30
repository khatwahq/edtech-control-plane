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


# --- 2. querysets: only from Model.objects.for_user(user, permission) -----------------------------------------------
#
# Scans every module of every project app (views, viewsets, serializers, mixins, permissions, services, tasks, host
# commands, …; not migrations, not tests). Flags, unless the line (or the line above) carries a reviewed exception
# ``# guard: unscoped-ok: <reason>``:
#
# - ``Model.objects.<x>`` other than ``Model.objects.for_user(...)`` (``create``/``bulk_create`` read nothing and pass),
#   and ``_default_manager``/``_base_manager``;
# - ``get_object_or_404`` / ``get_list_or_404`` whose first argument is not built from ``for_user``;
# - related managers: a queryset method called on an attribute (``obj.notes.all()``, ``user.grants.filter(...)``,
#   ``x.note_set...``), which reads related rows without any scope;
# - ``prefetch_related(...)`` unless every lookup is ``Prefetch(..., queryset=<built from for_user>)``;
# - a related serializer field (``PrimaryKeyRelatedField(queryset=...)`` …) whose ``queryset`` is not built from
#   ``for_user`` (a class-level queryset cannot know the user, so in practice: take an id and resolve it in the view).

_APP_SKIP_PARTS = {"migrations", "tests"}

# Queryset methods that are queryset vocabulary whatever their arguments.
_QS_ALWAYS = {
    "select_related",
    "prefetch_related",
    "annotate",
    "aggregate",
    "order_by",
    "only",
    "defer",
    "select_for_update",
    "update_or_create",
    "get_or_create",
    "bulk_create",
    "in_bulk",
}
# Methods that take no positional argument on a queryset (dict.values(), list.count(x), d.get(k) … take one or none,
# so they are told apart by their arguments below).
_QS_NO_ARGS = {"all", "none", "exists", "count", "first", "last", "iterator", "distinct", "delete"}
_QS_KWARGS = {"filter", "exclude", "get", "create", "update"}
_QS_WITH_ARGS = {"values", "values_list"}
_RELATED_FIELDS = {
    "PrimaryKeyRelatedField",
    "SlugRelatedField",
    "HyperlinkedRelatedField",
    "HyperlinkedIdentityField",
    "RelatedField",
    "ManyRelatedField",
}


def app_python_files() -> Iterator[Path]:
    """Every module of every project app (core included), without migrations and tests."""
    for path in backend_python_files():
        parts = path.relative_to(BACKEND_ROOT).parts
        if parts[0] in APPS | {"core"} and not set(parts) & _APP_SKIP_PARTS:
            yield path


def _chain_has_for_user(node: ast.AST) -> bool:
    return any(
        isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "for_user"
        for sub in ast.walk(node)
    )


def _func_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return None


def _is_q(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and _func_name(node) == "Q"


def _related_manager_call(call: ast.Call) -> str | None:
    """``<expr>.<relation>.<queryset method>(...)`` with no for_user in the chain: the name of the method, or None."""
    func = call.func
    if not isinstance(func, ast.Attribute) or not isinstance(func.value, ast.Attribute):
        return None
    relation = func.value.attr
    if relation in {"objects", "_default_manager", "_base_manager"} or _chain_has_for_user(func.value):
        return None
    method = func.attr
    positional = call.args
    if relation.endswith("_set"):
        return None  # flagged once, as an attribute
    if method in _QS_ALWAYS:
        return method
    if method in _QS_NO_ARGS and not positional:
        return method
    if method in _QS_KWARGS and (call.keywords or positional) and all(_is_q(arg) for arg in positional):
        return method
    if method in _QS_WITH_ARGS and positional:
        return method
    return None


def _prefetch_is_scoped(call: ast.Call) -> bool:
    for arg in call.args:
        if not (isinstance(arg, ast.Call) and _func_name(arg) == "Prefetch"):
            return False
        queryset = next((kw.value for kw in arg.keywords if kw.arg == "queryset"), None)
        if queryset is None and len(arg.args) > 1:
            queryset = arg.args[1]
        if queryset is None or not _chain_has_for_user(queryset):
            return False
    return bool(call.args)


def scan_querysets(source: str, path: Path) -> list[str]:
    lines = source.splitlines()
    violations = []
    tree = ast.parse(source, filename=str(path))
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent

    def flag(node: ast.AST, problem: str) -> None:
        if not _marker_reason(lines, node.lineno, "unscoped-ok"):
            violations.append(f"{_rel(path)}:{node.lineno}: {problem}")

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            if node.attr in {"_default_manager", "_base_manager"}:
                flag(node, f"{node.attr} bypasses for_user()")
            elif node.attr == "objects":
                parent = parents.get(node)
                used = parent.attr if isinstance(parent, ast.Attribute) and parent.value is node else None
                if used not in {"for_user", "create", "bulk_create"}:  # creating a row reads nothing
                    flag(
                        node, f"Model.objects.{used or ''}... ; build it from Model.objects.for_user(user, permission)"
                    )
            elif node.attr.endswith("_set") and node.attr != "_set":
                flag(node, f"related manager {node.attr} reads related rows without a scope")
        if not isinstance(node, ast.Call):
            continue
        name = _func_name(node)
        if name in {"cursor", "raw", "RawSQL", "extra", "QuerySet", "ScopedQuerySet"}:
            flag(node, f"{name}() bypasses for_user()")
        elif name in {"get_object_or_404", "get_list_or_404"}:
            if not node.args or not _chain_has_for_user(node.args[0]):
                flag(node, f"{name}() without a for_user() queryset")
        elif name == "prefetch_related" and not _prefetch_is_scoped(node):
            flag(node, "prefetch_related() loads related rows unscoped; use Prefetch(queryset=X.objects.for_user(...))")
        elif name in _RELATED_FIELDS:
            queryset = next((kw.value for kw in node.keywords if kw.arg == "queryset"), None)
            if queryset is not None and not _chain_has_for_user(queryset):
                flag(node, f"{name}(queryset=...) is not scoped to the user; take an id and resolve it with for_user")
        method = _related_manager_call(node)
        if method is not None and name != "prefetch_related":
            flag(node, f"related manager .{method}() reads related rows without a scope")
    return violations


# --- 2b. permission keys: every key used in code is in the catalog --------------------------------------------------
#
# Key positions: the second argument of for_user(); every string argument of require(), require_any(),
# has_permission(), scope_of() and _require(); the string values assigned to scope_permissions, read_permissions,
# write_permissions and *_READERS. A literal there that is not a catalog key fails. Non-literal arguments (a variable)
# are not checked here; at run time for_user() refuses a key its model does not declare, and every rbac function
# refuses an unknown key.

_KEY_FUNCTIONS = {"require", "require_any", "has_permission", "scope_of", "_require"}
_KEY_ASSIGN_NAMES = {"scope_permissions", "read_permissions", "write_permissions"}
_KEY_SHAPE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")


def _string_constants(node: ast.AST) -> list[ast.Constant]:
    return [sub for sub in ast.walk(node) if isinstance(sub, ast.Constant) and isinstance(sub.value, str)]


def _docstring_ids(tree: ast.AST) -> set[int]:
    return {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
    }


def scan_permission_keys(source: str, path: Path, known: set[str]) -> tuple[set[str], list[str]]:
    """Returns (catalog keys this module uses, violations for unknown keys in key positions)."""
    tree = ast.parse(source, filename=str(path))
    docstrings = _docstring_ids(tree)
    used = {c.value for c in _string_constants(tree) if id(c) not in docstrings and c.value in known}
    positions: list[ast.Constant] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _func_name(node)
            for kw in node.keywords:
                if (
                    (name == "for_user" and kw.arg == "permission")
                    or (name in _KEY_FUNCTIONS and kw.arg == "key")
                    or name == "require_any"
                ):
                    positions += _string_constants(kw.value)
            if name == "for_user" and len(node.args) >= 2:
                positions += _string_constants(node.args[1])
            elif name in _KEY_FUNCTIONS:
                for arg in node.args:
                    positions += [c for c in _string_constants(arg) if _KEY_SHAPE.match(c.value)]
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = {_target_name(t) or "" for t in targets}
            if node.value is not None and (names & _KEY_ASSIGN_NAMES or any(n.endswith("_READERS") for n in names)):
                positions += [c for c in _string_constants(node.value) if _KEY_SHAPE.match(c.value)]
    violations = [
        f"{_rel(path)}:{c.lineno}: permission {c.value!r} is not in the catalog"
        for c in positions
        if c.value not in known
    ]
    return used, violations


def catalog_usage_violations(registered: dict[str, str], used: set[str]) -> list[str]:
    """``registered`` maps every project key to its reserved reason ("" when not reserved)."""
    violations = []
    for key, reserved in sorted(registered.items()):
        if not reserved and key not in used:
            violations.append(f"catalog key {key!r} is used by no code and not reserved (give a reason or remove it)")
        if reserved and key in used:
            violations.append(f"catalog key {key!r} is used now: drop its reserved reason")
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

APPS = {
    "selfupdate",
    "accounts",
    "rbac",
    "audit",
    "vault",
    "fleet",
    "releases",
    "notifications",
    "monitoring",
    "remote",
    "features",
    "deployments",
    "crm",
    "finance",
    "expenses",
    "onboarding",
    "envbackup",
    "aireviewer",
    "cloudflare",
    "exports",
    "clientlist",
    "reports",
    "catalogs",
    "learning",
    "video",
}  # core is the base layer and may be imported freely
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


# --- base images: every image is pinned by digest ---------------------------------------------------------------------
#
# A Dockerfile ``FROM`` and a compose/workflow ``image:`` must name ``<image>:<tag>@sha256:<64 hex>``: the digest is
# what is pulled, the tag is for people (docs/DEVELOPMENT.md, "Image digests"). ``FROM <earlier stage>`` and
# ``FROM scratch`` need none. A line-based heuristic: an image named through a build argument or a variable fails, on
# purpose.

_PINNED_IMAGE = re.compile(r"^[a-z0-9][a-z0-9._/-]*(?::[0-9]+)?(?:/[a-z0-9._-]+)*:[A-Za-z0-9._-]+@sha256:[0-9a-f]{64}$")
_FROM_LINE = re.compile(r"^\s*FROM\s+(?P<rest>.+?)\s*$", re.IGNORECASE)
_IMAGE_KEY = re.compile(r"(?<![\w-])[\"']?image[\"']?:\s*[\"']?(?P<ref>[^\"'\s#,}]+)")  # block and flow style


def image_pin_files() -> list[Path]:
    """Every Dockerfile, compose file and workflow of the repository (``node_modules`` and ``.git`` excluded)."""
    patterns = ("**/Dockerfile", "**/Dockerfile.*", "**/*.Dockerfile")
    patterns += tuple(f"**/{name}.{ext}" for name in ("docker-compose*", "compose*") for ext in ("yml", "yaml"))
    found = {path for pattern in patterns for path in REPO_ROOT.glob(pattern)}
    for ext in ("yml", "yaml"):
        found |= set((REPO_ROOT / ".github" / "workflows").glob(f"*.{ext}"))
    skip = {"node_modules", ".git", "dist", "fixtures"}
    return sorted(path for path in found if path.is_file() and not skip & set(path.relative_to(REPO_ROOT).parts))


def scan_image_pins(text: str, path: Path) -> list[str]:
    violations: list[str] = []
    stages: set[str] = set()
    for lineno, line in enumerate(text.splitlines(), start=1):
        refs: list[str] = []
        if match := _FROM_LINE.match(line):
            words = [word for word in match["rest"].split() if not word.startswith("--")]
            if len(words) >= 3 and words[1].lower() == "as":
                stages.add(words[2].lower())
            ref = words[0] if words else ""
            if ref.lower() not in stages and ref != "scratch":
                refs.append(ref)
        else:
            refs = [found["ref"] for found in _IMAGE_KEY.finditer(line)]
        for ref in refs:
            if not _PINNED_IMAGE.match(ref):
                violations.append(
                    f"{_rel(path)}:{lineno}: image {ref!r} is not pinned as <image>:<tag>@sha256:<digest>"
                )
    return violations


# --- build contexts: no env file can enter a production image ------------------------------------------------------
#
# The .dockerignore of every production image's build context must exclude env files at ANY depth (``**/.env`` and
# ``**/.env.*``; a root-only ``.env`` lets ``src/.env`` through), or be allowlist-only: a ``*`` line, with no ``!``
# re-include that names an env file (deploy/edge/.dockerignore).

PRODUCTION_DOCKERIGNORES = ("backend/.dockerignore", "frontend/.dockerignore", "deploy/edge/.dockerignore")


def scan_dockerignore_env(text: str, path: Path) -> list[str]:
    lines = [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]
    reincluded_env = [line for line in lines if line.startswith("!") and ".env" in line]
    if reincluded_env:
        return [f"{_rel(path)}: re-includes an env file ({reincluded_env[0]!r})"]
    if "*" in lines:
        return []  # allowlist-only context
    return [
        f"{_rel(path)}: does not exclude {pattern!r} (env files at any depth must stay out of the image)"
        for pattern in ("**/.env", "**/.env.*")
        if pattern not in lines
    ]


# --- credential writers: the account row is locked and its status checked before any credential write -----------------
#
# A heuristic over the modules that write credentials (docs/DEVELOPMENT.md, "Credential writers"): in every function,
# a call to a gate (``locked_account`` or a function built on it) must come, in source order, before the first
# credential write. Its gaps are documented there.

CREDENTIAL_MODULES = ("accounts/services.py", "rbac/staff.py")
CREDENTIAL_GATE_MODULES = ("rbac/services.py",)
CREDENTIAL_MODELS = {"RecoveryCode", "AccountLink"}
CREDENTIAL_FIELDS = {
    "password",
    "totp_key_version",
    "totp_nonce",
    "totp_ciphertext",
    "totp_fingerprint",
    "totp_confirmed_at",
    "pending_totp_key_version",
    "pending_totp_nonce",
    "pending_totp_ciphertext",
}
_WRITE_METHODS = {"create", "bulk_create", "update", "delete", "get_or_create", "update_or_create"}
CREDENTIAL_GATES = {"locked_account", "lock_actor", "lock_owner_action"}
# Spend only: they consume what a link or a code already allows (an attempt, a claim) and never issue one.
CREDENTIAL_SPENDERS = {"_reserve_attempt", "_claim_link", "use_recovery_code"}
# Primitives: they write for a caller that already holds the account row; their calls count as writes in the caller.
CREDENTIAL_PRIMITIVES = {
    "create_link",
    "generate_recovery_codes",
    "_delete_recovery_codes",
    "_burn_links",
    "_revoke_and_clear",
    "_clear_totp",
    "close_account",
    "reset_invitation",
    "reopen_account",
}


def _chain_names(node: ast.AST) -> set[str]:
    return {sub.id for sub in ast.walk(node) if isinstance(sub, ast.Name)}


def _is_credential_write(call: ast.Call) -> bool:
    name = _func_name(call)
    if name in CREDENTIAL_PRIMITIVES:
        return True
    if not isinstance(call.func, ast.Attribute):
        return False
    if name in _WRITE_METHODS and _chain_names(call.func.value) & CREDENTIAL_MODELS:
        return True
    if name == "update" and any(keyword.arg in CREDENTIAL_FIELDS for keyword in call.keywords):
        return True
    if name == "save":
        for keyword in call.keywords:
            if keyword.arg == "update_fields" and isinstance(keyword.value, (ast.List, ast.Tuple, ast.Set)):
                fields = {e.value for e in keyword.value.elts if isinstance(e, ast.Constant)}
                if fields & CREDENTIAL_FIELDS:
                    return True
    return False


def _calls(function: ast.AST) -> list[ast.Call]:
    return sorted(
        (node for node in ast.walk(function) if isinstance(node, ast.Call)),
        key=lambda node: (node.lineno, node.col_offset),
    )


def _functions(tree: ast.AST) -> list[ast.FunctionDef]:
    return [node for node in tree.body if isinstance(node, ast.FunctionDef)]


def credential_gates(sources: dict[str, str]) -> set[str]:
    """``CREDENTIAL_GATES`` plus every function of these modules that writes nothing and calls a gate (a helper that
    only locks and checks, such as ``rbac.staff._begin``), to a fixed point."""
    functions = [f for source in sources.values() for f in _functions(ast.parse(source))]
    gates = set(CREDENTIAL_GATES)
    changed = True
    while changed:
        changed = False
        for function in functions:
            calls = _calls(function)
            if function.name in gates or any(_is_credential_write(call) for call in calls):
                continue
            if any(_func_name(call) in gates for call in calls):
                gates.add(function.name)
                changed = True
    return gates


def scan_credential_writers(source: str, path: Path, gates: set[str]) -> list[str]:
    violations: list[str] = []
    for function in _functions(ast.parse(source)):
        if function.name in CREDENTIAL_SPENDERS | CREDENTIAL_PRIMITIVES:
            continue
        calls = _calls(function)
        writes = [call for call in calls if _is_credential_write(call)]
        if not writes:
            continue
        first_gate = next((call for call in calls if _func_name(call) in gates), None)
        first_write = writes[0]
        if first_gate is None or (first_gate.lineno, first_gate.col_offset) > (
            first_write.lineno,
            first_write.col_offset,
        ):
            violations.append(
                f"{_rel(path)}:{first_write.lineno}: {function.name}() writes credential state "
                f"({_func_name(first_write)}) before calling locked_account()"
            )
    return violations


def scan_primitive_calls(source: str, path: Path) -> list[str]:
    """Outside the credential modules no app module calls a primitive: it would write without the account row."""
    return [
        f"{_rel(path)}:{call.lineno}: {_func_name(call)}() is a credential primitive; call it only from "
        f"{' or '.join(CREDENTIAL_MODULES)} after locked_account()"
        for call in _calls(ast.parse(source))
        if _func_name(call) in CREDENTIAL_PRIMITIVES
    ]


# --- 10. the audit log: written only by audit.record, never changed or deleted by the application ------------------
#
# Outside audit/: no module names the audit models or their tables (other apps call audit.services.record).
# Inside audit/: a write (save, create, update, delete, bulk_*, raw SQL on the tables, a model constructor) happens only
# in audit/services.py's ``_append``, the one writer; ``AuditEvent.save()``/``delete()`` and the queryset refuse the
# rest at run time and the database triggers refuse UPDATE, DELETE and TRUNCATE.

_AUDIT_MODELS = {"AuditEvent", "AuditChainHead"}
_AUDIT_TABLES = re.compile(r"audit_audit(event|chainhead)", re.IGNORECASE)
_AUDIT_WRITES = {
    "save",
    "create",
    "get_or_create",
    "update_or_create",
    "update",
    "delete",
    "bulk_create",
    "bulk_update",
    "_raw_delete",
    "_do_update",
    "_do_insert",
}
_AUDIT_WRITER = ("audit/services.py", "_append")


def _names_in(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)} | {
        n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)
    }


def scan_audit_writers(source: str, path: Path, owner: str | None = None) -> list[str]:
    owner = owner if owner is not None else _owning_app(path)
    if owner is None:
        return []
    tree = ast.parse(source, filename=str(path))
    where = _rel(path)
    violations = []
    if owner != "audit":
        for node in ast.walk(tree):
            if isinstance(node, ast.Name | ast.Attribute | ast.alias):
                name = getattr(node, "id", None) or getattr(node, "attr", None) or getattr(node, "name", "")
                if name.split(".")[-1] in _AUDIT_MODELS:
                    violations.append(f"{where}:{node.lineno}: {owner} names {name}; record with audit.services.record")
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and _AUDIT_TABLES.search(node.value):
                violations.append(f"{where}:{node.lineno}: SQL on an audit table outside audit/")
        return violations
    writer_lines: set[int] = set()
    if where.replace("\\", "/").endswith(_AUDIT_WRITER[0]):
        for function in ast.walk(tree):
            if isinstance(function, ast.FunctionDef) and function.name == _AUDIT_WRITER[1]:
                writer_lines = set(range(function.lineno, (function.end_lineno or function.lineno) + 1))
    is_models = where.replace("\\", "/").endswith("audit/models.py")
    for node in ast.walk(tree):
        if getattr(node, "lineno", None) in writer_lines:
            continue
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in _AUDIT_MODELS:
                violations.append(f"{where}:{node.lineno}: builds an audit row outside audit.services._append")
            elif (
                isinstance(func, ast.Attribute)
                and func.attr in _AUDIT_WRITES
                and not is_models
                and _names_in(func.value) & _AUDIT_MODELS
            ):
                violations.append(f"{where}:{node.lineno}: {func.attr}() on an audit model outside the writer")
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and not is_models
            and _AUDIT_TABLES.search(node.value)
            and re.search(r"\b(update|delete|insert|truncate)\b", node.value, re.I)
        ):
            violations.append(f"{where}:{node.lineno}: SQL that writes an audit table")
    return violations


# --- 11. no credentials in models: only accounts holds credential material (hashed or encrypted) --------------------
#
# DECISIONS.md decision 17: the panel never stores a password, private key, API token, SSH key or cloud-provider key.
# A model field whose name suggests one fails, in every app but ``accounts`` (staff credentials, decision 9). Reviewed
# exceptions: an audit row's ``key_id`` (which key of the ring made the hash, not a key), a server's
# ``ssh_host_key_fingerprint`` (public: what ``ssh-keygen -lf`` prints), and a report token's ``key_id`` and
# ``secret_sha256`` (a public id and a one-way hash of a random secret; observability O2).
#
# TWO named model exceptions, by exact (app, model) name; any other model of those apps is still checked field by field:
# ``fleet.ServerCredential`` (decision 25, design/phase-3.md §2.1; phase 3 PR 3e), the per-server SSH keys, encrypted
# with SSH_KEK (the written exception to decisions 17 and 20); and ``features.SigningKey`` (decision 36,
# design/signer.md §3), the panel's features signing key, encrypted with SIGN_KEK in the signer only.

CREDENTIAL_APPS = {"accounts"}
ALLOWED_CREDENTIAL_LIKE_FIELDS = {
    ("audit", "key_id"),
    ("fleet", "ssh_host_key_fingerprint"),
    # observability O2: a report token's public id and the SHA-256 of its random 32-byte secret; the token cannot be
    # rebuilt from them (design/observability.md §11, decision 33)
    ("monitoring", "key_id"),
    ("monitoring", "secret_sha256"),
    # phase 4 PR C1 (docs/design/crm.md §2.6): a prospect's phone, WhatsApp and email, which are personal data, not
    # credentials, encrypted under DATA_KEK like a TOTP seed (vault.services.encrypt): which ring key, the nonce, the
    # ciphertext. Their keyed digests are named *_digest and need no exception.
    *(
        ("crm", f"{contact}_{part}")
        for contact in ("phone", "whatsapp", "email")
        for part in ("key_version", "nonce", "ciphertext")
    ),
}
_CREDENTIAL_NAME = re.compile(
    r"pass|secret|token|private|credential|cert|otp|seed|cookie|pem|nonce|cipher|hmac|apikey|api_key|access_key"
    r"|ssh_key|(^|_)keys?(_|$)",
    re.I,
)


ALLOWED_CREDENTIAL_MODELS = {("fleet", "ServerCredential"), ("features", "SigningKey")}


def credential_like_field(app: str, name: str, model: str = "") -> bool:
    if (app, model) in ALLOWED_CREDENTIAL_MODELS:
        return False
    return (app, name) not in ALLOWED_CREDENTIAL_LIKE_FIELDS and bool(_CREDENTIAL_NAME.search(name))


def scan_credential_fields(source: str, path: Path, app: str | None = None) -> list[str]:
    """Class-body assignments ``name = <something>Field(...)`` (or ForeignKey and friends) in a models module."""
    app = app if app is not None else _owning_app(path)
    if app is None or app in CREDENTIAL_APPS:
        return []
    violations = []
    for node in ast.walk(ast.parse(source, filename=str(path))):
        if not isinstance(node, ast.ClassDef):
            continue
        for statement in node.body:
            targets = (
                statement.targets
                if isinstance(statement, ast.Assign)
                else ([statement.target] if isinstance(statement, ast.AnnAssign) else [])
            )
            value = getattr(statement, "value", None)
            if not isinstance(value, ast.Call):
                continue
            func = value.func
            called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if not (called.endswith("Field") or called in {"ForeignKey", "OneToOneField", "ManyToManyField"}):
                continue
            for target in targets:
                if isinstance(target, ast.Name) and credential_like_field(app, target.id, node.name):
                    violations.append(
                        f"{_rel(path)}:{statement.lineno}: field {node.name}.{target.id} looks like a credential; "
                        "the panel stores none (decision 17)"
                    )
    return violations


# --- 12. network code only in releases.github, notifications.telegram, monitoring.probes, remote.transport, remote.zot,
# releases.mirror
#
# DECISIONS.md decision 18: the modules that talk to a network service are ``releases.github`` (GitHub's API, one
# fixed host), since phase 3 PR 3a ``notifications.telegram`` (Telegram's API, one fixed host; decision 12), and since
# observability O1 ``monitoring.probes`` (the registered client servers: the IP on the record, HTTPS only, no
# redirects, no credentials; ``scan_probe_targets`` below checks how it connects), since phase 3 PR 3e
# ``remote.transport`` (SSH to the registered client servers, the pinned host key only; decision 25), and since the
# registry PR ``remote.zot`` (the login check against Zot's INTERNAL address, a compose service name or loopback;
# an internal service of the deployment, not an outbound destination; decision 34), and since the mirror PR
# ``releases.mirror`` (the worker's GHCR mirror: the GitHub API and the release-asset host for ``release.json``, and,
# through the skopeo it runs, ``ghcr.io`` and its layer host; decision 34, D6; ``MIRROR_OUTBOUND_HOSTS``).
# Any other backend module (``manage.py``, ``config`` and any package added later; tests excluded) importing a network
# client fails. Since decision 52, ``aireviewer.client`` (the AI Speaking Reviewer's admin API, one configured
# HTTPS host) too, and ``remote.vstream`` (the hosted-video service's library API, one fixed host, the ssh-worker
# only) and ``video.usage_client`` (the same host, read only, web's hourly command). Email goes through Django's mail
# backend, which the guard does not see (an indirect import).
# ``urllib.parse`` is pure string work and allowed; ``urllib.request`` is not. import-linter enforces the same for the
# top-level packages (it cannot tell ``urllib.parse`` from ``urllib.request``); this scan covers submodules.

NETWORK_MODULES_ALLOWED = frozenset(
    {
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
    }
)
# The outbound hosts of releases.mirror, exactly (decision 34, D6, with decision 18's GitHub API); a test keeps the
# module's list equal to this one and to DECISIONS.md.
MIRROR_OUTBOUND_HOSTS = frozenset(
    {
        "api.github.com",
        "ghcr.io",
        "pkg-containers.githubusercontent.com",
        "release-assets.githubusercontent.com",
    }
)
_NETWORK_ROOTS = {"socket", "ssl", "http", "urllib3", "requests", "httpx", "aiohttp", "smtplib", "ftplib", "xmlrpc",
                  "telnetlib", "asyncssh", "paramiko", "websocket", "websockets", "pycurl"}  # fmt: skip
_NETWORK_SUBMODULES = {"urllib.request", "urllib.error", "urllib.response", "urllib.robotparser"}


_NETWORK_HOMES = (
    "releases.github, notifications.telegram, monitoring.probes, monitoring.contabo, remote.transport, "
    "remote.zot, releases.mirror, aireviewer.client, cloudflare.api, remote.vstream and "
    "video.usage_client"
)


def _network_module(name: str) -> bool:
    return name.split(".")[0] in _NETWORK_ROOTS or any(
        name == sub or name.startswith(sub + ".") for sub in _NETWORK_SUBMODULES
    )


def network_scan_files() -> Iterator[Path]:
    """Every backend module but the tests: manage.py, config, every app and any package added later."""
    for path in backend_python_files():
        if path.relative_to(BACKEND_ROOT).parts[0] != "tests":
            yield path


def scan_network_imports(source: str, path: Path, rel: str | None = None) -> list[str]:
    rel = rel if rel is not None else str(path.relative_to(BACKEND_ROOT))
    if rel in NETWORK_MODULES_ALLOWED:
        return []
    violations = []
    for node in ast.walk(ast.parse(source, filename=str(path))):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names = [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
        elif isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) in {
            "__import__",
            "import_module",
        }:
            names = [arg.value for arg in node.args[:1] if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]
        for name in names:
            if _network_module(name):
                violations.append(f"{rel}:{node.lineno}: imports {name}; network code lives only in {_NETWORK_HOMES}")
                break
    return violations


# --- 16. the Contabo client (decision 49): reads only ----------------------------------------------------------------

# the only API paths the client may GET: none of them changes anything or returns a secret
CONTABO_READ_PATHS = frozenset({r"/v1/tags", r"/v1/tags/[0-9]{1,19}/assignments", r"/v1/compute/instances"})
_CONTABO_WRITES = re.compile(r"/actions|/secrets|/cancel|/upgrade|/snapshots|/users|/roles|^(PUT|PATCH|DELETE)$")


def scan_contabo_client(source: str) -> list[str]:
    """Every request is a literal GET, but the one POST of ``TOKEN_PATH``; every connection goes to ``API_HOST`` or
    ``AUTH_HOST``; no path or method of a write appears anywhere in the code."""
    tree = ast.parse(source)
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.FunctionDef | ast.ClassDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
    }
    violations: list[str] = []
    posts = 0
    for node in ast.walk(tree):
        text = node.value if isinstance(node, ast.Constant) and id(node) not in docstrings else None
        if isinstance(text, str) and _CONTABO_WRITES.search(text):
            violations.append(f"{node.lineno}: a write's path or method: {text!r}")
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "attr", getattr(node.func, "id", ""))
        first = node.args[0] if node.args else None
        if name in {"HTTPSConnection", "HTTPConnection"}:
            if name == "HTTPConnection" or getattr(first, "id", "") not in {"API_HOST", "AUTH_HOST"}:
                violations.append(f"{node.lineno}: a connection to another host, or without TLS")
        elif name in {"request", "putrequest", "urlopen"}:
            method = first.value if isinstance(first, ast.Constant) else None
            if name == "request" and method == "GET":
                continue
            target = node.args[1] if len(node.args) > 1 else None
            if name == "request" and method == "POST" and getattr(target, "id", "") == "TOKEN_PATH" and not posts:
                posts += 1
                continue
            violations.append(f"{node.lineno}: a request that is not a GET or the token exchange")
    return violations


# --- 13. no data export from the frontend ----------------------------------------------------------------------------
#
# The owner's rule (DECISIONS.md decision 22; DEVELOPMENT.md "Frontend pages"): the panel offers no export
# of any kind. No CSV, Excel or PDF, no download or "copy all" button, no file built in the browser. Client contacts
# are personal data, and the panel is where the company's records stay. Every pattern below is a way to hand data to a
# file or the clipboard.
#
# One exception, by the owner's decision (decision 56, and the Finance buttons he asked for on 2026-12-27): the helper
# that hands the browser a file the SERVER made (``POST /api/exports/``: permission, a fresh code, audited). It takes a
# server answer only, never what a page holds. The recovery codes shown once at authenticator enrolment stay written
# down by hand (PR 2c removed their download). Another entry would need the owner's decision and a written reason.

EXPORT_EXCEPTIONS: dict[str, set[str]] = {
    "frontend/src/lib/exportFile.ts": {"URL.createObjectURL", "a download attribute"},
    # "xlsx" there is the format asked of the API, not the package of that name, which
    # ``scan_frontend_export_dependencies`` refuses for the whole frontend
    **{
        f"frontend/src/features/exports/{name}": {"a CSV, spreadsheet or PDF library"}
        for name in ("ExportButton.tsx", "exportsApi.ts")
    },
    "frontend/src/features/exports/exports.test.tsx": {  # its test, which stands in for the browser's download
        "a CSV, spreadsheet or PDF library",
        "URL.createObjectURL",
        "a download attribute",
    },
}
_EXPORT_LIBRARIES = (
    "papaparse", "xlsx", "exceljs", "sheetjs", "jspdf", "pdfmake", "pdf-lib", "react-csv", "json2csv",
    "file-saver", "csv-stringify", "csv-writer", "export-to-csv", "html2canvas", "html2pdf.js",
    "@react-pdf/renderer", "react-to-print",
)  # fmt: skip
_EXPORT_LIBRARY = "|".join(re.escape(name) for name in _EXPORT_LIBRARIES)
_EXPORT_PATTERNS = [
    (re.compile(r"\bnew\s+Blob\b|\bBlob\s*\("), "a Blob"),
    (re.compile(r"\bcreateObjectURL\b"), "URL.createObjectURL"),
    (
        re.compile(
            r"\.download\s*=|\bdownload\s*=\s*[{\"']|<a\b[^>]*\sdownload(?=[\s/>])|setAttribute\(\s*[\"']download"
        ),
        "a download attribute",
    ),
    (re.compile(r"\bsaveAs\s*\(|\bmsSave(?:OrOpen)?Blob\b|\bshowSaveFilePicker\b"), "a save-file call"),
    (re.compile(r"\.print\s*\("), "window.print (printing a page is an export)"),
    (re.compile(r"\bnavigator\s*\.\s*clipboard\b|execCommand\(\s*[\"']copy"), "a copy-to-clipboard call"),
    (re.compile(r"[\"'`]data:(?:text|application)/"), "a data-URL file"),
    (
        re.compile(r"text/csv|application/vnd\.ms-excel|application/vnd\.openxmlformats|application/pdf"),
        "an export file type",
    ),
    (re.compile(rf"[\"'](?:{_EXPORT_LIBRARY})(?:/[^\"']*)?[\"']"), "a CSV, spreadsheet or PDF library"),
]


def scan_frontend_exports(text: str, path: Path, rel: str | None = None) -> list[str]:
    rel = rel if rel is not None else _rel(path)
    allowed = EXPORT_EXCEPTIONS.get(rel, set())
    violations = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for pattern, what in _EXPORT_PATTERNS:
            if what not in allowed and pattern.search(line):
                violations.append(f"{rel}:{lineno}: {what}: the panel offers no export of any kind")
    return violations


def scan_frontend_export_dependencies(package_json: str, rel: str = "frontend/package.json") -> list[str]:
    import json

    manifest = json.loads(package_json)
    sections = ("dependencies", "devDependencies", "optionalDependencies")
    names = sorted({name for key in sections for name in manifest.get(key, {})})
    found = [name for name in names if name in _EXPORT_LIBRARIES]
    return [f"{rel}: depends on {name}: the panel offers no export of any kind" for name in found]


# --- 12a. which backend modules may hand out a file (decision 56) -------------------------------------------------
#
# A data file leaves the panel through ``exports`` only (its datasets, permissions and audit). Besides it, four named
# downloads that are no data export: the sealed env copy (decision 51), the client's own brand zip, and one receipt of
# an expense or of a payment, the very file a person uploaded.

FILE_ANSWERS = {
    "exports/views.py",
    "envbackup/views.py",
    "onboarding/views.py",
    "expenses/receipt_views.py",
    "finance/payment_receipt_views.py",
    "reports/library_views.py",  # a report as an Excel file: exports' writer, step-up and audit
}
TABLE_WRITERS = {"exports/csvfile.py", "exports/xlsxfile.py", "exports/views.py"}
_FILE_ANSWER = re.compile(r"Content-Disposition|\bFileResponse\b|\bas_attachment\b", re.I)
_TABLE_FILE = re.compile(
    r"^\s*(?:import|from)\s+(?:csv|openpyxl|xlsxwriter|xlwt)\b|text/csv|application/vnd\.(?:ms-excel|openxmlformats)"
)


def scan_backend_exports(text: str, rel: str) -> list[str]:
    violations = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if rel not in FILE_ANSWERS and _FILE_ANSWER.search(line):
            violations.append(f"{rel}:{lineno}: a file answer: data leaves through exports only (decision 56)")
        if rel not in TABLE_WRITERS and _TABLE_FILE.search(line):
            violations.append(f"{rel}:{lineno}: a CSV or spreadsheet: data leaves through exports only (decision 56)")
    return violations


# --- 12b. how monitoring.probes connects (decision 18) ----------------------------------------------------------------
#
# The probe may reach only the IP on a server's record, on port 443, with the name in SNI and the certificate verified,
# and no credential. Statically: no name resolution or URL-level client (``getaddrinfo``, ``gethostbyname``,
# ``urlopen``, ``HTTPConnection``, ``HTTPSConnection``, ``Request``); no TLS setting that weakens verification
# (``CERT_NONE``, ``check_hostname`` assigned, ``_create_unverified_context``); no header that carries a credential
# (``Authorization``, ``Cookie``, ``X-Health-Token``, ``Proxy-Authorization``); and every function that opens a
# connection (``_open``) first calls ``target``, which accepts only a public IP literal and a validated domain.

PROBES_PATH = "monitoring/probes.py"
_PROBE_FORBIDDEN_NAMES = {
    "getaddrinfo",
    "gethostbyname",
    "gethostbyname_ex",
    "urlopen",
    "HTTPConnection",
    "HTTPSConnection",
    "Request",
    "CERT_NONE",
    "_create_unverified_context",
}
_PROBE_FORBIDDEN_HEADERS = re.compile(r"(?i)\b(authorization|cookie|x-health-token|proxy-authorization)\s*:")


def scan_probe_targets(source: str, rel: str = PROBES_PATH) -> list[str]:
    tree = ast.parse(source)
    violations = []
    for node in ast.walk(tree):
        name = node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else None
        if name in _PROBE_FORBIDDEN_NAMES:
            violations.append(f"{rel}:{node.lineno}: {name} is not allowed in the probe")
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Attribute) and target.attr in {"check_hostname", "verify_mode"}
            for target in node.targets
        ):
            violations.append(f"{rel}:{node.lineno}: the probe must not change certificate verification")
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and _PROBE_FORBIDDEN_HEADERS.search(node.value)
        ):
            violations.append(f"{rel}:{node.lineno}: the probe sends no credential header")
        if isinstance(node, ast.FunctionDef) and node.name != "_open":
            calls = [
                call.func.id
                for call in ast.walk(node)
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
            ]
            if "_open" in calls and ("target" not in calls or calls.index("target") > calls.index("_open")):
                violations.append(f"{rel}:{node.lineno}: {node.name} opens a connection without target() first")
    return violations


# --- the features signer (decision 36): SIGN_KEK read in one module; the Ed25519 API for features files in one --------
#
# ``SIGN_KEK``'s VALUE is read (``settings.SIGN_KEK``, ``getattr(settings, "SIGN_KEK")``, ``os.environ`` /
# ``os.getenv``) by ``features/signer.py`` only; the settings modules define it and check its form (config/settings).
# The Ed25519 module of ``cryptography`` is imported by ``features/signer.py`` (features files) and ``remote/keys.py``
# (the per-server SSH keys) only; import-linter keeps the rest of ``cryptography`` to those two and ``vault.services``.

SIGN_KEK_READERS = {"features/signer.py"}
# finance.report_signature verifies the monthly report's signature and never signs (design/finance.md §2.3);
# releases.release_signature verifies the signed release.json (P10) and never signs
ED25519_IMPORTERS = {
    "features/signer.py",
    "remote/keys.py",
    "finance/report_signature.py",
    "releases/release_signature.py",
}
_ED25519 = "cryptography.hazmat.primitives.asymmetric.ed25519"


def reads_sign_kek(source: str) -> bool:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Attribute) and node.attr == "SIGN_KEK":
            return True
        if isinstance(node, ast.Constant) and node.value == "SIGN_KEK":
            return True
    return False


def imports_ed25519(source: str) -> bool:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(_ED25519):
            return True
        if (
            isinstance(node, ast.ImportFrom)
            and node.module == "cryptography.hazmat.primitives.asymmetric"
            and any(alias.name == "ed25519" for alias in node.names)
        ):
            return True
        if isinstance(node, ast.Import) and any(alias.name.startswith(_ED25519) for alias in node.names):
            return True
    return False


# --- finance: integers only, and no rate the contract does not carry (design/finance.md §3.3, §9.5) ------------------

FINANCE_ROOT = BACKEND_ROOT / "finance"
# A name that holds a commission number: a rate, basis points, tiers, a minimum, a cap or an amount per order.
_RATE_NAME = re.compile(r"rate|(^|_)bp($|_)|commission|tier|minimum|cap_minor|per_order_minor", re.I)


def finance_python_files() -> Iterator[Path]:
    """Every module of the finance app, its migrations included (a default in a migration is a default too)."""
    for path in backend_python_files():
        if FINANCE_ROOT in path.parents:
            yield path


def scan_finance_floats(source: str, path: Path) -> list[str]:
    """Money is integers of minor units (and Decimal for arithmetic): a float literal, ``float(...)`` or a
    ``FloatField`` in finance is a violation."""
    violations = []
    for node in ast.walk(ast.parse(source, filename=str(path))):
        hit = None
        if isinstance(node, ast.Constant) and type(node.value) is float:
            hit = f"the float literal {node.value!r}"
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "float":
            hit = "float(...)"
        elif (isinstance(node, ast.Name) and node.id == "FloatField") or (
            isinstance(node, ast.Attribute) and node.attr == "FloatField"
        ):
            hit = "a FloatField"
        if hit:
            violations.append(f"{_rel(path)}:{node.lineno}: {hit} in finance (money is integers of minor units)")
    return violations


def _number(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and type(node.value) in (int, float)


def _rate_named(node: ast.AST | None) -> bool:
    """A rate-named value. Bounds are not rates: a ``MAX_`` constant, a Django lookup (``rate_bp__lte``) or a
    validator's ``min_value``/``max_value``."""
    name = getattr(node, "id", None) or getattr(node, "attr", None) or getattr(node, "value", None)
    if isinstance(name, str) and (name.startswith("MAX_") or "__" in name):
        return False
    if isinstance(node, ast.Name):
        return bool(_RATE_NAME.search(node.id))
    if isinstance(node, ast.Attribute):
        return bool(_RATE_NAME.search(node.attr))
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return bool(_RATE_NAME.search(node.value))
    return False


def _default_number(call: ast.AST) -> bool:
    return isinstance(call, ast.Call) and any(k.arg == "default" and _number(k.value) for k in call.keywords)


def scan_finance_literal_rates(source: str, path: Path) -> list[str]:
    """No rate (or minimum, cap, tier) is written in finance's code: a commission number comes only from a contract's
    terms. Flags a number assigned to, defaulted for, passed as, keyed as or used as a fallback for a rate-named
    value: ``rate_bp = 500``, ``rate_bp = Field(default=500)``, ``("rate_bp", Field(default=500))`` (a migration),
    ``f(rate_bp=500)``, ``{"rate_bp": 500}``, ``x.get("rate_bp", 500)``, ``terms.rate_bp or 500`` and
    ``500 if terms.rate_bp is None else ...``."""
    violations: list[str] = []

    def flag(node: ast.AST, what: str) -> None:
        violations.append(f"{_rel(path)}:{node.lineno}: {what} in finance (no default rate: design/finance.md §3.3)")

    for node in ast.walk(ast.parse(source, filename=str(path))):
        if isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(_rate_named(t) for t in targets) and (_number(node.value) or _default_number(node.value)):
                flag(node, "a literal rate")
        elif isinstance(node, ast.Tuple) and len(node.elts) >= 2 and _rate_named(node.elts[0]):
            if _number(node.elts[1]) or _default_number(node.elts[1]):
                flag(node, "a literal rate")
        elif isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg and _rate_named(ast.Constant(keyword.arg)) and _number(keyword.value):
                    flag(node, f"a literal {keyword.arg}")
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr in ("get", "setdefault", "getattr")
                and len(node.args) >= 2
                and _rate_named(node.args[0])
                and _number(node.args[1])
            ) or (
                isinstance(node.func, ast.Name)
                and node.func.id == "getattr"
                and len(node.args) >= 3
                and _rate_named(node.args[1])
                and _number(node.args[2])
            ):
                flag(node, "a fallback rate")
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=True):
                if key is not None and _rate_named(key) and _number(value):
                    flag(node, "a literal rate")
        elif isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
            if any(_rate_named(v) for v in node.values) and any(_number(v) for v in node.values):
                flag(node, "a fallback rate")
        elif isinstance(node, ast.IfExp):
            names = [sub for sub in ast.walk(node.test) if _rate_named(sub)]
            if names and (_number(node.body) or _number(node.orelse)):
                flag(node, "a fallback rate")
    return violations


# 17. only the uat -> live transition writes a client's live stage (PHASES.md, "Gate: first live client") -------------

_LIVE_READS = {"filter", "exclude", "get", "Q", "count", "exists"}
# fleet.services.mark_live is the writer; the panel demo seeds made-up clients (development only, no go-live record)
_LIVE_WRITERS = {("fleet/services.py", "mark_live")}
_LIVE_SEEDS = {"monitoring/panel_demo.py"}


def _is_live_value(node: ast.AST) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and child.value == "live":
            return True
        if isinstance(child, ast.Attribute) and child.attr == "LIVE" and getattr(child.value, "attr", "") == "Stage":
            return True
    return False


def scan_live_writes(source: str, rel: str) -> list[str]:
    """A write of ``went_live_at`` or of ``offsite_backup_waived``, of a live ``stage``, or of any ``client.stage``,
    anywhere but ``fleet.services.mark_live``; and a call of ``mark_live`` outside ``deployments.golive``."""
    tree = ast.parse(source)
    allowed = {
        id(child)
        for function in ast.walk(tree)
        if isinstance(function, ast.FunctionDef) and (rel, function.name) in _LIVE_WRITERS
        for child in ast.walk(function)
    }
    found: list[str] = []

    def flag(node: ast.AST, what: str) -> None:
        if id(node) not in allowed and rel not in _LIVE_SEEDS:
            found.append(f"{rel}:{node.lineno}: {what}")

    guarded = {"went_live_at", "offsite_backup_waived"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign | ast.AugAssign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if not isinstance(target, ast.Attribute):
                    continue
                on_client = getattr(target.value, "id", getattr(target.value, "attr", "")) == "client"
                if target.attr in guarded:
                    flag(node, f"writes {target.attr}")
                elif target.attr == "stage" and node.value is not None and (on_client or _is_live_value(node.value)):
                    flag(node, "writes a client's stage")
        elif isinstance(node, ast.Call):
            name = _func_name(node)
            if name == "mark_live":
                if rel != "deployments/golive.py":
                    flag(node, "calls mark_live")
                continue
            by_name = node.args[1].value if name == "setattr" and isinstance(node.args[1], ast.Constant) else ""
            if by_name in guarded | {"stage"}:
                flag(node, f"sets {by_name} by name")
            if name in _LIVE_READS:
                continue
            for keyword in node.keywords:
                if keyword.arg in guarded:
                    flag(node, f"writes {keyword.arg}")
                elif keyword.arg == "stage" and _is_live_value(keyword.value):
                    flag(node, "writes a live stage")
    return found
