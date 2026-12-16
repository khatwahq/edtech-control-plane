"""``GET /api/onboarding/preview/``: which platform preview the Brand step shows (W-1b). Needs ``clients.onboard``."""

import pytest

from releases import mirror, preview_jobs
from releases.models import Release, SignatureState
from tests.releases.test_preview import field_for, make_release, stub_tar

from .conftest import ONBOARDER, sign_in

pytestmark = pytest.mark.django_db
URL = "/api/onboarding/preview/"


@pytest.fixture
def store(tmp_path, settings):
    settings.PREVIEW_DATA_DIR = str(tmp_path / "preview-data")


def test_without_clients_onboard_it_is_refused(clock):
    actor = sign_in(clock, "nobody@example.test", {"clients.view": "all"})
    assert actor.get(URL).status_code == 403
    assert sign_in(clock, "anon@example.test", None).get(URL).status_code in (401, 403)


def test_no_release_at_all_says_none(clock):
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    response = actor.get(URL)
    assert response.status_code == 200 and response.json() == {"state": "none", "reason": "none"}
    assert response["Cache-Control"].startswith("no-store")


def test_a_release_not_looked_at_yet_is_pending_and_asking_queues_the_fetch(
    clock, monkeypatch, django_capture_on_commit_callbacks
):
    from releases import tasks

    queued = []
    monkeypatch.setattr(tasks.fetch_preview, "delay", queued.append)
    release = make_release(field_for(b"x"))
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    with django_capture_on_commit_callbacks(execute=True):
        assert actor.get(URL).json() == {"state": "none", "reason": "pending"}
    assert queued == [str(release.pk)]


def test_the_newest_ready_preview_is_named_with_its_address(clock, store, monkeypatch):
    data = stub_tar()
    monkeypatch.setattr(mirror, "fetch_release_asset", lambda tag, name, limit: data)
    release = make_release(field_for(data))
    preview_jobs.run(release.pk)
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    assert actor.get(URL).json() == {"state": "ok", "version": "v1.3.0", "url": "/preview/v1.3.0/"}
    Release.objects.filter(pk=release.pk).update(release_signature=SignatureState.VERIFIED, withdrawn=True)
    assert actor.get(URL).json()["state"] == "none"  # a withdrawn release's preview is not offered


def test_a_refusal_shows_only_its_fixed_code(clock, store, monkeypatch):
    data = stub_tar()
    monkeypatch.setattr(mirror, "fetch_release_asset", lambda tag, name, limit: data)
    release = make_release({**field_for(data), "sha256": "0" * 64})
    preview_jobs.run(release.pk)
    actor = sign_in(clock, "writer@example.test", ONBOARDER)
    assert actor.get(URL).json() == {"state": "none", "reason": "sha_mismatch"}
