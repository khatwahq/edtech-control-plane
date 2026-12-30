"""Query parameters the finance lists share. A bad value is a 400 naming the parameter; an empty one is no filter,
except an empty ``client``, which is a 400: a client meant but not named must never read every client's rows."""

from __future__ import annotations

import uuid

from rest_framework.exceptions import ValidationError

PAGE = 200
SEARCH_MAX = 200
NONE = "none"  # the rows with nothing in that field


def offset(params) -> int:
    value = params.get("offset", "0")
    if not (value.isascii() and value.isdigit() and len(value) <= 9):
        raise ValidationError({"offset": ["A whole number."]})
    return int(value)


def search(params) -> str:
    value = params.get("search", "").strip()
    if len(value) > SEARCH_MAX or "\x00" in value:
        raise ValidationError({"search": [f"At most {SEARCH_MAX} characters of a client's name."]})
    return value


def choice(params, name: str, values) -> str:
    value = params.get(name, "")
    if value and value not in values:
        raise ValidationError({name: [f"One of {', '.join(values)}."]})
    return value


def choices(params, name: str, values) -> list[str]:
    """One or more of ``values``, separated by commas."""
    asked = [value for value in params.get(name, "").split(",") if value]
    if any(value not in values for value in asked):
        raise ValidationError({name: [f"One or more of {', '.join(values)}, separated by commas."]})
    return asked


def client_id(params) -> uuid.UUID | None:
    if "client" not in params:
        return None
    try:
        return uuid.UUID(params["client"])
    except ValueError:
        raise ValidationError({"client": ["Give a client id."]}) from None
