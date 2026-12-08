"""Trusting, retiring and revoking a server's monthly report key (design/finance.md §2.3, §7.2; PR F2): an Owner or
``servers.secrets``, a fresh step-up, the fingerprint compared, audited with the server and fingerprints only; a
rotation retires the old key; a revoked key's reports are marked, never deleted."""

from __future__ import annotations

import pytest
from django.core.cache import cache

from accounts.services import STEP_UP_PURPOSES
from finance import monthly
from finance.models import MonthlyReport, ReportSigningKey

from .conftest import events, sign_in
from .monthly_kit import Clock, Platform, Signer

pytestmark = pytest.mark.django_db
PURPOSE = "finance.report_key"
KEYS = "/api/finance/report-keys/"


@pytest.fixture(autouse=True)
def now(monkeypatch):
    cache.clear()
    clock = Clock()
    monkeypatch.setattr(monthly, "_now", clock)
    return clock


@pytest.fixture
def keeper(db, clock):
    return sign_in(clock, "key.keeper@example.test", {"servers.secrets": "all", "servers.view": "all"})


def pending(http, platform: Platform, signer: Signer | None = None) -> ReportSigningKey:
    response = platform.send(http, present=True, signer=signer)
    assert response.json() == {"code": "key_pending"}
    signer = signer or platform.signer
    return ReportSigningKey.objects.get(fingerprint=signer.fingerprint)  # guard: unscoped-ok: test


def key_row(key) -> ReportSigningKey:
    return ReportSigningKey.objects.get(pk=key.pk)  # guard: unscoped-ok: test


def trust(actor, clock, key, *, fingerprint=None, version=None, step_up=True):
    if step_up:
        actor.step_up(clock, PURPOSE)
    body = {"fingerprint": fingerprint or key.fingerprint, "version": version or key_row(key).version}
    return actor.send("post", f"{KEYS}{key.pk}/trust/", body)


def test_the_step_up_purpose_is_registered():
    assert PURPOSE in STEP_UP_PURPOSES


def test_a_holder_of_servers_secrets_trusts_a_pending_key_after_comparing_and_the_resend_is_accepted(
    client, keeper, clock
):
    platform = Platform()
    key = pending(client, platform)
    response = trust(keeper, clock, key)
    assert response.status_code == 200, response.content
    data = response.json()
    assert (data["state"], data["fingerprint"], data["version"]) == ("trusted", platform.signer.fingerprint, 2)
    row = key_row(key)
    assert row.trusted_by == keeper.user and row.trusted_at is not None
    (event,) = events("finance.report_key_trusted")
    assert event.details == {
        "server_id": str(platform.server.pk),
        "fingerprint": platform.signer.fingerprint,
        "retired_fingerprints": [],
    }
    assert platform.send(client).status_code == 204  # the agent's resend
    assert MonthlyReport.objects.count() == 1  # guard: unscoped-ok: test


def test_an_owner_trusts_a_key(client, owner, clock):
    platform = Platform()
    key = pending(client, platform)
    assert trust(owner, clock, key).status_code == 200


def test_a_fingerprint_that_differs_is_refused_and_nothing_changes(client, keeper, clock):
    platform = Platform()
    key = pending(client, platform)
    response = trust(keeper, clock, key, fingerprint=Signer().fingerprint)
    assert response.status_code == 400 and response.json()["code"] == "fingerprint_mismatch"
    assert key_row(key).state == "pending"
    upper = trust(keeper, clock, key, fingerprint=f"  {key.fingerprint.upper()}  ")  # as read and typed by a person
    assert upper.status_code == 200


@pytest.mark.parametrize(
    "perms",
    [
        {"finance.view": "all", "finance.manage": "all"},
        {"servers.manage": "all", "servers.view": "all", "alerts.view": "all"},
        {"audit.view": "all"},
    ],
)
def test_without_servers_secrets_or_owner_nothing_changes_and_nothing_is_revealed(client, clock, perms):
    platform = Platform()
    key = pending(client, platform)
    actor = sign_in(clock, "no.keys@example.test", perms)
    actor.step_up(clock, PURPOSE)
    for action in ("trust", "retire", "revoke"):
        refused = actor.send("post", f"{KEYS}{key.pk}/{action}/", {})  # no body: still 403, never a 400
        assert refused.status_code == 403 and refused.json()["code"] == "permission_denied"
    missing = actor.send("post", f"{KEYS}00000000-0000-4000-8000-000000000009/trust/", {"fingerprint": "x"})
    assert missing.status_code == 403  # never a 404 that says whether a key exists
    assert key_row(key).state == "pending"
    for action in ("trusted", "retired", "revoked"):
        assert [e.outcome for e in events(f"finance.report_key_{action}")][:1] == ["refused"]


def test_a_trust_needs_a_fresh_step_up(client, keeper, clock):
    platform = Platform()
    key = pending(client, platform)
    response = trust(keeper, clock, key, step_up=False)
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"
    assert key_row(key).state == "pending"
    assert trust(keeper, clock, key).status_code == 200
    again = Signer()
    second = pending(client, platform, again)
    reused = trust(keeper, clock, second, step_up=False)  # the proof was single use
    assert reused.status_code == 403 and key_row(second).state == "pending"


def test_a_change_names_the_keys_version(client, keeper, clock):
    platform = Platform()
    key = pending(client, platform)
    keeper.step_up(clock, PURPOSE)
    missing = keeper.send("post", f"{KEYS}{key.pk}/trust/", {"fingerprint": key.fingerprint})
    assert missing.status_code == 428
    stale = trust(keeper, clock, key, version=5)
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"


def test_trusting_a_rotation_candidate_retires_the_old_key_whose_reports_stay_verifiable(client, keeper, clock):
    platform = Platform()
    old = pending(client, platform)
    assert trust(keeper, clock, old).status_code == 200
    assert platform.send(client).status_code == 204
    new = Signer()
    candidate = pending(client, platform, new)
    assert trust(keeper, clock, candidate).status_code == 200
    assert key_row(old).state == "retired" and key_row(old).retired_at is not None
    assert events("finance.report_key_trusted")[-1].details["retired_fingerprints"] == [platform.signer.fingerprint]
    assert platform.send(client, platform.report(version=2)).json() == {"code": "key_retired"}
    assert platform.send(client, platform.report(version=2), signer=new).status_code == 204
    assert monthly.verify_stored().failures == []  # the report signed with the retired key still verifies


def test_only_a_pending_key_is_trusted_only_the_trusted_retired(client, keeper, clock):
    platform = Platform()
    key = pending(client, platform)
    keeper.step_up(clock, PURPOSE)
    early = keeper.send("post", f"{KEYS}{key.pk}/retire/", {"version": 1})
    assert early.status_code == 409 and early.json()["code"] == "not_trusted"
    assert trust(keeper, clock, key).status_code == 200
    again = trust(keeper, clock, key)
    assert again.status_code == 409 and again.json()["code"] == "not_pending"
    keeper.step_up(clock, PURPOSE)
    retired = keeper.send("post", f"{KEYS}{key.pk}/retire/", {"version": key_row(key).version})
    assert retired.status_code == 200 and retired.json()["state"] == "retired"
    assert events("finance.report_key_retired")[-1].details == {
        "server_id": str(platform.server.pk),
        "fingerprint": key.fingerprint,
    }
    assert platform.send(client).json() == {"code": "key_retired"}


def test_a_revoked_keys_reports_are_marked_never_deleted(client, keeper, clock):
    platform = Platform()
    key = pending(client, platform)
    assert trust(keeper, clock, key).status_code == 200
    assert platform.send(client).status_code == 204
    assert platform.send(client, platform.report(version=2)).status_code == 204
    keeper.step_up(clock, PURPOSE)
    response = keeper.send("post", f"{KEYS}{key.pk}/revoke/", {"version": key_row(key).version})
    assert response.status_code == 200 and response.json()["state"] == "revoked"
    rows = MonthlyReport.objects.order_by("version")  # guard: unscoped-ok: test
    assert [(r.version, r.signer_revoked) for r in rows] == [(1, True), (2, True)]
    assert key_row(key).revoked_by == keeper.user
    assert events("finance.report_key_revoked")[-1].details == {
        "server_id": str(platform.server.pk),
        "fingerprint": key.fingerprint,
        "reports_marked": 2,
    }
    assert platform.send(client, platform.report(version=3)).json() == {"code": "key_revoked"}
    result = monthly.verify_stored()
    assert result.failures == [] and len(result.revoked) == 2  # still verifiable, listed as revoked
    keeper.step_up(clock, PURPOSE)
    again = keeper.send("post", f"{KEYS}{key.pk}/revoke/", {"version": key_row(key).version})
    assert again.status_code == 409 and again.json()["code"] == "already_revoked"


def test_a_pending_key_pushed_by_someone_can_be_revoked(client, keeper, clock):
    platform = Platform()
    key = pending(client, platform)
    keeper.step_up(clock, PURPOSE)
    assert keeper.send("post", f"{KEYS}{key.pk}/revoke/", {"version": 1}).status_code == 200
    assert platform.send(client, present=True).json() == {"code": "key_revoked"}


def test_the_key_list_is_read_by_finance_readers_and_secrets_holders(client, keeper, clock):
    platform = Platform()
    key = pending(client, platform)
    viewer = sign_in(clock, "finance.reader@example.test", {"finance.view": "all"})
    for actor in (keeper, viewer):
        response = actor.get(f"{KEYS}?server={platform.server.pk}")
        assert response.status_code == 200
        (row,) = response.json()["results"]
        assert (row["id"], row["state"], row["fingerprint"]) == (str(key.pk), "pending", key.fingerprint)
        assert "public_bytes" not in row
    operator = sign_in(clock, "operator@example.test", {"servers.view": "all", "alerts.view": "all"})
    assert operator.get(KEYS).status_code == 403
    assert keeper.get(f"{KEYS}?server=nope").status_code == 400
