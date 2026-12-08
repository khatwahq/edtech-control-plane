"""Builders for the monthly report tests (design/finance.md §2). The platform's generator does not exist yet: each
report here is made in the test and signed with a key generated for that test (never a committed private key; the
committed vector carries the RFC 8032 public half only). Neutral names, made-up numbers in ``XXX``, addresses that
are never contacted (the network is not used: the hooks path is called through Django's test client)."""

from __future__ import annotations

import base64
import json
from datetime import UTC, date, datetime

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.utils import timezone

from finance import monthly, report_signature
from finance.models import Contract, ContractVersion, ReportSigningKey
from monitoring import tokens
from tests.fleet.conftest import make_client, make_server

URL = "/hooks/monthly/"
IP = "11.0.0.1"  # the server's registered address: public-looking, never contacted
OTHER_IP = "11.0.0.99"
T0 = datetime(2027, 1, 2, 10, 0, tzinfo=UTC)  # 2 January 2027, Cairo: December 2026 has closed, not yet due
PERIOD = "2026-12"


class Clock:
    def __init__(self, now: datetime = T0):
        self.now = now

    def __call__(self):
        return self.now


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


class Signer:
    """A server's report key, as the platform's installer would make it (here, in memory, for one test)."""

    def __init__(self):
        self.private = Ed25519PrivateKey.generate()
        self.public = self.private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.fingerprint = report_signature.fingerprint(self.public)

    def envelope(self, payload: bytes, *, present: bool = False, prefix: bytes = report_signature.PREFIX) -> dict:
        body = {"payload": b64(payload), "signed_by": self.fingerprint, "sig": b64(self.private.sign(prefix + payload))}
        if present:
            body["public"] = b64(self.public)
        return body


class Platform:
    """One client, one ready server with a report token and an address, and the server's signer."""

    def __init__(self, contract_start: date | None = date(2026, 1, 1), **client_fields):
        self.client = make_client(**client_fields)
        self.server = make_server(client=self.client, status="ready", address=IP)
        self.bearer = tokens._new(self.server, None).bearer
        self.signer = Signer()
        if contract_start is not None:
            add_contract(self.client, contract_start)

    def report(self, period: str = PERIOD, version: int = 1, **changes) -> dict:
        return report_dict(self.server, self.client, period, version, **changes)

    def post(self, http, body, *, ip: str = IP, bearer: str | None = None, raw: bytes | None = None, **headers):
        data = raw if raw is not None else json.dumps(body).encode()
        auth = bearer if bearer is not None else self.bearer
        extra = {"HTTP_AUTHORIZATION": f"Bearer {auth}"} if auth else {}
        return http.generic("POST", URL, data, content_type="application/json", REMOTE_ADDR=ip, **extra, **headers)

    def send(self, http, report: dict | None = None, *, present: bool = False, signer: Signer | None = None, **kw):
        payload = encode(report if report is not None else self.report())
        return self.post(http, (signer or self.signer).envelope(payload, present=present), **kw)

    def trust(self, signer: Signer | None = None, user=None) -> ReportSigningKey:
        """A trusted key straight in the database (the trust API has its own tests)."""
        signer = signer or self.signer
        user = user or trusting_user()
        # guard: unscoped-ok: test
        return ReportSigningKey.objects.create(
            server=self.server,
            public_bytes=signer.public,
            fingerprint=signer.fingerprint,
            state=ReportSigningKey.State.TRUSTED,
            first_seen_at=timezone.now(),
            trusted_by=user,
            trusted_at=timezone.now(),
        )


_trusting = []


def trusting_user():
    from tests.accounts.conftest import make_user

    if not _trusting or not type(_trusting[0]).objects.filter(pk=_trusting[0].pk).exists():
        _trusting[:] = [make_user(f"key.truster.{len(_trusting)}.{id(_trusting)}@example.test")[0]]
    return _trusting[0]


def add_contract(client, starts_on: date, user=None) -> Contract:
    user = user or trusting_user()
    contract = Contract.objects.create(client=client, number=f"C-{client.slug}", created_by=user)  # guard: unscoped-ok
    ContractVersion(
        contract=contract,
        version=1,
        starts_on=starts_on,
        plan="Standard",
        currency="XXX",
        billing_period="month",
        created_by=user,
    ).save()
    return contract


def report_dict(sender, owner, period: str = PERIOD, version: int = 1, **changes) -> dict:
    """A report of ``sender`` (a server) for ``owner`` (its client); ``changes`` replace top-level fields."""
    year, month = (int(part) for part in period.split("-"))
    start = date(year, month, 1)
    after = monthly.next_month(start)
    days = changes.pop(
        "days",
        [
            {"day": f"{period}-03", "currency": "XXX", "method": "INSTAPAY", "paid_count": 2, "paid_minor": 31_337},
            {"day": f"{period}-17", "currency": "XXX", "method": "DUMMY_WALLET", "paid_count": 1, "paid_minor": 4_242},
        ],
    )
    totals: dict = {}
    for row in days:
        entry = totals.setdefault((row["currency"], row["method"]), [0, 0])
        entry[0] += row["paid_count"]
        entry[1] += row["paid_minor"]
    body = {
        "schema": "edtech-monthly/1",
        "server": str(sender.pk),
        "client": owner.slug,
        "period": period,
        "version": version,
        "generated_at": f"{after:%Y-%m}-01T00:05:00Z",
        "tz": "Africa/Cairo",
        "currencies": [{"currency": "XXX", "exponent": 2}],
        "days": days,
        "totals": [
            {"currency": c, "method": m, "paid_count": n, "paid_minor": a} for (c, m), (n, a) in sorted(totals.items())
        ],
        "cancelled_count": 1,
        "pending_at_close": 0,
        "enrollments": {"purchase": 3, "free": 1, "admin": 0},
        "refunds": None,
    }
    body.update(changes)
    return body


def encode(report: dict) -> bytes:
    return json.dumps(report, separators=(",", ":")).encode()
