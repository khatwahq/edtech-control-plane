"""What another app needs to take a document signed with a server's report key (``finance.services.signed_channel``):
the envelope, the strict JSON readers, the trusted key, the signature, and who writes for a client. The rules live in
``monthly``, ``monthly_schema``, ``report_signature`` and ``sales``; this is their one door for other apps."""

from __future__ import annotations

from datetime import datetime

from fleet.models import Client, Server

from . import monthly, sales
from . import monthly_schema as schema  # noqa: F401  (for learning.document)
from .monthly_schema import Invalid, parse_envelope  # noqa: F401
from .report_signature import LEARNING_PREFIX, verify  # noqa: F401
from .sales import KEY_REFUSALS  # noqa: F401


def trusted_key(server: Server, envelope: dict, now: datetime, refuse, prefix: bytes):
    """``(key, None)``, or ``(None, the answer of refuse)``. A key seen for the first time is stored ``pending``."""
    return monthly._signer(server, envelope, now, refuse, prefix)


def may_write(server: Server, client: Client) -> bool:
    """Whether ``server`` is the one that reports for ``client``. Both rows are locked by the caller."""
    return sales._may_write(server, client)


def count_request(key: str) -> int:
    """This request's number under ``key`` (which names its own hour)."""
    return sales._count(key, 7200)
