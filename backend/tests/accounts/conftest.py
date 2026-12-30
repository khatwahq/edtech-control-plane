"""Helpers for the accounts tests. Every password, code and key here is generated for the test run."""

from __future__ import annotations

import secrets

import pytest
from django.conf import settings
from django.test import Client

from accounts import totp
from accounts.models import StaffUser
from vault import services as vault

UA = "Mozilla/5.0 (test) agent-1"
PASSWORD = "correct-horse-" + secrets.token_hex(8)


class Clock:
    """Drives accounts.totp's clock, so every TOTP code a test sends is for a known step."""

    def __init__(self):
        self.now = 1_900_000_000.0

    def __call__(self) -> float:
        return self.now

    def step(self) -> int:
        return totp.current_step(self.now)

    def tick(self, steps: int = 1) -> None:
        self.now += steps * totp.PERIOD


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(totp, "_clock", c)
    return c


def code(secret: bytes, clock: Clock, offset: int = 0) -> str:
    return totp.code_at(secret, clock.step() + offset)


def steady_secret() -> bytes:
    """A secret with no two equal codes near each other, at the time of ``Clock``: one in some hundred thousand has the
    same code for two steps in a row, and then a test's next code is refused as used, which is right and not the test's
    subject."""
    start = totp.current_step(Clock().now)
    while True:
        secret = totp.new_secret()
        codes = [totp.code_at(secret, step) for step in range(start - 3, start + 300)]
        if all(one not in codes[place + 1 : place + 4] for place, one in enumerate(codes)):
            return secret


def enrol(user: StaffUser, secret: bytes | None = None) -> bytes:
    from django.utils import timezone

    secret = secret or steady_secret()
    value = vault.encrypt(secret, table="accounts_staffuser", row_id=str(user.pk), field="totp_secret")
    StaffUser.objects.filter(pk=user.pk).update(
        totp_key_version=value.key_version,
        totp_nonce=value.nonce,
        totp_ciphertext=value.ciphertext,
        totp_fingerprint=value.fingerprint,
        totp_confirmed_at=timezone.now(),
    )
    user.refresh_from_db()
    return secret


def make_user(email: str = "staff@example.test", *, with_totp: bool = True, owner: bool = False, **fields):
    """A staff user (with an enrolled TOTP unless told otherwise); ``owner=True`` gives them the Owner role, as the
    host command does."""
    from django.utils import timezone

    from rbac import services as rbac

    fields.setdefault("activated_at", timezone.now())  # an account made by a test is activated unless told otherwise
    user = StaffUser(email=email, name=email.split("@")[0], **fields)
    user.set_password(PASSWORD)
    user.save()
    if owner:
        rbac.make_owner_on_host(user)
    secret = enrol(user) if with_totp else None
    return user, secret


def new_client(**extra) -> Client:
    return Client(HTTP_USER_AGENT=UA, **extra)


def cookie(client: Client) -> str | None:
    morsel = client.cookies.get(settings.SESSION_COOKIE_NAME)
    return morsel.value if morsel is not None and morsel.value else None


def login(client: Client, user: StaffUser, secret: bytes, clock: Clock, password: str = PASSWORD):
    first = client.post(
        "/api/auth/login/", {"email": user.email, "password": password}, content_type="application/json"
    )
    assert first.status_code == 200, first.content
    second = client.post("/api/auth/totp/verify/", {"code": code(secret, clock)}, content_type="application/json")
    assert second.status_code == 200, second.content
    clock.tick()  # the next code a test sends is for a later step (replay protection)
    return second


def post(client: Client, path: str, data: dict | None = None, **extra):
    return client.post(path, data or {}, content_type="application/json", **extra)


@pytest.fixture
def user(db):
    return make_user()


@pytest.fixture
def signed_in(user, clock):
    staff, secret = user
    client = new_client()
    login(client, staff, secret, clock)
    return client, staff, secret
