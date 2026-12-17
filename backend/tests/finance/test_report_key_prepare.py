"""GAP 4c (owner 16 Dec 14:12, the installer route): a server's first report key is trusted by the system on first
sight only when the server's own "Prepare server" ended ``ok`` and pinned exactly that fingerprint from the setup's
result line; audited as the system, reason ``prepare_pinned``. Everything else stays ``pending`` for a person. Keys
are generated per test; fingerprints are computed at run time (no key-shaped literal in the source)."""

from __future__ import annotations

import uuid

import pytest
from django.core.cache import cache

from finance import monthly, report_keys
from finance.models import MonthlyReport, ReportKeyPin, ReportSigningKey

from .monthly_kit import Clock, Platform, Signer

pytestmark = pytest.mark.django_db
KEYS = "/api/finance/report-keys/"


@pytest.fixture(autouse=True)
def now(monkeypatch):
    cache.clear()
    clock = Clock()
    monkeypatch.setattr(monthly, "_now", clock)
    return clock


def events(action):
    from audit.models import AuditEvent

    return list(AuditEvent.objects.filter(action=action).order_by("seq"))  # guard: unscoped-ok: test


def keys(platform) -> list[ReportSigningKey]:
    rows = ReportSigningKey.objects.filter(server=platform.server)  # guard: unscoped-ok: test
    return list(rows.order_by("first_seen_at", "id"))


def pin(platform, fingerprint: str | None = None) -> uuid.UUID:
    prepare_id = uuid.uuid4()
    assert report_keys.pin_from_prepare(platform.server.pk, prepare_id, fingerprint or platform.signer.fingerprint)
    return prepare_id


def answer(response):
    return response.status_code, (response.json()["code"] if response.content else None)


def test_the_key_the_prepare_pinned_is_trusted_on_first_sight_audited_and_the_report_accepted(client):
    platform = Platform()
    prepare_id = pin(platform)
    assert answer(platform.send(client, present=True)) == (204, None)
    (key,) = keys(platform)
    assert key.state == "trusted" and key.trusted_from_prepare == prepare_id
    assert key.trusted_by is None and key.trusted_at is not None
    assert MonthlyReport.objects.filter(signer=key).count() == 1  # guard: unscoped-ok: test
    (event,) = events("finance.report_key_trusted")
    assert event.actor_id is None and event.actor_label == "system" and event.outcome == "success"
    assert event.details == {
        "server_id": str(platform.server.pk),
        "fingerprint": platform.signer.fingerprint,
        "retired_fingerprints": [],
        "reason": "prepare_pinned",
        "prepare_id": str(prepare_id),
    }
    assert events("finance.report_key_presented")[0].details["rotation"] is False


def test_the_key_list_says_how_a_key_was_trusted(client, owner):
    platform = Platform()
    pin(platform)
    platform.send(client, present=True)
    other = Platform()
    other.send(client, present=True)
    person = Platform()
    person.trust()
    rows = {row["server"]: row for row in owner.send("get", KEYS).json()["results"]}
    assert rows[str(platform.server.pk)]["trusted_via"] == "prepare"
    assert (rows[str(other.server.pk)]["state"], rows[str(other.server.pk)]["trusted_via"]) == ("pending", None)
    assert rows[str(person.server.pk)]["trusted_via"] == "person"


def assert_pending(client, platform, signer=None):
    assert answer(platform.send(client, present=True, signer=signer)) == (422, "key_pending")
    fingerprint = (signer or platform.signer).fingerprint
    key = next(row for row in keys(platform) if row.fingerprint == fingerprint)
    assert key.state == "pending" and key.trusted_from_prepare is None and key.trusted_at is None
    assert not events("finance.report_key_trusted")
    assert MonthlyReport.objects.count() == 0  # guard: unscoped-ok: test


def test_another_key_than_the_pinned_one_stays_pending(client):
    platform = Platform()
    pin(platform, Signer().fingerprint)
    assert_pending(client, platform)


def test_no_prepare_pin_stays_pending(client):
    assert_pending(client, Platform())


def test_a_pin_of_another_server_does_not_count(client):
    platform, other = Platform(), Platform()
    pin(other, platform.signer.fingerprint)
    assert_pending(client, platform)


def test_a_rotation_candidate_is_never_trusted_by_the_pin(client):
    platform = Platform()
    platform.trust()  # the server's current key, trusted by a person
    candidate = Signer()
    pin(platform, candidate.fingerprint)
    assert_pending(client, platform, candidate)
    assert [row.state for row in keys(platform)] == ["trusted", "pending"]


def test_a_fingerprint_revoked_anywhere_is_never_trusted_by_the_pin(client):
    platform, other = Platform(), Platform()
    revoked = other.trust(platform.signer)
    ReportSigningKey.objects.filter(pk=revoked.pk).update(state="revoked")  # guard: unscoped-ok: test
    pin(platform)
    assert_pending(client, platform)


def test_a_key_already_pending_is_not_promoted_by_a_later_pin(client):
    platform = Platform()
    assert answer(platform.send(client, present=True)) == (422, "key_pending")
    pin(platform)
    assert answer(platform.send(client, present=True)) == (422, "key_pending")
    assert [row.state for row in keys(platform)] == ["pending"]


def test_the_pin_does_not_lift_the_signature_check(client):
    platform = Platform()
    pin(platform)
    impostor = Signer()
    body = impostor.envelope(b"{}", present=True)
    real = platform.signer.envelope(b"", present=True)
    body["signed_by"], body["public"] = real["signed_by"], real["public"]
    assert answer(platform.post(client, body)) == (422, "bad_signature")
    assert MonthlyReport.objects.count() == 0  # guard: unscoped-ok: test
    assert keys(platform) == [] and not events("finance.report_key_trusted")  # nothing stored, nothing trusted
    assert answer(platform.send(client, present=True)) == (204, None)  # the real agent then proves it


@pytest.mark.parametrize("value", ["", "sha256:", "SHA256:" + "0" * 64, "sha256:" + "0" * 63, None, 7, "x" * 71])
def test_only_the_exact_fingerprint_form_is_pinned(value):
    platform = Platform()
    assert report_keys.pin_from_prepare(platform.server.pk, uuid.uuid4(), value) is False
    assert not ReportKeyPin.objects.exists()  # guard: unscoped-ok: test


def test_a_later_prepare_replaces_the_pin():
    platform = Platform()
    pin(platform, Signer().fingerprint)
    second = pin(platform)
    (row,) = ReportKeyPin.objects.all()  # guard: unscoped-ok: test
    assert (row.fingerprint, row.prepare_id) == (platform.signer.fingerprint, second)
