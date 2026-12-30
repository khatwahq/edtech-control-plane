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


# A client's slug is also its account name in the image registry (SECURITY_AND_PERMISSIONS.md §4.3; decision 34), so
# the registry's service account (`mirror`) and the names Zot or a later service could use are never a client's
# slug: otherwise that client would share the service's account. The registry writer (remote.registry) refuses them
# too, whatever the database holds.
RESERVED_SLUGS = frozenset({"mirror", "admin", "administrator", "anonymous", "root", "zot", "registry", "edtech"})


def validate_client_slug(value: str) -> None:
    """A client's slug: :func:`validate_slug`, and never a reserved registry account name."""
    validate_slug(value)
    if value in RESERVED_SLUGS:
        raise ValidationError("This name is reserved for a service account.", code="reserved_slug")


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


NAME_PREFIXES = ("www.", "api.", "dashboard.")  # the names made from a domain: it is recorded without them


def validate_server_domain(value: str) -> None:
    """A server's own domain: :func:`validate_domain`, and the main name only. ``api.example.com`` would be one of the
    names of ``example.com``, which may be a client's live domain."""
    validate_domain(value)
    if value.startswith(NAME_PREFIXES):
        raise ValidationError("The main domain, without www., api. or dashboard.", code="domain_not_apex")


# A WhatsApp group invite link: https://chat.whatsapp.com/ and the invite code, nothing else. WhatsApp's invite codes
# are 22 letters and digits; 20 to 24 are accepted. Anchored with \A and \Z (``$`` would accept a trailing newline).
SUPPORT_WHATSAPP = re.compile(r"\Ahttps://chat\.whatsapp\.com/[A-Za-z0-9]{20,24}\Z")
SUPPORT_WHATSAPP_MAX_LENGTH = 64  # the column; a valid link is at most 50 characters


def validate_support_whatsapp_url(value: str) -> None:
    """A client's support WhatsApp group link (design/phase-3.md §3.6): scheme exactly https, host exactly
    chat.whatsapp.com, no user, port, query or fragment, and one invite code as the whole path. The message never
    repeats the value: an invite link lets anyone join the group, so it is kept out of errors and logs."""
    if not SUPPORT_WHATSAPP.match(value or ""):
        raise ValidationError(
            "A WhatsApp group invite link: https://chat.whatsapp.com/ followed by the invite code, nothing else.",
            code="invalid_support_whatsapp_url",
        )
