"""Reading configuration from the environment.

Secrets come only from environment variables (decision 9). A required value that is missing stops the process at
startup instead of falling back to a default.
"""

import os

from django.core.exceptions import ImproperlyConfigured

_REQUIRED = object()


def env_str(name: str, default: object = _REQUIRED) -> str:
    value = os.environ.get(name)
    if value is None or value == "":
        if default is _REQUIRED:
            raise ImproperlyConfigured(f"Environment variable {name} is required")
        return str(default)
    return value


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    lowered = value.strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off"}:
        return False
    raise ImproperlyConfigured(f"Environment variable {name} must be a boolean, got {value!r}")


def env_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ImproperlyConfigured(f"Environment variable {name} must be an integer") from exc


def env_list(name: str, default: tuple[str, ...] = ()) -> list[str]:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return list(default)
    return [item.strip() for item in value.split(",") if item.strip()]


def checked_hosts(hosts: list[str]) -> list[str]:
    """ALLOWED_HOSTS without wildcards: '*' and leading-dot subdomain patterns are refused."""
    for host in hosts:
        if host == "*" or host.startswith(".") or "*" in host:
            raise ImproperlyConfigured(f"Wildcard host {host!r} is not allowed in DJANGO_ALLOWED_HOSTS")
    return hosts
