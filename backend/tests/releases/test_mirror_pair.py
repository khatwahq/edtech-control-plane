"""The mirror and the signed release.json pair (P10; releases.mirror.fetch_release_pair, releases.mirroring): both
assets fetched from one listing and stored byte for byte, the bounds, the redirect rules for the .sig, the signature
checked with the pinned release key (RELEASE_SIGNERS) and the build-client upload race, a re-signed file, and the
re-published release.json rule agreed with the platform (INBOX_CP "Platform → CP 21:40").

The network and skopeo are faked exactly as in test_mirror.py (its fakes, set up the same way here). Every key is
generated in the test (tests/releases/signing.py) and never written anywhere."""

from __future__ import annotations

import copy
import hashlib
import http.client
import json
import logging

import pytest

from audit.models import AuditEvent
from notifications.models import Alert
from releases import mirror, mirroring, release_signature
from releases.models import MirrorState, Release, ReleaseImage, SignatureState
from tests.fleet.conftest import make_client

from .conftest import REPO
from .signing import TestKey
from .test_mirror import (
    ASSET_ID,
    GHCR_TOKEN,
    GHCR_USER,
    GITHUB_TOKEN,
    MIRROR_PASSWORD,
    SIG_ID_OFFSET,
    SIGNED,
    TAG,
    Answer,
    FakeGitHub,
    FakeSkopeo,
    dig,
    entry,
    make_release,
    release_json,
)

pytestmark = pytest.mark.django_db
OWNER = "example-owner"


def body_of(data: dict) -> bytes:
    """As the platform writes it: json.dumps(indent=2, ensure_ascii=False) + newline."""
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode()


def with_skipped(data: dict, *slugs: str) -> dict:
    data = copy.deepcopy(data)
    data["skipped_clients"] = [{"client": slug, "reason": "not built yet"} for slug in slugs]
    return data


def client_entry(slug: str, name: str | None = None) -> dict:
    name = name or slug
    return {
        "frontend": entry("frontend", f"edtech-frontend-{slug}", dig(f"frontend-{name}")),
        "dashboard": entry("dashboard", f"edtech-dashboard-{slug}", dig(f"dashboard-{name}")),
    }


@pytest.fixture
def configured(settings, monkeypatch, fake_github):
    """test_mirror.py's ``configured``: GitHub and skopeo faked, the mirror's settings and credentials (sentinels)."""
    github, skopeo = FakeGitHub(), FakeSkopeo()
    monkeypatch.setattr(http.client, "HTTPSConnection", github.connection_class())
    monkeypatch.setattr(mirror, "run", skopeo.run)
    settings.REGISTRY_INTERNAL_URL = "http://zot:5000"
    monkeypatch.setenv(mirror.MIRROR_PASSWORD_ENV, MIRROR_PASSWORD)
    monkeypatch.setenv(mirror.GHCR_USERNAME_ENV, GHCR_USER)
    monkeypatch.setenv(mirror.GHCR_TOKEN_ENV, GHCR_TOKEN)
    monkeypatch.setenv("RELEASES_GITHUB_TOKEN", GITHUB_TOKEN)
    return github, skopeo


@pytest.fixture
def key(monkeypatch):
    """The pinned release key: RELEASE_SIGNERS set to a key generated here."""
    signer = TestKey()
    monkeypatch.setenv(release_signature.SIGNERS_ENV, signer.signers_line())
    return signer


@pytest.fixture
def no_pause(monkeypatch):
    pauses = []
    monkeypatch.setattr(mirroring.time, "sleep", pauses.append)
    return pauses


def events(action: str) -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))


def open_alerts(kind: str) -> list[Alert]:
    return list(Alert.objects.filter(kind=kind, resolved_at__isnull=True))


def listing_reads(github) -> int:
    return sum(1 for r in github.requests if r["path"] == f"/repos/{REPO}/releases/tags/{TAG}")


# --- both assets, from one listing, byte for byte ---------------------------------------------------------------------


def test_the_mirror_fetches_both_assets_and_stores_them_byte_exact(configured, key):
    github, _ = configured
    body = body_of(release_json(()))
    sig = key.sign(body)
    github.serve(body, sig=sig)
    row = make_release()
    mirroring.run(row.pk)
    row.refresh_from_db()
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert bytes(row.release_json) == body and bytes(row.release_json_sig) == sig
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert row.release_json_sha256 == hashlib.sha256(body).hexdigest()
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert row.release_signature == SignatureState.VERIFIED and row.mirror_state == MirrorState.MIRRORED
    assert listing_reads(github) == 1  # both assets from the same listing
    (event,) = events("release.mirrored")
    assert event.details["verification"] == "verified"


def test_without_a_pinned_key_the_pair_is_stored_as_fetched_and_marked_unverified(configured, monkeypatch):
    github, _ = configured
    monkeypatch.delenv(release_signature.SIGNERS_ENV, raising=False)
    body = body_of(release_json(()))
    sig = TestKey().sign(body)
    github.serve(body, sig=sig)
    row = make_release()
    mirroring.run(row.pk)
    row.refresh_from_db()
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert bytes(row.release_json_sig) == sig and row.release_signature == SignatureState.UNVERIFIED


@pytest.mark.parametrize("pinned", [False, True])
def test_a_release_without_a_signature_is_stored_unsigned(configured, monkeypatch, pinned):
    github, _ = configured
    if pinned:
        monkeypatch.setenv(release_signature.SIGNERS_ENV, TestKey().signers_line())
    body = body_of(release_json(()))
    github.serve(body)
    row = make_release()
    mirroring.run(row.pk)
    row.refresh_from_db()
    assert bytes(row.release_json) == body and row.release_json_sig is None
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert row.release_signature == SignatureState.UNSIGNED and row.mirror_state == MirrorState.MIRRORED


def test_the_signature_download_follows_the_same_redirect_rules(configured, key):
    github, _ = configured
    body = body_of(release_json(()))
    github.serve(body, sig=key.sign(body))
    mirroring.run(make_release().pk)
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    sig_api = [r for r in github.requests if r["path"] == f"/repos/{REPO}/releases/assets/{ASSET_ID + SIG_ID_OFFSET}"]
    sig_asset = [r for r in github.requests if r["host"] == mirror.ASSET_HOST and r["path"].endswith("&asset=sig")]
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert len(sig_api) == 1 and sig_api[0]["headers"]["Accept"] == "application/octet-stream"
    assert len(sig_asset) == 1 and sig_asset[0]["port"] == 443 and "Authorization" not in sig_asset[0]["headers"]
    assert {r["host"] for r in github.requests} <= {mirror.API_HOST, mirror.ASSET_HOST}  # no new destination


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.example.test/release.json.sig",
        f"http://{mirror.ASSET_HOST}{SIGNED}&asset=sig",
        f"https://{mirror.ASSET_HOST}:8443{SIGNED}&asset=sig",
        f"https://user@{mirror.ASSET_HOST}{SIGNED}&asset=sig",
    ],
)
def test_a_signature_redirect_anywhere_else_is_refused_and_nothing_is_stored(configured, key, location):
    github, skopeo = configured
    body = body_of(release_json(()))
    github.serve(body, sig=key.sign(body), sig_location=location)
    row = make_release()
    with pytest.raises(mirror.MirrorError, match="redirect"):
        mirroring.run(row.pk)
    assert not any(r["host"] not in (mirror.API_HOST, mirror.ASSET_HOST) for r in github.requests)
    row.refresh_from_db()
    assert row.release_json is None and row.release_json_sha256 == "" and skopeo.calls == []


def test_a_second_signature_redirect_is_not_followed(configured, key):
    github, _ = configured
    body = body_of(release_json(()))
    github.serve(body, sig=key.sign(body))
    github.routes[(mirror.ASSET_HOST, f"{SIGNED}&asset=sig")] = mirror_answer(302, f"https://{mirror.ASSET_HOST}/x")
    with pytest.raises(mirror.MirrorError, match="redirect"):
        mirroring.run(make_release().pk)


def mirror_answer(status, location=None, body=b""):
    return Answer(status, body, location)


def _sig_asset(size, *, asset_id=ASSET_ID + SIG_ID_OFFSET):
    return {"name": "release.json.sig", "id": asset_id, "size": size}


@pytest.mark.parametrize(
    ("extra", "code"),
    [
        ([_sig_asset(mirror.MAX_SIGNATURE + 1)], "signature_too_large"),
        ([_sig_asset(10), _sig_asset(10)], "bad_signature_asset"),  # a second asset of the same name
        ([_sig_asset(0)], "bad_signature_asset"),
        ([_sig_asset(10, asset_id="1")], "bad_signature_asset"),
    ],
)
def test_an_unusable_signature_asset_stops_the_run_before_any_copy(configured, key, extra, code):
    github, skopeo = configured
    body = body_of(release_json(()))
    github.serve(body, assets=[{"name": "release.json", "id": ASSET_ID, "size": len(body)}, *extra])
    row = make_release()
    with pytest.raises(mirror.MirrorError, match=code):
        mirroring.run(row.pk)
    row.refresh_from_db()
    assert row.release_json is None and skopeo.calls == [] and row.mirror_state == MirrorState.FAILED


def test_the_release_json_bound_is_deploy_shs_one_mib(configured):
    github, _ = configured
    assert mirror.MAX_RELEASE_JSON == 1048576 and mirror.MAX_SIGNATURE == 16384
    body = body_of(release_json(()))
    github.serve(body, assets=[{"name": "release.json", "id": ASSET_ID, "size": 1048577}])
    with pytest.raises(mirror.MirrorError, match="release_json_too_large"):
        mirroring.run(make_release().pk)


def test_a_signature_of_another_size_than_the_listing_is_refused(configured, key):
    github, _ = configured
    body = body_of(release_json(()))
    sig = key.sign(body)
    github.serve(body, sig=sig)
    github.routes[(mirror.ASSET_HOST, f"{SIGNED}&asset=sig")] = mirror_answer(200, body=sig + b"x")
    row = make_release()
    with pytest.raises(mirror.MirrorError, match="bad_response"):
        mirroring.run(row.pk)
    row.refresh_from_db()
    assert row.release_json is None


def test_a_malformed_release_signers_setting_stops_the_run(configured, monkeypatch):
    github, skopeo = configured
    monkeypatch.setenv(release_signature.SIGNERS_ENV, "edtech-release ssh-rsa sentinel-not-a-key")
    github.serve(body_of(release_json(())))
    with pytest.raises(mirror.MirrorError, match="not_configured"):
        mirroring.run(make_release().pk)
    assert github.requests == [] and skopeo.calls == []


# --- the signature, with the key pinned ------------------------------------------------------------------------------


def test_a_pair_that_does_not_verify_is_fetched_once_more_then_fails_as_a_warning(configured, key, no_pause):
    github, skopeo = configured
    body = body_of(release_json(()))
    github.serve(body, sig=TestKey().sign(body))  # another key: never verifies
    row = make_release()
    with pytest.raises(mirror.MirrorError, match="release_signature_mismatch"):
        mirroring.run(row.pk)
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert listing_reads(github) == 2 and no_pause == [mirroring.SIGNATURE_RETRY_SECONDS]
    row.refresh_from_db()
    assert row.release_json is None and row.release_json_sha256 == "" and row.mirror_state == MirrorState.FAILED
    assert skopeo.calls == [] and not open_alerts(mirroring.REFUSED_ALERT)  # never the integrity alert
    (warning,) = open_alerts(mirroring.FAILED_ALERT)
    assert warning.severity == "warning" and "release_signature_mismatch" in warning.text


def test_the_upload_race_resolves_on_the_second_fetch(configured, key, monkeypatch):
    """build-client uploads release.json then the .sig: the first fetch sees the new file beside the old signature,
    the second (after the pause) the new pair."""
    github, _ = configured
    body = body_of(release_json(()))
    github.serve(body, sig=key.sign(b"the previous release.json\n"))
    monkeypatch.setattr(mirroring.time, "sleep", lambda seconds: github.serve(body, sig=key.sign(body)))
    row = make_release()
    mirroring.run(row.pk)
    row.refresh_from_db()
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert row.release_signature == SignatureState.VERIFIED and listing_reads(github) == 2


# --- a re-mirror: a changed signature ---------------------------------------------------------------------------------


def _mirrored(github, key, data=None, *, sig=True) -> tuple[Release, bytes]:
    body = body_of(data or release_json(()))
    github.serve(body, sig=key.sign(body) if sig else None)
    row = make_release()
    mirroring.run(row.pk)
    return row, body


def test_a_new_signature_of_the_same_file_that_verifies_is_accepted_and_audited(configured, key):
    github, _ = configured
    row, body = _mirrored(github, key)
    row.refresh_from_db()
    old_sig = bytes(row.release_json_sig)
    new_sig = TestKeyFor(key).resign(body)  # Ed25519 is deterministic: the same key's signature, other bytes
    github.serve(body, sig=new_sig)
    mirroring.run(row.pk)
    row.refresh_from_db()
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert bytes(row.release_json_sig) == new_sig
    (event,) = events("releases.release_json_resigned")
    assert event.details["change"] == "replaced"
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert event.details["old_sig_sha256"] == hashlib.sha256(old_sig).hexdigest()
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert event.details["new_sig_sha256"] == hashlib.sha256(new_sig).hexdigest()


class TestKeyFor:
    """Another valid signature by the same key over the same bytes (the armor wrapped at another width): what a
    re-sign looks like byte-wise."""

    __test__ = False

    def __init__(self, key: TestKey):
        self.key = key

    def resign(self, body: bytes) -> bytes:
        lines = self.key.sign(body).decode().splitlines()
        encoded = "".join(lines[1:-1])
        rewrapped = [encoded[i : i + 64] for i in range(0, len(encoded), 64)]
        return ("\n".join([lines[0], *rewrapped, lines[-1]]) + "\n").encode()


def test_a_signature_where_there_was_none_is_accepted_if_it_verifies(configured, key):
    github, _ = configured
    row, body = _mirrored(github, key, sig=False)
    github.serve(body, sig=key.sign(body))
    mirroring.run(row.pk)
    row.refresh_from_db()
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert row.release_signature == SignatureState.VERIFIED and row.release_json_sig is not None
    assert events("releases.release_json_resigned")[0].details["change"] == "added"


def test_a_changed_signature_that_does_not_verify_is_refused_and_the_stored_pair_kept(configured, key, no_pause):
    github, _ = configured
    row, body = _mirrored(github, key)
    row.refresh_from_db()
    stored = bytes(row.release_json_sig)
    github.serve(body, sig=TestKey().sign(body))
    with pytest.raises(mirror.MirrorError, match="release_signature_mismatch"):
        mirroring.run(row.pk)
    row.refresh_from_db()
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert bytes(row.release_json_sig) == stored and row.release_signature == SignatureState.VERIFIED
    assert not events("releases.release_json_resigned") and not open_alerts(mirroring.REFUSED_ALERT)


def test_without_the_key_a_changed_signature_is_refused_critical(configured, monkeypatch):
    github, _ = configured
    monkeypatch.delenv(release_signature.SIGNERS_ENV, raising=False)
    body = body_of(release_json(()))
    github.serve(body, sig=TestKey().sign(body))
    row = make_release()
    mirroring.run(row.pk)
    github.serve(body, sig=TestKey().sign(body))
    with pytest.raises(mirroring.Refused, match="release_signature_changed"):
        mirroring.run(row.pk)
    assert open_alerts(mirroring.REFUSED_ALERT)[0].severity == "critical"


def test_a_signature_that_went_away_is_a_signature_failure_and_never_removes_the_stored_one(configured, key, no_pause):
    """With the key pinned, a .sig gone from a release that had one is fetched once more, then counted as a failure
    (the upload race, a warning): never a success that would reset the count."""
    github, _ = configured
    row, body = _mirrored(github, key)
    row.refresh_from_db()
    stored = bytes(row.release_json_sig)
    github.serve(body)  # the .sig deleted
    with pytest.raises(mirror.MirrorError, match=mirroring.SIGNATURE_MISMATCH):
        mirroring.run(row.pk)
    row.refresh_from_db()
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert bytes(row.release_json_sig) == stored and row.release_signature == SignatureState.VERIFIED
    assert row.signature_failures == 1 and listing_reads(github) == 3


def test_without_the_key_a_signature_that_went_away_keeps_the_stored_one(configured, monkeypatch):
    github, _ = configured
    signer = TestKey()
    body = body_of(release_json(()))
    github.serve(body, sig=signer.sign(body))
    monkeypatch.delenv(release_signature.SIGNERS_ENV, raising=False)
    row = make_release()
    mirroring.run(row.pk)
    row.refresh_from_db()
    stored = bytes(row.release_json_sig)
    github.serve(body)
    mirroring.run(row.pk)
    row.refresh_from_db()
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert bytes(row.release_json_sig) == stored and row.release_signature == SignatureState.UNVERIFIED


def test_a_release_mirrored_before_the_pair_was_stored_gets_it_on_the_next_run(configured, key):
    github, _ = configured
    body = body_of(release_json(()))
    github.serve(body, sig=key.sign(body))
    row = make_release(release_json_sha256=hashlib.sha256(body).hexdigest(), mirror_state=MirrorState.MIRRORED)
    mirroring.run(row.pk)
    row.refresh_from_db()
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert bytes(row.release_json) == body and row.release_signature == SignatureState.VERIFIED
    assert not events("releases.release_json_resigned")


# --- a re-mirror: a re-published release.json (the platform's build-client) -----------------------------------------


def test_an_added_client_signed_with_the_key_is_accepted_audited_and_its_images_mirrored(configured, key):
    github, skopeo = configured
    make_client(slug="client-a")
    make_client(slug="client-b")
    first = with_skipped(release_json(("client-a",)), "client-b")
    row, old_body = _mirrored(github, key, first)
    second = copy.deepcopy(first)
    second["images"]["clients"]["client-b"] = client_entry("client-b")
    second["skipped_clients"] = []
    new_body = body_of(second)
    github.serve(new_body, sig=key.sign(new_body))
    skopeo.calls.clear()
    outcome = mirroring.run(row.pk)
    assert (outcome.copied, outcome.present) == (2, 3)  # only client-b's two images are new
    row.refresh_from_db()
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert bytes(row.release_json) == new_body and row.release_json_sha256 == hashlib.sha256(new_body).hexdigest()
    repositories = set(ReleaseImage.objects.filter(release=row).values_list("repository", flat=True))
    assert {"edtech/edtech-frontend-client-b", "edtech/edtech-dashboard-client-b"} <= repositories
    (event,) = events("releases.release_json_changed")
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert event.details == {
        "release_id": str(row.pk),
        "tag": TAG,
        "old_sha256": hashlib.sha256(old_body).hexdigest(),
        "new_sha256": hashlib.sha256(new_body).hexdigest(),
        "slug": "client-b",
        "change": "added",
        "old_digests": [],
        "new_digests": [dig("frontend-client-b"), dig("dashboard-client-b")],
    }
    assert not open_alerts(mirroring.REBUILT_ALERT) and not open_alerts(mirroring.REFUSED_ALERT)


def test_a_replaced_client_is_accepted_with_a_warning_and_the_old_and_new_digests(configured, key):
    """client-x is not one of the panel's clients, so nothing of it is copied: the pair and the audit only."""
    github, _ = configured
    first = release_json(("client-x",))
    row, _ = _mirrored(github, key, first)
    second = copy.deepcopy(first)
    second["images"]["clients"]["client-x"] = client_entry("client-x", "client-x-rebuilt")
    new_body = body_of(second)
    github.serve(new_body, sig=key.sign(new_body))
    mirroring.run(row.pk)
    row.refresh_from_db()
    assert bytes(row.release_json) == new_body
    (event,) = events("releases.release_json_changed")
    assert event.details["change"] == "replaced" and event.details["slug"] == "client-x"
    assert event.details["old_digests"] == [dig("frontend-client-x"), dig("dashboard-client-x")]
    assert event.details["new_digests"] == [dig("frontend-client-x-rebuilt"), dig("dashboard-client-x-rebuilt")]
    (warning,) = open_alerts(mirroring.REBUILT_ALERT)
    assert warning.severity == "warning" and "client-x" in warning.text


def _rebuilt(github, key, *, others=()):
    """client-a (and ``others``) mirrored, then re-published with client-a rebuilt (new digests), signed with the
    key."""
    for slug in ("client-a", *others):
        make_client(slug=slug)
    first = release_json(("client-a", *others))
    row, old_body = _mirrored(github, key, first)
    second = copy.deepcopy(first)
    second["images"]["clients"]["client-a"] = client_entry("client-a", "client-a-rebuilt")
    new_body = body_of(second)
    github.serve(new_body, sig=key.sign(new_body))
    return row, old_body


def test_a_verified_rebuild_of_a_mirrored_client_is_refused_as_a_warning_that_someone_must_act(configured, key):
    """Rule 3 holds (Zot keeps the version tag on the old digest: never overwritten, nothing of the new pair stored),
    but a verified one-client rebuild is the platform's normal flow: a WARNING, never the integrity alert."""
    github, skopeo = configured
    row, old_body = _rebuilt(github, key)
    with pytest.raises(mirroring.Refused, match=mirroring.REBUILT_NEEDS_ACTION) as caught:
        mirroring.run(row.pk)
    assert caught.value.repository == "edtech/edtech-frontend-client-a" and not caught.value.integrity
    row.refresh_from_db()
    assert bytes(row.release_json) == old_body and not events("releases.release_json_changed")
    assert row.mirror_state == MirrorState.REFUSED
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert ReleaseImage.objects.get(release=row, repository="edtech/edtech-frontend-client-a").digest == dig(
        "frontend-client-a"
    )
    assert skopeo.registry[("edtech/edtech-frontend-client-a", TAG)] == dig("frontend-client-a")
    assert not open_alerts(mirroring.REFUSED_ALERT)
    (warning,) = open_alerts(mirroring.REBUILT_ALERT)
    assert warning.severity == "warning" and "rebuilt" in warning.text and "keeps the old image" in warning.text
    (event,) = events("release.mirror_refused")[-1:]
    assert event.details["refusal"] == mirroring.REBUILT_NEEDS_ACTION and event.details["integrity"] is False


def test_any_other_tag_conflict_during_a_rebuild_stays_critical(configured, key):
    """The rebuilt client is not the obstacle: another repository's tag holds another digest."""
    github, skopeo = configured
    row, _ = _rebuilt(github, key)
    skopeo.registry[("edtech/edtech-backend", TAG)] = dig("someone-else")
    with pytest.raises(mirroring.Refused, match="tag_exists"):
        mirroring.run(row.pk)
    assert open_alerts(mirroring.REFUSED_ALERT)[0].severity == "critical"
    assert not open_alerts(mirroring.REBUILT_ALERT)


@pytest.mark.parametrize(
    "held",
    [
        dig("tampered"),  # a digest the panel never mirrored
        dig("dashboard-client-a"),  # one of the old release.json's digests, but not the one stored for this repository
    ],
)
def test_an_unexpected_digest_on_the_rebuilt_clients_tag_stays_critical(configured, key, held):
    """Only the very image the panel mirrored for that repository makes the warning: anything else on the tag may be
    a tampered registry."""
    github, skopeo = configured
    row, _ = _rebuilt(github, key)
    skopeo.registry[("edtech/edtech-frontend-client-a", TAG)] = held
    with pytest.raises(mirroring.Refused, match="tag_exists"):
        mirroring.run(row.pk)
    assert open_alerts(mirroring.REFUSED_ALERT)[0].severity == "critical"
    assert not open_alerts(mirroring.REBUILT_ALERT)


def test_the_rebuilt_clients_other_image_is_still_checked_after_its_warning(configured, key):
    github, skopeo = configured
    row, _ = _rebuilt(github, key)
    skopeo.registry[("edtech/edtech-dashboard-client-a", TAG)] = dig("tampered")
    with pytest.raises(mirroring.Refused, match="tag_exists") as caught:
        mirroring.run(row.pk)
    assert caught.value.repository == "edtech/edtech-dashboard-client-a"
    assert open_alerts(mirroring.REFUSED_ALERT)[0].severity == "critical"
    assert not open_alerts(mirroring.REBUILT_ALERT)


def test_a_rebuild_warning_never_hides_a_tag_conflict_of_a_client_sorted_after_it(configured, key):
    github, skopeo = configured
    row, _ = _rebuilt(github, key, others=("client-b",))
    skopeo.registry[("edtech/edtech-frontend-client-b", TAG)] = dig("tampered")
    with pytest.raises(mirroring.Refused, match="tag_exists") as caught:
        mirroring.run(row.pk)
    assert caught.value.repository == "edtech/edtech-frontend-client-b"
    assert open_alerts(mirroring.REFUSED_ALERT)[0].severity == "critical"
    assert not open_alerts(mirroring.REBUILT_ALERT)


def test_a_tag_conflict_without_a_rebuild_stays_critical(configured, key):
    github, skopeo = configured
    make_client(slug="client-a")
    row, _ = _mirrored(github, key, release_json(("client-a",)))
    skopeo.registry[("edtech/edtech-frontend-client-a", TAG)] = dig("someone-else")
    with pytest.raises(mirroring.Refused, match="tag_exists"):
        mirroring.run(row.pk)
    assert open_alerts(mirroring.REFUSED_ALERT)[0].severity == "critical"
    assert not open_alerts(mirroring.REBUILT_ALERT)


# --- a signature that keeps failing ----------------------------------------------------------------------------------


def test_a_signature_failing_on_three_runs_in_a_row_is_critical_and_a_success_resets_the_count(
    configured, key, no_pause
):
    github, _ = configured
    body = body_of(release_json(()))
    github.serve(body, sig=TestKey().sign(body))  # never verifies with the pinned key
    row = make_release()
    for run_number in (1, 2):
        with pytest.raises(mirror.MirrorError, match=mirroring.SIGNATURE_MISMATCH):
            mirroring.run(row.pk)
        row.refresh_from_db()
        # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
        assert row.signature_failures == run_number and not open_alerts(mirroring.REFUSED_ALERT)
        assert open_alerts(mirroring.FAILED_ALERT)[0].severity == "warning"  # the upload race: a warning
    with pytest.raises(mirror.MirrorError, match=mirroring.SIGNATURE_MISMATCH):
        mirroring.run(row.pk)
    (critical,) = open_alerts(mirroring.REFUSED_ALERT)
    assert critical.severity == "critical" and "3 mirror runs in a row" in critical.text
    with pytest.raises(mirror.MirrorError):
        mirroring.run(row.pk)  # a fourth: the same alert, seen again, never a second one nor silence
    (again,) = open_alerts(mirroring.REFUSED_ALERT)
    assert again.pk == critical.pk
    row.refresh_from_db()
    assert row.signature_failures == 4
    github.serve(body, sig=key.sign(body))  # the pair verifies again
    mirroring.run(row.pk)
    row.refresh_from_db()
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert row.signature_failures == 0 and row.release_signature == SignatureState.VERIFIED


def test_the_count_starts_again_after_a_success(configured, key, no_pause):
    github, _ = configured
    body = body_of(release_json(()))
    row = make_release()
    for _ in range(2):
        github.serve(body, sig=TestKey().sign(body))
        with pytest.raises(mirror.MirrorError):
            mirroring.run(row.pk)
    github.serve(body, sig=key.sign(body))
    mirroring.run(row.pk)
    for _ in range(2):
        github.serve(body, sig=TestKey().sign(body))
        with pytest.raises(mirror.MirrorError):
            mirroring.run(row.pk)
    row.refresh_from_db()
    assert row.signature_failures == 2 and not open_alerts(mirroring.REFUSED_ALERT)


def test_a_deleted_signature_between_failures_never_resets_the_count(configured, key, no_pause):
    """fail, fail, the .sig deleted, fail: critical (the deleted .sig is no success that ends the run of failures)."""
    github, _ = configured
    row, body = _mirrored(github, key)
    for _ in range(2):
        github.serve(body, sig=TestKey().sign(body))
        with pytest.raises(mirror.MirrorError, match=mirroring.SIGNATURE_MISMATCH):
            mirroring.run(row.pk)
    github.serve(body)  # the .sig deleted
    with pytest.raises(mirror.MirrorError, match=mirroring.SIGNATURE_MISMATCH):
        mirroring.run(row.pk)
    row.refresh_from_db()
    assert row.signature_failures == 3
    github.serve(body, sig=TestKey().sign(body))
    with pytest.raises(mirror.MirrorError, match=mirroring.SIGNATURE_MISMATCH):
        mirroring.run(row.pk)
    (critical,) = open_alerts(mirroring.REFUSED_ALERT)
    assert critical.severity == "critical"
    row.refresh_from_db()
    assert row.signature_failures == 4


def test_the_comparison_is_of_parsed_json_not_bytes(configured, key):
    github, _ = configured
    first = release_json(())
    row, _ = _mirrored(github, key, first)
    second = copy.deepcopy(first)
    second["images"]["clients"]["client-x"] = client_entry("client-x")
    # re-serialised another way: other indentation, other key order
    new_body = (json.dumps(dict(reversed(list(second.items()))), indent=4) + "\n").encode()
    github.serve(new_body, sig=key.sign(new_body))
    mirroring.run(row.pk)
    assert events("releases.release_json_changed")[0].details["change"] == "added"


def _changed(first: dict, how) -> dict:
    second = copy.deepcopy(first)
    how(second)
    return second


ANY_OTHER_CHANGE = [
    ("backend", lambda d: d["images"]["backend"].update(entry("backend", "edtech-backend", dig("backend-2")))),
    ("git_sha", lambda d: d.update(git_sha="c" * 40)),
    ("changelog", lambda d: d.update(changelog_markdown="another text")),
    ("new top-level field", lambda d: d.update(signed_at="2026-12-09")),
    ("two clients", lambda d: d["images"]["clients"].update(**{"client-x": client_entry("client-x"),
                                                                 "client-y": client_entry("client-y")})),
    ("a client removed", lambda d: d["images"]["clients"].pop("client-a")),
    ("another skipped entry lost", lambda d: (d["images"]["clients"].update(**{"client-x": client_entry("client-x")}),
                                              d.update(skipped_clients=[]))),
    ("nothing but skipped_clients", lambda d: d.update(skipped_clients=[{"client": "client-z", "reason": "x"}])),
    ("an image key besides clients", lambda d: d["images"].update(extra={"app": "x"})),
]  # fmt: skip


@pytest.mark.parametrize("how", [how for _, how in ANY_OTHER_CHANGE], ids=[name for name, _ in ANY_OTHER_CHANGE])
def test_any_other_change_is_refused_critical_even_when_signed(configured, key, how):
    github, skopeo = configured
    first = with_skipped(release_json(("client-a",)), "client-q")
    row, old_body = _mirrored(github, key, first)
    second = _changed(first, how)
    new_body = body_of(second)
    github.serve(new_body, sig=key.sign(new_body))
    skopeo.calls.clear()
    with pytest.raises(mirroring.Refused, match="release_json_changed"):
        mirroring.run(row.pk)
    row.refresh_from_db()
    assert bytes(row.release_json) == old_body and skopeo.calls == []
    assert open_alerts(mirroring.REFUSED_ALERT)[0].severity == "critical"


def test_a_skipped_client_built_later_loses_only_its_own_entry(configured, key):
    github, _ = configured
    first = with_skipped(release_json(()), "client-x", "client-q")
    row, _ = _mirrored(github, key, first)
    second = copy.deepcopy(first)
    second["images"]["clients"]["client-x"] = client_entry("client-x")
    second["skipped_clients"] = [s for s in second["skipped_clients"] if s["client"] != "client-x"]
    new_body = body_of(second)
    github.serve(new_body, sig=key.sign(new_body))
    mirroring.run(row.pk)
    assert events("releases.release_json_changed")[0].details["slug"] == "client-x"


def test_without_the_key_any_change_is_refused_critical(configured, monkeypatch):
    github, _ = configured
    monkeypatch.delenv(release_signature.SIGNERS_ENV, raising=False)
    first = release_json(())
    body = body_of(first)
    github.serve(body, sig=TestKey().sign(body))
    row = make_release()
    mirroring.run(row.pk)
    second = _changed(first, lambda d: d["images"]["clients"].update(**{"client-x": client_entry("client-x")}))
    new_body = body_of(second)
    github.serve(new_body, sig=TestKey().sign(new_body))
    with pytest.raises(mirroring.Refused, match="release_json_changed"):
        mirroring.run(row.pk)
    assert open_alerts(mirroring.REFUSED_ALERT)[0].severity == "critical"


def test_the_clobber_race_on_a_change_is_retried_then_a_warning_never_accepted_or_critical(configured, key, no_pause):
    """A new release.json beside the old .sig: it does not verify, so it is fetched again; still so, the run fails
    as ``release_signature_mismatch`` (warning), never accepted and never the critical alert."""
    github, _ = configured
    first = release_json(())
    row, old_body = _mirrored(github, key, first)
    row.refresh_from_db()
    old_sig = bytes(row.release_json_sig)
    second = _changed(first, lambda d: d["images"]["clients"].update(**{"client-x": client_entry("client-x")}))
    github.serve(body_of(second), sig=old_sig)
    with pytest.raises(mirror.MirrorError, match="release_signature_mismatch"):
        mirroring.run(row.pk)
    row.refresh_from_db()
    assert bytes(row.release_json) == old_body and listing_reads(github) == 3  # the first run, then two
    assert not open_alerts(mirroring.REFUSED_ALERT) and open_alerts(mirroring.FAILED_ALERT)
    assert not events("releases.release_json_changed")


def test_a_changed_file_with_no_signature_while_the_key_is_pinned_is_the_race_too(configured, key, no_pause):
    github, _ = configured
    first = release_json(())
    row, _ = _mirrored(github, key, first)
    second = _changed(first, lambda d: d["images"]["clients"].update(**{"client-x": client_entry("client-x")}))
    github.serve(body_of(second))
    with pytest.raises(mirror.MirrorError, match="release_signature_mismatch"):
        mirroring.run(row.pk)
    assert not open_alerts(mirroring.REFUSED_ALERT)


def test_a_change_to_a_release_mirrored_before_the_pair_was_stored_is_refused(configured, key):
    """Nothing to compare with: the old bytes were never stored."""
    github, _ = configured
    second = release_json(("client-x",))
    body = body_of(second)
    github.serve(body, sig=key.sign(body))
    row = make_release(release_json_sha256="1" * 64, mirror_state=MirrorState.MIRRORED)
    with pytest.raises(mirroring.Refused, match="release_json_changed"):
        mirroring.run(row.pk)


# --- client_change, directly -----------------------------------------------------------------------------------------


def test_client_change_names_the_one_slug_and_its_kind():
    first = with_skipped(release_json(("client-a",)), "client-b")
    added = copy.deepcopy(first)
    added["images"]["clients"]["client-b"] = client_entry("client-b")
    added["skipped_clients"] = []
    change = mirroring.client_change(body_of(first), body_of(added))
    assert (change.slug, change.kind, change.old_digests) == ("client-b", "added", ())
    replaced = copy.deepcopy(first)
    replaced["images"]["clients"]["client-a"] = client_entry("client-a", "rebuilt")
    change = mirroring.client_change(body_of(first), body_of(replaced))
    assert (change.slug, change.kind) == ("client-a", "replaced")
    assert change.new_digests == (dig("frontend-rebuilt"), dig("dashboard-rebuilt"))


@pytest.mark.parametrize("new", [b"not json", b"[]", b'{"schema": 1, "images": []}', b'{"a": NaN}'])
def test_client_change_refuses_what_is_not_a_release_json(new):
    with pytest.raises(mirroring.Refused):
        mirroring.client_change(body_of(release_json(())), new)


def test_identical_files_are_no_one_slug_change():
    with pytest.raises(mirroring.Refused, match="release_json_changed"):
        mirroring.client_change(body_of(release_json(())), body_of(release_json(())))


# --- never logged -----------------------------------------------------------------------------------------------------


def test_the_pair_is_never_logged_audited_or_in_an_error(configured, key, caplog, no_pause):
    caplog.set_level(logging.DEBUG)
    github, _ = configured
    data = release_json(())
    data["changelog_markdown"] = "sentinel-changelog-text"
    body = body_of(data)
    sig = key.sign(body)
    github.serve(body, sig=sig)
    row = make_release()
    mirroring.run(row.pk)
    github.serve(body, sig=TestKey().sign(body))
    with pytest.raises(mirror.MirrorError) as caught:
        mirroring.run(row.pk)
    stored = json.dumps([event.details for event in AuditEvent.objects.all()])
    sig_line = sig.decode().splitlines()[1]
    for text in (caplog.text, stored, str(caught.value), repr(mirror.Pair(body, sig))):
        assert "sentinel-changelog-text" not in text and sig_line not in text
    assert not any("sentinel" in alert.text for alert in Alert.objects.all())
