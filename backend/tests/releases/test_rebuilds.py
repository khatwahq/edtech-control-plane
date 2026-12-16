# ruff: noqa: F811  (the fixtures of test_mirror_pair.py and tests/remote, imported by name, are parameters here)
"""GAP 8b: a client's images rebuilt under the same version (the platform's build-client re-publishes release.json with
ONE client's frontend and dashboard digests changed, signed with the release key). The mirror keeps the version tag
immutable and copies the new images under ``<version>-r<N>``; the release keeps its pair (what every deploy sends)
until an Owner accepts the rebuild (releases.rebuilds), after which deploys send the new verified pair.

GitHub and skopeo are faked exactly as in test_mirror.py / test_mirror_pair.py (their fakes and fixtures); the SSH
transport as in tests/remote (its fake records stdin, nothing connects). Every key is generated in the test."""

from __future__ import annotations

import copy
import hashlib
import json
import uuid

import pytest
from django.utils import timezone

from audit.models import AuditEvent
from deployments.models import DeployJob
from notifications.models import Alert
from releases import mirror, mirroring, rebuilds, release_signature
from releases.models import MirrorState, Release, ReleaseImage, ReleaseRebuild, SignatureState
from remote import services as remote
from tests.fleet.conftest import make_client
from tests.remote.conftest import add_key, fake, ready_server, ssh_kek  # noqa: F401  (fixtures)

from .conftest import sign_in
from .signing import TestKey
from .test_mirror import TAG, dig, make_release, release_json
from .test_mirror_pair import _mirrored, body_of, client_entry, configured, key, no_pause  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db
DERIVED = f"{TAG}-r1"
FRONTEND, DASHBOARD = "edtech/edtech-frontend-client-a", "edtech/edtech-dashboard-client-a"
PASSWORD = b"Test-Only-Registry-Pw-0123456789"


def events(action: str) -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))


def open_alerts(kind: str) -> list[Alert]:
    return list(Alert.objects.filter(kind=kind, resolved_at__isnull=True))


def rebuilt_data(first: dict, name: str = "client-a-rebuilt", slug: str = "client-a") -> dict:
    second = copy.deepcopy(first)
    second["images"]["clients"][slug] = client_entry(slug, name)
    return second


def setup_rebuild(github, key, *, others=(), name="client-a-rebuilt"):
    """client-a (and ``others``) mirrored, then GitHub serves release.json re-published with client-a rebuilt."""
    for slug in ("client-a", *others):
        make_client(slug=slug)
    first = release_json(("client-a", *others))
    row, old_body = _mirrored(github, key, first)
    new_body = body_of(rebuilt_data(first, name))
    github.serve(new_body, sig=key.sign(new_body))
    return row, old_body, new_body, first


def copies_to(skopeo, tag: str) -> list[tuple[str, str]]:
    found = []
    for call in skopeo.copies():
        repository, target_tag = skopeo._target(call["argv"][-1])
        if target_tag == tag:
            found.append((repository, target_tag))
    return found


# --- the mirror: a verified rebuild goes under the derived tag, pending ----------------------------------------------


def test_a_verified_rebuild_is_mirrored_under_the_derived_tag_and_waits_for_an_owner(configured, key):
    github, skopeo = configured
    row, old_body, new_body, _ = setup_rebuild(github, key)
    skopeo.calls.clear()
    outcome = mirroring.run(row.pk)
    # the new images under v1.2.0-r1, the version tag untouched
    assert skopeo.registry[(FRONTEND, DERIVED)] == dig("frontend-client-a-rebuilt")
    assert skopeo.registry[(DASHBOARD, DERIVED)] == dig("dashboard-client-a-rebuilt")
    assert skopeo.registry[(FRONTEND, TAG)] == dig("frontend-client-a")
    assert skopeo.registry[(DASHBOARD, TAG)] == dig("dashboard-client-a")
    assert copies_to(skopeo, TAG) == [] and outcome.copied == 2
    # the release keeps the pair every deploy sends, and its image rows
    row.refresh_from_db()
    assert bytes(row.release_json) == old_body and row.mirror_state == MirrorState.MIRRORED
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert row.release_json_sha256 == hashlib.sha256(old_body).hexdigest()
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert ReleaseImage.objects.get(release=row, repository=FRONTEND).digest == dig("frontend-client-a")
    (rebuild,) = ReleaseRebuild.objects.filter(release=row)
    assert (rebuild.state, rebuild.number, rebuild.tag, rebuild.slug) == ("pending", 1, DERIVED, "client-a")
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert (rebuild.old_frontend_digest, rebuild.old_dashboard_digest) == (
        dig("frontend-client-a"),
        dig("dashboard-client-a"),
    )
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert (rebuild.new_frontend_digest, rebuild.new_dashboard_digest) == (
        dig("frontend-client-a-rebuilt"),
        dig("dashboard-client-a-rebuilt"),
    )
    assert bytes(rebuild.release_json) == new_body and release_signature.verify(
        key.public, new_body, bytes(rebuild.release_json_sig)
    )
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert rebuild.base_sha256 == hashlib.sha256(old_body).hexdigest()
    (event,) = events("releases.client_rebuild_mirrored")
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert event.details == {
        "release_id": str(row.pk),
        "tag": TAG,
        "slug": "client-a",
        "rebuild_id": str(rebuild.pk),
        "number": 1,
        "derived_tag": DERIVED,
        "old_sha256": hashlib.sha256(old_body).hexdigest(),
        "new_sha256": hashlib.sha256(new_body).hexdigest(),
        "repositories": [FRONTEND, DASHBOARD],
        "old_digests": [dig("frontend-client-a"), dig("dashboard-client-a")],
        "new_digests": [dig("frontend-client-a-rebuilt"), dig("dashboard-client-a-rebuilt")],
    }
    (warning,) = open_alerts(mirroring.REBUILD_ALERT)
    assert warning.severity == "warning" and warning.audience == "owners" and warning.link == "/releases"
    expected = f"Client client-a's images were rebuilt: accept, then deploy {TAG} to its servers again."
    assert warning.text.startswith(expected)
    assert not open_alerts(mirroring.REFUSED_ALERT) and not events("releases.release_json_changed")


def test_the_same_file_again_records_nothing_new(configured, key):
    github, skopeo = configured
    row, *_ = setup_rebuild(github, key)
    mirroring.run(row.pk)
    skopeo.calls.clear()
    outcome = mirroring.run(row.pk)
    assert outcome.copied == 0 and skopeo.copies() == []
    assert ReleaseRebuild.objects.filter(release=row).count() == 1
    assert len(events("releases.client_rebuild_mirrored")) == 1 and len(open_alerts(mirroring.REBUILD_ALERT)) == 1


def test_a_newer_rebuild_of_the_same_client_supersedes_the_pending_one(configured, key):
    github, skopeo = configured
    row, _, _, first = setup_rebuild(github, key)
    mirroring.run(row.pk)
    newer = body_of(rebuilt_data(first, "client-a-rebuilt-again"))
    github.serve(newer, sig=key.sign(newer))
    mirroring.run(row.pk)
    old, new = ReleaseRebuild.objects.filter(release=row).order_by("number")
    assert (old.state, new.state, new.number, new.tag) == ("superseded", "pending", 2, f"{TAG}-r2")
    assert old.superseded_at is not None and old.version == 2
    assert skopeo.registry[(FRONTEND, f"{TAG}-r2")] == dig("frontend-client-a-rebuilt-again")
    assert skopeo.registry[(FRONTEND, DERIVED)] == dig("frontend-client-a-rebuilt")  # never overwritten or deleted
    assert skopeo.registry[(FRONTEND, TAG)] == dig("frontend-client-a")
    (warning,) = open_alerts(mirroring.REBUILD_ALERT)
    assert warning.dedupe == mirroring.rebuild_dedupe(new)
    (event,) = events("releases.client_rebuild_superseded")
    assert event.details["rebuild_id"] == str(old.pk) and event.details["number"] == 1


def test_github_serving_the_stored_file_again_supersedes_the_pending_rebuild(configured, key):
    github, _ = configured
    row, old_body, _, _ = setup_rebuild(github, key)
    mirroring.run(row.pk)
    github.serve(old_body, sig=key.sign(old_body))
    mirroring.run(row.pk)
    assert ReleaseRebuild.objects.get(release=row).state == "superseded"
    assert not open_alerts(mirroring.REBUILD_ALERT)


@pytest.mark.parametrize("repository", [FRONTEND, DASHBOARD])
def test_the_version_tag_is_never_created_or_changed_by_a_rebuild(configured, key, repository):
    """The #101 review: the rebuilt client's recorded image missing from Zot is never filled with the NEW image under
    the version tag (nor the old one: a rebuild only checks it). Refused, critical, nothing recorded or copied."""
    github, skopeo = configured
    row, old_body, _, _ = setup_rebuild(github, key)
    del skopeo.registry[(repository, TAG)]
    skopeo.calls.clear()
    with pytest.raises(mirroring.Refused, match=mirroring.BASE_MISSING) as caught:
        mirroring.run(row.pk)
    assert caught.value.repository == repository and caught.value.integrity
    assert (repository, TAG) not in skopeo.registry and skopeo.copies() == []
    assert not ReleaseRebuild.objects.exists()
    row.refresh_from_db()
    assert bytes(row.release_json) == old_body and row.mirror_state == MirrorState.REFUSED
    assert open_alerts(mirroring.REFUSED_ALERT)[0].severity == "critical"


@pytest.mark.parametrize(
    "held",
    [
        dig("tampered"),  # a digest the panel never recorded
        dig("dashboard-client-a"),  # one of the old file's digests, but not this repository's
        dig("frontend-client-a-rebuilt"),  # the rebuild's own digest under the version tag
    ],
)
def test_an_unrecorded_digest_on_the_rebuilt_clients_version_tag_is_critical(configured, key, held):
    github, skopeo = configured
    row, *_ = setup_rebuild(github, key)
    skopeo.registry[(FRONTEND, TAG)] = held
    skopeo.calls.clear()
    with pytest.raises(mirroring.Refused, match="tag_exists") as caught:
        mirroring.run(row.pk)
    assert caught.value.repository == FRONTEND
    assert open_alerts(mirroring.REFUSED_ALERT)[0].severity == "critical"
    assert not ReleaseRebuild.objects.exists() and copies_to(skopeo, DERIVED) == []
    assert not open_alerts(mirroring.REBUILD_ALERT)


def test_an_orphan_derived_tag_with_other_images_is_skipped_never_overwritten(configured, key):
    """A run that died after copying and before recording its row leaves ``-r1`` with no row: a later, different
    rebuild takes the next free N, and the orphan stays as it is."""
    github, skopeo = configured
    row, *_ = setup_rebuild(github, key)
    skopeo.registry[(FRONTEND, DERIVED)] = dig("orphan")
    mirroring.run(row.pk)
    rebuild = ReleaseRebuild.objects.get(release=row)
    assert (rebuild.number, rebuild.tag) == (2, f"{TAG}-r2")
    assert skopeo.registry[(FRONTEND, f"{TAG}-r2")] == dig("frontend-client-a-rebuilt")
    assert skopeo.registry[(DASHBOARD, f"{TAG}-r2")] == dig("dashboard-client-a-rebuilt")
    assert skopeo.registry[(FRONTEND, DERIVED)] == dig("orphan") and (DASHBOARD, DERIVED) not in skopeo.registry
    assert not open_alerts(mirroring.REFUSED_ALERT)


def test_an_orphan_derived_tag_holding_these_very_images_is_reused(configured, key):
    github, skopeo = configured
    row, *_ = setup_rebuild(github, key)
    skopeo.registry[(FRONTEND, DERIVED)] = dig("frontend-client-a-rebuilt")  # the dead run copied one of the two
    outcome = mirroring.run(row.pk)
    assert ReleaseRebuild.objects.get(release=row).tag == DERIVED and outcome.copied == 1


def test_the_pending_rows_own_derived_tag_holding_another_digest_is_critical(configured, key):
    github, skopeo = configured
    row, *_ = setup_rebuild(github, key)
    mirroring.run(row.pk)
    skopeo.registry[(FRONTEND, DERIVED)] = dig("tampered")
    with pytest.raises(mirroring.Refused, match="tag_exists"):
        mirroring.run(row.pk)
    assert skopeo.registry[(FRONTEND, DERIVED)] == dig("tampered")
    assert open_alerts(mirroring.REFUSED_ALERT)[0].severity == "critical"


def test_any_other_tag_conflict_wins_and_nothing_new_is_copied(configured, key):
    """Every other image is checked first: the derived copies come last, so a refusal anywhere copies nothing."""
    github, skopeo = configured
    row, *_ = setup_rebuild(github, key, others=("client-b",))
    skopeo.registry[("edtech/edtech-frontend-client-b", TAG)] = dig("tampered")
    with pytest.raises(mirroring.Refused, match="tag_exists") as caught:
        mirroring.run(row.pk)
    assert caught.value.repository == "edtech/edtech-frontend-client-b"
    assert copies_to(skopeo, DERIVED) == [] and not ReleaseRebuild.objects.exists()


def test_a_panel_record_that_is_not_the_stored_pair_is_critical(configured, key):
    github, _ = configured
    row, *_ = setup_rebuild(github, key)
    ReleaseImage.objects.filter(release=row, repository=FRONTEND).update(digest=dig("tampered"))
    with pytest.raises(mirroring.Refused, match=mirroring.BASE_UNRECORDED):
        mirroring.run(row.pk)
    assert open_alerts(mirroring.REFUSED_ALERT)[0].severity == "critical" and not ReleaseRebuild.objects.exists()


def test_a_rebuild_that_does_not_verify_is_never_mirrored(configured, key, no_pause):
    github, skopeo = configured
    row, old_body, new_body, _ = setup_rebuild(github, key)
    github.serve(new_body, sig=TestKey().sign(new_body))  # another key
    skopeo.calls.clear()
    with pytest.raises(mirror.MirrorError, match=mirroring.SIGNATURE_MISMATCH):
        mirroring.run(row.pk)
    assert skopeo.calls == [] and not ReleaseRebuild.objects.exists()
    row.refresh_from_db()
    assert bytes(row.release_json) == old_body


def test_without_the_pinned_key_a_rebuild_is_refused_critical(configured, key, monkeypatch):
    github, skopeo = configured
    row, *_ = setup_rebuild(github, key)
    monkeypatch.delenv(release_signature.SIGNERS_ENV)
    with pytest.raises(mirroring.Refused, match="release_json_changed"):
        mirroring.run(row.pk)
    assert not ReleaseRebuild.objects.exists() and copies_to(skopeo, DERIVED) == []


def test_a_second_client_changed_on_top_of_a_pending_rebuild_waits_with_a_warning(configured, key):
    """One more client changed against the pending rebuild's file: ``rebuild_pending_blocks``, a warning. The release
    stays mirrored with its pair (every client's deploys go on); the newer file is not mirrored yet."""
    github, skopeo = configured
    row, old_body, _, first = setup_rebuild(github, key, others=("client-b",))
    mirroring.run(row.pk)
    both = body_of(rebuilt_data(rebuilt_data(first), "client-b-rebuilt", "client-b"))
    github.serve(both, sig=key.sign(both))
    skopeo.calls.clear()
    with pytest.raises(mirroring.Refused, match=mirroring.PENDING_BLOCKS) as caught:
        mirroring.run(row.pk)
    assert caught.value.integrity is False and skopeo.copies() == []
    row.refresh_from_db()
    assert row.mirror_state == MirrorState.MIRRORED and row.mirror_run_id is None
    assert bytes(row.release_json) == old_body and not row.integrity_alert
    assert ReleaseRebuild.objects.get(release=row).state == "pending"
    (alert,) = open_alerts(mirroring.REFUSED_ALERT)
    assert alert.severity == "warning" and "accepts the pending rebuild" in alert.text
    assert events("release.mirror_refused")[-1].details["refusal"] == mirroring.PENDING_BLOCKS


def test_after_the_pending_rebuild_is_accepted_the_newer_file_is_mirrored(configured, key, owner, clock):
    github, _ = configured
    row, _, _, first = setup_rebuild(github, key, others=("client-b",))
    mirroring.run(row.pk)
    both = body_of(rebuilt_data(rebuilt_data(first), "client-b-rebuilt", "client-b"))
    github.serve(both, sig=key.sign(both))
    with pytest.raises(mirroring.Refused, match=mirroring.PENDING_BLOCKS):
        mirroring.run(row.pk)
    assert accept(owner, clock, row, ReleaseRebuild.objects.get(release=row)).status_code == 200
    mirroring.run(row.pk)
    rebuild_b = ReleaseRebuild.objects.get(release=row, slug="client-b")
    assert (rebuild_b.state, rebuild_b.tag) == ("pending", DERIVED)
    assert not open_alerts(mirroring.REFUSED_ALERT)


def test_two_clients_changed_with_no_pending_rebuild_stay_critical(configured, key):
    github, _ = configured
    row, _, _, first = setup_rebuild(github, key, others=("client-b",))
    both = body_of(rebuilt_data(rebuilt_data(first), "client-b-rebuilt", "client-b"))
    github.serve(both, sig=key.sign(both))
    with pytest.raises(mirroring.Refused, match="release_json_changed"):
        mirroring.run(row.pk)
    row.refresh_from_db()
    assert row.mirror_state == MirrorState.REFUSED
    assert open_alerts(mirroring.REFUSED_ALERT)[0].severity == "critical"


# --- the Owner accepts -----------------------------------------------------------------------------------------------


@pytest.fixture
def pending(configured, key):
    github, _ = configured
    row, old_body, new_body, _ = setup_rebuild(github, key)
    mirroring.run(row.pk)
    rebuild = ReleaseRebuild.objects.get(release=row)
    return row, rebuild, old_body, new_body


def accept_path(release, rebuild) -> str:
    return f"/api/releases/{release.pk}/rebuilds/{rebuild.pk}/accept/"


def accept(actor, clock, release, rebuild, *, version=None, step_up=True):
    if step_up:
        actor.step_up(clock, rebuilds.PURPOSE)
    return actor.send("post", accept_path(release, rebuild), {"version": version or rebuild.version})


def test_an_owner_accepts_with_a_step_up_and_the_release_takes_the_new_pair(pending, owner, clock):
    row, rebuild, old_body, new_body = pending
    response = accept(owner, clock, row, rebuild)
    assert response.status_code == 200, response.content
    data = response.json()
    assert data["state"] == "accepted" and data["accepted_by"] == owner.user.email and data["version"] == 2
    row.refresh_from_db()
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert bytes(row.release_json) == new_body and bytes(row.release_json_sig) == bytes(rebuild.release_json_sig)
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert row.release_json_sha256 == hashlib.sha256(new_body).hexdigest()
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert row.release_signature == SignatureState.VERIFIED
    digests = dict(ReleaseImage.objects.filter(release=row).values_list("repository", "digest"))
    assert digests[FRONTEND] == dig("frontend-client-a-rebuilt")
    assert digests[DASHBOARD] == dig("dashboard-client-a-rebuilt")
    assert digests["edtech/edtech-backend"] == dig("backend")
    assert not open_alerts(mirroring.REBUILD_ALERT)
    (event,) = events("releases.client_rebuild_accepted")
    assert event.outcome == "success" and event.actor_id == owner.user.pk
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert event.details == {
        "release_id": str(row.pk),
        "tag": TAG,
        "slug": "client-a",
        "rebuild_id": str(rebuild.pk),
        "number": 1,
        "derived_tag": DERIVED,
        "old_sha256": hashlib.sha256(old_body).hexdigest(),
        "new_sha256": hashlib.sha256(new_body).hexdigest(),
        "old_digests": [dig("frontend-client-a"), dig("dashboard-client-a")],
        "new_digests": [dig("frontend-client-a-rebuilt"), dig("dashboard-client-a-rebuilt")],
    }


def test_after_acceptance_the_mirror_expects_the_client_under_the_derived_tag(pending, owner, clock, configured):
    """A later run of the (now stored) file: the client's images are checked under v1.2.0-r1; after a registry loss
    they go back there, never under the version tag."""
    _, skopeo = configured
    row, rebuild, *_ = pending
    assert accept(owner, clock, row, rebuild).status_code == 200
    skopeo.calls.clear()
    outcome = mirroring.run(row.pk)
    assert outcome.copied == 0 and not open_alerts(mirroring.REFUSED_ALERT)
    for repository in (FRONTEND, DASHBOARD):
        del skopeo.registry[(repository, DERIVED)]
    skopeo.calls.clear()
    outcome = mirroring.run(row.pk)
    assert outcome.copied == 2 and copies_to(skopeo, TAG) == []
    assert skopeo.registry[(FRONTEND, DERIVED)] == dig("frontend-client-a-rebuilt")
    assert skopeo.registry[(FRONTEND, TAG)] == dig("frontend-client-a")
    assert ReleaseRebuild.objects.get(pk=rebuild.pk).state == "accepted"


def test_a_second_rebuild_after_an_accepted_one_is_checked_against_the_derived_tag(
    pending, owner, clock, configured, key
):
    github, skopeo = configured
    row, rebuild, _, new_body = pending
    assert accept(owner, clock, row, rebuild).status_code == 200
    again = body_of(rebuilt_data(json.loads(new_body), "client-a-third"))
    github.serve(again, sig=key.sign(again))
    mirroring.run(row.pk)
    second = ReleaseRebuild.objects.get(release=row, number=2)
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert (second.state, second.tag, second.old_frontend_digest) == (
        "pending",
        f"{TAG}-r2",
        dig("frontend-client-a-rebuilt"),
    )
    assert skopeo.registry[(FRONTEND, f"{TAG}-r2")] == dig("frontend-client-a-third")
    assert skopeo.registry[(FRONTEND, TAG)] == dig("frontend-client-a")
    assert accept(owner, clock, row, second).status_code == 200
    assert mirroring.accepted_rebuild_tags(row.pk)[FRONTEND] == f"{TAG}-r2"


def test_a_holder_of_releases_manage_who_is_not_an_owner_is_refused_and_audited(pending, clock):
    row, rebuild, old_body, _ = pending
    manager = sign_in(clock, "manager@example.test", {"releases.manage": "all"})
    response = accept(manager, clock, row, rebuild, step_up=False)
    assert response.status_code == 403 and response.json()["code"] == "owner_required"
    (event,) = events("releases.client_rebuild_accepted")
    assert event.outcome == "refused" and event.details == {"refusal": "owner_required"}
    row.refresh_from_db()
    assert bytes(row.release_json) == old_body and ReleaseRebuild.objects.get(pk=rebuild.pk).state == "pending"


def test_an_owner_without_a_step_up_is_refused(pending, owner, clock):
    row, rebuild, old_body, _ = pending
    response = accept(owner, clock, row, rebuild, step_up=False)
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"
    assert response.json()["purpose"] == rebuilds.PURPOSE
    row.refresh_from_db()
    assert bytes(row.release_json) == old_body and ReleaseRebuild.objects.get(pk=rebuild.pk).state == "pending"
    (event,) = events("releases.client_rebuild_accepted")
    assert event.details == {"refusal": "step_up_required"}


def test_a_superseded_rebuild_is_refused(pending, owner, clock, configured, key):
    github, _ = configured
    row, rebuild, *_ = pending
    newer = body_of(rebuilt_data(release_json(("client-a",)), "client-a-newer"))
    github.serve(newer, sig=key.sign(newer))
    mirroring.run(row.pk)
    rebuild.refresh_from_db()
    response = accept(owner, clock, row, rebuild)
    assert response.status_code == 409 and response.json()["code"] == "superseded"
    assert events("releases.client_rebuild_accepted")[-1].details == {"refusal": "superseded"}


def test_a_release_whose_pair_changed_since_is_refused(pending, owner, clock):
    row, rebuild, *_ = pending
    other = body_of(release_json(("client-a",), git_sha="c" * 40))
    Release.objects.filter(pk=row.pk).update(release_json=other, release_json_sha256=hashlib.sha256(other).hexdigest())
    response = accept(owner, clock, row, rebuild)
    assert response.status_code == 409 and response.json()["code"] == "release_changed"
    assert ReleaseRebuild.objects.get(pk=rebuild.pk).state == "pending"


@pytest.mark.parametrize("field", ["withdrawn", "integrity_alert"])
def test_a_withdrawn_or_alerted_release_is_refused(pending, owner, clock, field):
    row, rebuild, old_body, _ = pending
    Release.objects.filter(pk=row.pk).update(**{field: True})
    response = accept(owner, clock, row, rebuild)
    assert response.status_code == 409 and response.json()["code"] == "release_not_available"
    assert ReleaseRebuild.objects.get(pk=rebuild.pk).state == "pending"
    assert bytes(Release.objects.get(pk=row.pk).release_json) == old_body
    assert events("releases.client_rebuild_accepted")[-1].details == {"refusal": "release_not_available"}


def test_a_rebuild_id_under_another_release_is_not_found(pending, owner, clock):
    _, rebuild, *_ = pending
    other = make_release("v1.3.0")
    response = accept(owner, clock, other, rebuild)
    assert response.status_code == 404
    assert ReleaseRebuild.objects.get(pk=rebuild.pk).state == "pending"


def test_a_stale_version_and_an_accepted_rebuild_are_refused(pending, owner, clock):
    row, rebuild, *_ = pending
    stale = accept(owner, clock, row, rebuild, version=7)
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"
    assert stale.json()["current"]["state"] == "pending"
    assert accept(owner, clock, row, rebuild).status_code == 200
    again = accept(owner, clock, row, rebuild, version=2)
    assert again.status_code == 409 and again.json()["code"] == "already_accepted"


def test_a_pair_that_no_longer_verifies_with_the_pinned_key_is_refused(pending, owner, clock, monkeypatch):
    row, rebuild, old_body, _ = pending
    monkeypatch.setenv(release_signature.SIGNERS_ENV, TestKey().signers_line())  # the release key was replaced
    response = accept(owner, clock, row, rebuild)
    assert response.status_code == 409 and response.json()["code"] == "not_verified"
    row.refresh_from_db()
    assert bytes(row.release_json) == old_body


def test_an_active_deploy_job_of_the_client_for_this_release_is_refused(pending, owner, clock):
    row, rebuild, *_ = pending
    DeployJob.objects.create(client=rebuild.client, release=row, requested_by=owner.user, reason="Test.")
    response = accept(owner, clock, row, rebuild)
    assert response.status_code == 409 and response.json()["code"] == "deploy_in_progress"


def test_a_mirror_run_under_way_is_refused(pending, owner, clock):
    row, rebuild, *_ = pending
    Release.objects.filter(pk=row.pk).update(mirror_run_id=uuid.uuid4(), mirror_started_at=timezone.now())
    response = accept(owner, clock, row, rebuild)
    assert response.status_code == 409 and response.json()["code"] == "mirror_running"


def test_a_reader_lists_the_rebuilds_without_the_pair(pending, clock):
    row, rebuild, *_ = pending
    reader = sign_in(clock, "reader@example.test", {"releases.view": "all"})
    response = reader.get(f"/api/releases/{row.pk}/rebuilds/")
    assert response.status_code == 200
    (item,) = response.json()
    assert item["id"] == str(rebuild.pk) and item["tag"] == DERIVED and item["state"] == "pending"
    assert item["new_frontend_digest"] == dig("frontend-client-a-rebuilt")
    assert not {"release_json", "release_json_sig", "base_sha256", "release_json_sha256"} & set(item)
    stranger = sign_in(clock, "stranger@example.test", {"servers.view": "all"})
    assert stranger.get(f"/api/releases/{row.pk}/rebuilds/").status_code == 403
    assert accept(reader, clock, row, rebuild, step_up=False).json()["code"] == "owner_required"


# --- what a deploy sends: the frame before and after acceptance ------------------------------------------------------


def frame(body: bytes, sig: bytes, token: bytes = PASSWORD) -> bytes:
    return token + b"\n" + str(len(body)).encode() + b"\n" + body + str(len(sig)).encode() + b"\n" + sig


def test_a_deploy_sends_the_old_pair_until_acceptance_then_the_new_one(pending, owner, clock, ssh_kek, fake):
    row, rebuild, old_body, new_body = pending
    server = ready_server(client=rebuild.client)
    add_key(server)
    old_sig = bytes(Release.objects.get(pk=row.pk).release_json_sig)
    remote.deploy(server.pk, row.pk, PASSWORD)
    remote.dry_run(server.pk, row.pk)
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert fake.calls[0]["stdin"] == frame(old_body, old_sig)  # names the old digests: servers keep them
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert fake.calls[1]["stdin"] == frame(old_body, old_sig, b"")
    assert dig("frontend-client-a").encode() in fake.calls[0]["stdin"]
    assert dig("frontend-client-a-rebuilt").encode() not in fake.calls[0]["stdin"]

    assert accept(owner, clock, row, rebuild).status_code == 200
    fake.calls.clear()
    remote.deploy(server.pk, row.pk, PASSWORD)
    new_sig = bytes(rebuild.release_json_sig)
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert fake.calls[0]["stdin"] == frame(new_body, new_sig)  # the new verified pair, which names the new digests
    assert dig("frontend-client-a-rebuilt").encode() in fake.calls[0]["stdin"]
    assert release_signature.verify(release_signature.pinned_key(), new_body, new_sig)
