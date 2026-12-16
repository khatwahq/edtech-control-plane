import ast
from pathlib import Path

from django.conf import settings

APP = Path(__file__).resolve().parents[2] / "onboarding"
FORBIDDEN_IMPORTS = {"requests", "httpx", "urllib", "socket", "subprocess"}
FORBIDDEN_TEXT = (b"api.github.com", b"ghp_", b"Authorization")


def test_brand_request_is_disabled():
    assert settings.ONBOARDING_BRAND_REQUEST is False


def test_onboarding_source_has_no_remote_client_or_credential_literals():
    paths = sorted(path for path in APP.rglob("*") if path.is_file() and "__pycache__" not in path.parts)
    assert APP / "services.py" in paths
    violations = []
    for path in paths:
        source = path.read_bytes()
        relative = path.relative_to(APP)
        for literal in FORBIDDEN_TEXT:
            if literal in source:
                violations.append(f"{relative} contains {literal.decode()!r}")

        if path.suffix != ".py":
            continue

        for node in ast.walk(ast.parse(source, filename=str(relative))):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules = [node.module]
            else:
                continue

            for module in modules:
                if module.partition(".")[0] in FORBIDDEN_IMPORTS:
                    violations.append(f"{relative}:{node.lineno} imports {module}")

    assert not violations
