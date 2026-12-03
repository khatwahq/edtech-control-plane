"""Two polls recording the same tag at once (real connections, threads): the unique constraint decides, the loser
re-reads the committed row and compares it; nothing is duplicated and a moved tag never overwrites the first commit.
The hook pauses the first poll right after its insert, with its transaction open, so the second one must wait."""

from __future__ import annotations

from releases import github, services
from releases.models import Release
from tests.accounts.test_review_blockers import _run_named
from tests.rbac.test_staff_races import RACE, _join, _lock_waiters, _pause_after, _wait_until

from .conftest import SHA_A, SHA_B

URL = "https://github.com/example-owner/example-repo/releases/tag/v1.0.0"


def _fetched(commit: str) -> github.Fetched:
    return github.Fetched([github.Entry("v1.0.0", commit, None, False, URL)], 0)


def _race(monkeypatch, second_sha: str) -> dict:
    services.poll_state()
    entered, release = _pause_after(monkeypatch, services, "_insert", "first")
    results: dict = {}
    one = _run_named("first", lambda: services.record_releases(_fetched(SHA_A), services.SYSTEM), results)
    assert entered.wait(timeout=10)  # the first poll inserted the tag and holds its transaction open
    two = _run_named("second", lambda: services.record_releases(_fetched(second_sha), services.SYSTEM), results)
    _wait_until(lambda: _lock_waiters() >= 1, "the second poll to wait on the tag's unique index")
    release.set()
    _join(one, two)
    return results


@RACE
def test_two_concurrent_polls_of_the_same_tag_make_one_row(monkeypatch):
    results = _race(monkeypatch, SHA_A)
    assert isinstance(results["first"], services.Outcome), results["first"]
    assert isinstance(results["second"], services.Outcome), results["second"]
    assert (results["first"].new, results["second"].new, results["second"].unchanged) == (1, 0, 1)
    assert list(Release.objects.values_list("tag", "commit_sha", "integrity_alert")) == [("v1.0.0", SHA_A, False)]


@RACE
def test_a_concurrent_poll_seeing_another_commit_raises_the_alert_and_keeps_the_first(monkeypatch):
    results = _race(monkeypatch, SHA_B)
    assert isinstance(results["second"], services.Outcome), results["second"]
    assert (results["second"].new, results["second"].alerts) == (0, 1)
    row = Release.objects.get()
    assert (row.commit_sha, row.integrity_alert, row.version) == (SHA_A, True, 2)
