"""S-V3 and the leak test (design/signer.md §3, §8): ``features_key`` prints public parts only, and the private key and
SIGN_KEK appear in no output, log, audit entry, outbox row, Celery argument or result, exception or database column
other than the encrypted one. Test-only keys under a SIGN_KEK made in the test run."""

from __future__ import annotations

import base64
import json
import logging
import secrets
from datetime import timedelta
from unittest import mock

import pytest
from django.apps import apps
from django.core.management import CommandError, call_command
from django.db import connection
from django.utils import timezone

from features import signer, signing, tasks
from features.models import SigningKey, SigningRequest
from tests.features.conftest import make_client, sign_in

A, B = "interactive_questions", "lecture_chapters"


@pytest.fixture
def kek(settings):
    settings.SIGN_KEK = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    return settings.SIGN_KEK


def _key_command(*args) -> str:
    from io import StringIO

    out = StringIO()
    call_command("features_key", *args, stdout=out, stderr=out)
    return out.getvalue()


def _private_forms(row: SigningKey) -> list[str]:
    raw = signer._private_key(row).private_bytes_raw()
    return [
        raw.hex(),
        base64.b64encode(raw).decode(),
        signer.b64url_encode(raw),
        base64.urlsafe_b64encode(raw).decode(),
    ]


def test_generate_prints_the_public_key_and_fingerprint_only(db, kek, caplog):
    caplog.set_level(logging.DEBUG)
    out = _key_command("generate")
    row = SigningKey.objects.get()  # guard: unscoped-ok: test
    assert row.state == "active" and row.fingerprint in out and row.public_key in out
    assert row.fingerprint == signer.fingerprint_of(signer.b64url_decode(row.public_key))
    for secret in (*_private_forms(row), kek):
        assert secret not in out and secret not in caplog.text
    assert len(bytes(row.private_ciphertext)) == 32 + 16 and len(bytes(row.private_nonce)) == 12
    assert row.public_key in _key_command("show") and "ciphertext" not in _key_command("show")


def test_generate_refuses_a_second_active_key_unless_next(db, kek):
    with pytest.raises(CommandError, match="no active key yet"):
        _key_command("generate", "--next")
    _key_command("generate")
    with pytest.raises(CommandError, match="an active key exists"):
        _key_command("generate")
    assert "next features signing key" in _key_command("generate", "--next")
    with pytest.raises(CommandError, match="a next key exists"):
        _key_command("generate", "--next")
    assert sorted(SigningKey.objects.values_list("state", flat=True)) == ["active", "next"]  # guard: unscoped-ok: test


def test_generate_refuses_without_sign_kek(db, settings):
    settings.SIGN_KEK = ""
    with pytest.raises(CommandError, match="run this command in the signer container"):
        _key_command("generate")
    assert not SigningKey.objects.exists()  # guard: unscoped-ok: test


def test_add_external_takes_a_public_key_that_starts_with_a_dash(db, kek):
    """A base64url key starts with "-" about once in 64 (it once read as ``-v``, the verbosity option, and failed CI).
    After ``--`` it is the value, as deploy/RUNBOOK.md writes the command."""
    dashed = next(key for key in (signer.b64url_encode(_a_public_key()) for _ in range(2000)) if key.startswith("-"))
    assert "verify-only" in _key_command("add-external", "--", dashed)
    assert SigningKey.objects.get(state="external").public_key == dashed  # guard: unscoped-ok: test


def test_retire_and_add_external(db, kek):
    _key_command("generate")
    active = SigningKey.objects.get()  # guard: unscoped-ok: test
    assert "retired" in _key_command("retire", active.fingerprint)
    with pytest.raises(CommandError, match="only an active or next key"):
        _key_command("retire", active.fingerprint)
    with pytest.raises(CommandError, match="no key has this fingerprint"):
        _key_command("retire", "sha256:" + "0" * 64)
    old_public = signer.b64url_encode(_a_public_key())
    assert "verify-only" in _key_command("add-external", "--", old_public)  # as the runbook writes it
    external = SigningKey.objects.get(state="external")  # guard: unscoped-ok: test
    assert external.private_ciphertext is None and external.private_nonce is None
    with pytest.raises(CommandError, match="already stored"):
        _key_command("add-external", "--", old_public)
    with pytest.raises(CommandError, match="not a public key"):
        _key_command("add-external", "not-a-key")
    signing.chain_sign_events()
    from audit.models import AuditEvent

    actions = list(
        AuditEvent.objects.filter(action__startswith="features.key")
        .order_by("seq")
        .values_list("action", "actor_label")
    )  # guard: unscoped-ok: test
    assert actions == [
        ("features.key_generated", "host"),
        ("features.key_retired", "host"),
        ("features.key_external_added", "host"),
    ]


def _a_public_key() -> bytes:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    return Ed25519PrivateKey.generate().public_key().public_bytes_raw()


def test_the_signer_never_signs_with_a_retired_revoked_or_external_key(db, kek, clock):
    requester = sign_in(clock, "keys.person@example.test", {"features.sign": "all", "clients.view": "all"})
    key = signer.generate_key()
    for state in ("retired", "revoked", "external"):
        private = {} if state != "external" else {"private_nonce": None, "private_ciphertext": None}
        SigningKey.objects.filter(pk=key.pk).update(state=state, **private)  # guard: unscoped-ok: test
        req = _request(requester, make_client())
        assert signer.sign(req.pk) == "refused"
        req.refresh_from_db()
        assert req.refusal == "no_active_key"


def _request(requester, client) -> SigningRequest:
    from accounts.models import UserSession

    session = UserSession.objects.filter(user=requester.user).first()  # guard: unscoped-ok: test
    return SigningRequest.objects.create(  # guard: unscoped-ok: test
        client=client,
        kind="sign",
        features=[A, B],
        reason="Customer asked",
        requested_by=requester.user,
        step_up_session_ref=session.pk,
        step_up_at=timezone.now() - timedelta(seconds=10),
    )


def test_the_private_key_and_sign_kek_leak_nowhere(db, kek, clock, caplog, capsys, django_capture_on_commit_callbacks):
    """Every place a secret could go, after a key generation, a signing, a hold, a refusal and the worker's chaining:
    command output, logs, every column of every table (the encrypted column holds ciphertext only), the audit log, the
    outbox rows, the Celery calls and their results, and the refusal exceptions."""
    caplog.set_level(logging.DEBUG)
    requester = sign_in(clock, "leak.person@example.test", {"features.sign": "all", "clients.view": "all"})
    sign_in(clock, "leak.owner@example.test", owner=True)
    out = _key_command("generate")
    key = SigningKey.objects.get()  # guard: unscoped-ok: test
    secrets_seen = [*_private_forms(key), kek]

    calls = []
    with mock.patch.object(tasks.sign, "delay", side_effect=lambda *a, **k: calls.append((a, k))):
        requester.step_up(clock, "features.sign")
        client = make_client()
        from features.models import ChosenPackage

        ChosenPackage.objects.create(  # guard: unscoped-ok: test
            client=client, features=[A, B], reason="x", chosen_by=requester.user, chosen_at=timezone.now()
        )
        with django_capture_on_commit_callbacks(execute=True):
            response = requester.send(
                "post", f"/api/clients/{client.pk}/features/sign/", {"reason": "Customer asked", "version": 1}
            )
    assert response.status_code == 202
    assert calls == [((response.json()["id"],), {})]  # the id only
    results = [tasks.sign.run(response.json()["id"])]  # the task returns nothing (no Celery result)
    held = _request(requester, make_client())
    from features.models import FeatureFile

    FeatureFile.objects.filter(client=client).update(state="confirmed")  # guard: unscoped-ok: test
    removal = _request(requester, client)
    SigningRequest.objects.filter(pk=removal.pk).update(features=[A])  # guard: unscoped-ok: test
    results += [signer.sign(held.pk), signer.sign(removal.pk)]
    refused = []
    for code_path in (lambda: signer.generate_key(), lambda: signer._private_key(_moved(key))):
        try:
            code_path()
        except Exception as exc:
            refused.append(f"{type(exc).__name__}: {exc!r} {exc.args!r}")
    with django_capture_on_commit_callbacks(execute=True):
        signing.chain_sign_events()

    dump = _every_column_of_every_table(exclude_column=("features_signingkey", "private_ciphertext"))
    texts = [out, caplog.text, capsys.readouterr().out, json.dumps(results, default=str), str(calls), *refused, dump]
    from django.core import mail

    texts += [message.subject + message.body for message in mail.outbox]
    for secret in secrets_seen:
        for text in texts:
            assert secret not in text
    assert [r for r in results if r not in (None, "held", "pending", "signed", "refused")] == []


def _moved(row: SigningKey) -> SigningKey:
    copy = SigningKey(pk=row.pk.__class__(int=row.pk.int ^ 1), private_nonce=row.private_nonce)
    copy.private_ciphertext = row.private_ciphertext
    return copy


def _every_column_of_every_table(*, exclude_column: tuple[str, str]) -> str:
    chunks = []
    with connection.cursor() as cursor:
        for model in apps.get_models():
            table = model._meta.db_table
            columns = [f.column for f in model._meta.concrete_fields if (table, f.column) != exclude_column]
            names = ", ".join(connection.ops.quote_name(c) for c in columns)
            cursor.execute(f"SELECT {names} FROM {connection.ops.quote_name(table)}")  # noqa: S608 - test, table names
            for row in cursor.fetchall():
                for value in row:
                    if isinstance(value, bytes | memoryview):
                        raw = bytes(value)
                        chunks += [raw.hex(), base64.b64encode(raw).decode(), raw.decode("latin-1")]
                    else:
                        chunks.append(str(value))
    return "\n".join(chunks)
