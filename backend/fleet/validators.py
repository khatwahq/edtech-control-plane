"""Field validation for fleet. Pure functions: each raises django.core.exceptions.ValidationError."""

from __future__ import annotations

import ipaddress
import re

from django.core.exceptions import ValidationError

SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
# OpenSSH's form of a host-key fingerprint: "SHA256:" and the unpadded base64 of a 32-byte digest (43 characters).
FINGERPRINT = re.compile(r"^SHA256:[A-Za-z0-9+/]{43}$")
_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$", re.IGNORECASE)


def validate_slug(value: str) -> None:
    if not SLUG.match(value or ""):
        raise ValidationError("Lower-case letters, digits and single hyphens only.", code="invalid_slug")


def validate_fingerprint(value: str) -> None:
    if not FINGERPRINT.match(value or ""):
        raise ValidationError(
            "An OpenSSH SHA256 fingerprint, like the one `ssh-keygen -lf` prints (SHA256: and 43 characters).",
            code="invalid_fingerprint",
        )


def validate_address(value: str) -> None:
    """An IPv4 or IPv6 address, written as one (design/observability.md §1: the probe connects to this address and
    makes no DNS lookup, so a host name is refused)."""
    try:
        ipaddress.ip_address(value)
    except ValueError:
        raise ValidationError("An IPv4 or IPv6 address.", code="invalid_address") from None


DOMAIN = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")


def validate_domain(value: str) -> None:
    """A client's domain: lower-case labels, at least one dot, no scheme, port or path (design/observability.md §1).
    The probe derives ``api.``, ``dashboard.`` and ``www.`` from it."""
    name = value or ""
    labels = name.split(".")
    if (
        not DOMAIN.match(name)
        or len(name) > 253
        or not all(_LABEL.match(label) for label in labels)
        or labels[-1].isdigit()
    ):
        raise ValidationError("A domain like example.com: lower case, no scheme or path.", code="invalid_domain")
