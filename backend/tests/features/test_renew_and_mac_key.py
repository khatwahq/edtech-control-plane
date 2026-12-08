"""PR 3h's host commands in the signer: ``features_renew <slug>`` (the manual run of the renewal, audited with the
system as actor) and ``features_key mac-retired <fingerprint>`` (design/signer.md §6.4 step 4: the Mac key's
destruction, recorded in the audit trail only; a panel key's fingerprint is refused). Test-only keys made in the test
run; no file reaches a server. Neutral names only."""

from __future__ import annotations

import hashlib
from datetime import timedelta
from io import StringIO

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.core.management import CommandError, call_command

from features import signer, signing
from features.models import FeatureFile, SignEvent, SigningKey, SigningRequest
from fleet.models import Client
from tests.features import test_signer
from tests.features.conftest import events, make_client
from tests.features.test_signer import A, B, confirmed_file

kek, key = test_signer.kek, test_signer.key  # the signer tests' fixtures: a test-only KEK and panel key

pytestmark = pytest.mark.django_db


def renew(slug) -> str:
    out = StringIO()
    call_command("features_renew", slug, stdout=out)
    return out.getvalue()


def mac_retired(value) -> str:
    out = StringIO()
    call_command("features_key", "mac-retired", value, stdout=out)
    return out.getvalue()


# --- features_renew ---------------------------------------------------------------------------------------------------


def test_a_manual_renewal_re_signs_the_confirmed_set_now(key):
    client = make_client(slug="client-a")
    base = confirmed_file(client, [A, B], version=10)
    output = renew("client-a")
    req = SigningRequest.objects.get(kind="renewal")  # guard: unscoped-ok: test
    new = FeatureFile.objects.get(request=req)  # guard: unscoped-ok: test
    assert req.state == "signed" and new.enabled == base.enabled and new.version > base.version
    assert f"version {new.version}" in output and "every hour" in output
    signing.chain_sign_events()
    (asked,) = events("features.renewal_requested")
    assert asked.actor_id is None and asked.actor_label == "system"
    assert asked.details == {"request_id": str(req.pk), "via": "host"}
    assert events("features.file_signed")[0].details["kind"] == "renewal"


@pytest.mark.parametrize(
    ("setup", "message"),
    [
        ("unknown", "no client has this slug"),
        ("archived", "the client is archived"),
        ("nothing", "no confirmed features file to renew"),
        ("pending", "waiting for its confirmation"),
    ],
)
def test_a_manual_renewal_is_refused_when_it_cannot_run(key, setup, message):
    client = make_client(slug="client-a")
    if setup == "archived":
        Client.objects.filter(pk=client.pk).update(status="archived")
    if setup == "pending":
        confirmed_file(client, [A, B], version=10)
        newer = confirmed_file(client, [A], version=11)
        FeatureFile.objects.filter(pk=newer.pk).update(state="delivered")  # a newer file waits for its confirmation
    with pytest.raises(CommandError) as refused:
        renew("nobody" if setup == "unknown" else "client-a")
    assert message in str(refused.value)
    assert not SigningRequest.objects.filter(kind="renewal").exists()


def _failed_newer(client, enabled, version=11):
    newer = confirmed_file(client, enabled, version=version)
    FeatureFile.objects.filter(pk=newer.pk).update(state="failed")  # an installer refused it; no server holds it
    return newer


def test_a_renewal_never_brings_back_what_a_newer_failed_file_removed(key):
    """PR #64 review, note 2: the base is the newest confirmed file; a newer file that left a module out failed.
    Re-signing the base's set would put the module back above the person's latest choice: refused instead."""
    client = make_client(slug="client-a")
    confirmed_file(client, [A, B], version=10, expires_in=timedelta(days=5))
    _failed_newer(client, [A])  # B removed, then failed
    assert signer.renew_due() == 0  # the hourly renewal skips it (its 3h alerts stay open)
    assert not SigningRequest.objects.filter(kind="renewal").exists()
    with pytest.raises(CommandError, match="would bring the module back"):
        renew("client-a")
    assert not SigningRequest.objects.filter(kind="renewal").exists()


def test_the_signer_itself_refuses_such_a_renewal_with_an_alert(key):
    client = make_client(slug="client-a")
    confirmed_file(client, [A, B], version=10, expires_in=timedelta(days=5))
    _failed_newer(client, [A])
    req = SigningRequest.objects.create(client=client, kind="renewal", features=[A, B])  # guard: unscoped-ok: test
    assert signer.sign(req.pk) == "refused"
    assert SigningRequest.objects.get(pk=req.pk).refusal == "newer_file_removed"  # guard: unscoped-ok: test
    assert SignEvent.objects.filter(alert_kind="features.sign_refused").exists()  # guard: unscoped-ok: test


def test_a_newer_failed_file_that_only_added_does_not_stop_the_renewal(key):
    client = make_client(slug="client-a")
    base = confirmed_file(client, [A], version=10, expires_in=timedelta(days=5))
    _failed_newer(client, [A, B])
    assert signer.renew_due() == 1
    new = FeatureFile.objects.get(request__kind="renewal")  # guard: unscoped-ok: test
    assert new.enabled == base.enabled and new.version > 11


def test_a_manual_renewal_needs_the_signer(settings, db):
    settings.SIGN_KEK = ""
    with pytest.raises(CommandError, match="signer container"):
        renew("client-a")


# --- features_key mac-retired ---------------------------------------------------------------------------------------


def _fingerprint() -> str:
    raw = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def test_the_mac_keys_destruction_is_recorded_and_nothing_else(key):
    value = _fingerprint()
    keys_before = list(SigningKey.objects.values_list("pk", "state"))
    assert value in mac_retired(value)
    assert list(SigningKey.objects.values_list("pk", "state")) == keys_before
    signing.chain_sign_events()
    (event,) = events("features.mac_key_retired")
    assert event.details == {"fingerprint": value} and event.actor_label == "host"


def test_the_mac_keys_verify_only_copy_may_be_named(key):
    public = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
    row = signer.add_external_key(signer.b64url_encode(public))
    mac_retired(row.fingerprint)
    assert SignEvent.objects.filter(action="features.mac_key_retired", target_ref=row.pk).exists()
    assert SigningKey.objects.get(pk=row.pk).state == "external"


def test_a_panel_keys_fingerprint_is_refused(key):
    with pytest.raises(CommandError, match="panel's own keys"):
        mac_retired(key.fingerprint)
    assert not SignEvent.objects.filter(action="features.mac_key_retired").exists()


@pytest.mark.parametrize("value", ["sha256:xyz", "SHA256:" + "a" * 64, "a" * 64, "sha256:" + "A" * 64, " "])
def test_a_value_that_is_not_a_fingerprint_is_refused(db, value):
    with pytest.raises(CommandError):
        mac_retired(value)
    assert not SignEvent.objects.filter(action="features.mac_key_retired").exists()
