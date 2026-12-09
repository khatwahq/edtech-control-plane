"""Conflicting monthly reports (FQ12, decision 44): the other bytes of a held version are kept as a candidate, every
new one is alerted (never folded into an alert already open), nothing closes a conflict by itself, and a person with
``finance.view`` and ``finance.manage`` resolves it with a fresh step-up (``finance.report_resolve``): keep the report
held, or use a candidate instead. Neutral names, made-up amounts in ``XXX``."""

from __future__ import annotations

import json
import re
from datetime import date, timedelta

import pytest
from django.core.cache import cache
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from audit.models import AuditEvent
from finance import monthly
from finance.models import (
    MAX_CANDIDATES,
    AppendOnlyError,
    Invoice,
    MonthlyReport,
    MonthlyReportCandidate,
    ReportSigningKey,
)
from notifications.models import Alert
from rbac import catalog

from .conftest import sign_in
from .monthly_kit import Clock, Platform, Signer, encode

pytestmark = pytest.mark.django_db
CONFLICTS = "/api/finance/conflicts/"
PURPOSE = "finance.report_resolve"
KIND = "finance.report_conflict"
AMOUNTS = ("31337", "4242", "35579")  # the kit's made-up minor amounts and their sum


def has_amount(text: str) -> bool:
    """An amount as a number of its own (not a run of digits inside a hash or an id)."""
    return any(re.search(rf"(?<![0-9a-f-]){amount}(?![0-9a-f-])", text) for amount in AMOUNTS)


@pytest.fixture(autouse=True)
def now(monkeypatch):
    cache.clear()
    clock = Clock()
    monkeypatch.setattr(monthly, "_now", clock)
    return clock


@pytest.fixture
def platform(db):
    p = Platform()
    p.trust()
    return p


@pytest.fixture
def resolver(db, clock):
    return sign_in(
        clock,
        "conflict.resolver@example.test",
        {"finance.view": "all", "finance.manage": "all", "clients.business_metrics": "all"},
    )


def other(platform, n: int = 1, **changes) -> dict:
    """A report of the held version with other bytes: the ``n``-th distinct one."""
    return platform.report(cancelled_count=100 + n, **changes)


def candidates():
    return list(MonthlyReportCandidate.objects.order_by("created_at"))  # guard: unscoped-ok: test


def reports():
    return list(MonthlyReport.objects.order_by("version", "created_at"))  # guard: unscoped-ok: test


def open_alerts():
    return list(Alert.objects.filter(kind=KIND, resolved_at__isnull=True).order_by("opened_at"))  # guard: unscoped-ok


def events(action):
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))  # guard: unscoped-ok: test


def conflicted(client, platform, count: int = 1) -> MonthlyReport:
    assert platform.send(client).status_code == 204
    for n in range(1, count + 1):
        response = platform.send(client, other(platform, n))
        assert (response.status_code, response.json()["code"]) == (409, "version_conflict")
    return reports()[0]


def resolve(actor, clock, kept_id, choice, *, version=None, step_up=True):
    if version is None:
        version = actor.get(f"{CONFLICTS}{kept_id}/").json()["version"]
    if step_up:
        actor.step_up(clock, PURPOSE)
    return actor.send("post", f"{CONFLICTS}{kept_id}/resolve/", {"choice": choice, "version": version})


# --- the ingest keeps the candidate ----------------------------------------------------------------------------------


def test_a_conflicting_report_is_kept_as_a_candidate_and_still_answered_409(client, platform, now):
    kept = conflicted(client, platform)
    (row,) = candidates()
    payload = encode(other(platform, 1))
    assert bytes(row.payload) == payload and row.state == "open"
    assert (row.client_id, row.server_id, row.period, row.version) == (
        platform.client.pk,
        platform.server.pk,
        date(2026, 12, 1),
        1,
    )
    assert row.signer.fingerprint == platform.signer.fingerprint and row.received_at == now.now
    assert row.totals == kept.totals and len(bytes(row.signature)) == 64
    assert reports() == [kept] and kept.state == "accepted"  # the first one still counts
    (event,) = events("finance.monthly_report_candidate_kept")
    assert event.details["candidate_id"] == str(row.pk) and event.details["kept_payload_sha256"] == kept.payload_sha256
    assert not has_amount(json.dumps(event.details))
    (alert,) = open_alerts()
    assert alert.severity == "critical" and alert.audience == "finance.view"
    assert alert.link == f"/finance/conflicts/{kept.pk}"
    assert not has_amount(alert.text)


def test_only_distinct_bytes_are_kept_a_resend_is_seen_again(client, platform):
    conflicted(client, platform)
    for _ in range(2):
        assert platform.send(client, other(platform, 1)).status_code == 409
    assert len(candidates()) == 1
    (alert,) = open_alerts()
    assert alert.times_seen == 3


def test_past_the_limit_a_conflict_is_refused_unkept_and_still_alerted(client, platform):
    conflicted(client, platform, MAX_CANDIDATES)
    assert len(candidates()) == MAX_CANDIDATES
    assert len(open_alerts()) == MAX_CANDIDATES
    response = platform.send(client, other(platform, MAX_CANDIDATES + 1))
    assert (response.status_code, response.json()["code"]) == (409, "version_conflict")
    assert len(candidates()) == MAX_CANDIDATES  # no row
    assert len(open_alerts()) == MAX_CANDIDATES + 1
    assert "are refused and not kept" in open_alerts()[-1].text


def test_a_conflict_that_fails_the_signature_or_the_schema_keeps_nothing(client, platform):
    conflicted(client, platform, 0)
    stranger = Signer()
    response = platform.send(client, other(platform, 1), signer=stranger)
    assert response.status_code == 422
    response = platform.send(client, other(platform, 1, schema="edtech-monthly/9"))
    assert response.status_code == 422
    assert candidates() == [] and open_alerts() == []


# --- no conflict is ever muted -------------------------------------------------------------------------------------


def test_a_second_different_conflict_is_never_swallowed_by_an_open_alert(client, platform):
    """PR #70's blocker: with one alert per (client, period), a later conflict deduped into the open one, muted. Here
    every distinct conflicting report opens its own alert and sends its own messages, while the first is still open,
    after a newer version, and after a resolution."""
    kept = conflicted(client, platform, 1)
    (first,) = open_alerts()
    assert len(events("alert.opened")) == 1
    assert platform.send(client, other(platform, 2)).status_code == 409
    alerts = open_alerts()
    assert len(alerts) == 2 and alerts[0] == first and alerts[1].times_seen == 1 and first.times_seen == 1
    assert len(events("alert.opened")) == 2  # opened (and its messages queued) on its own, not folded in
    assert all(alert.link == f"/finance/conflicts/{kept.pk}" for alert in alerts)

    # a newer version does not close either (no auto-close)
    assert platform.send(client, platform.report(version=2)).status_code == 204
    assert len(open_alerts()) == 2


def test_a_conflict_after_a_resolution_opens_a_new_alert(client, clock, platform, resolver):
    kept = conflicted(client, platform, 1)
    assert resolve(resolver, clock, kept.pk, "kept").status_code == 200
    assert open_alerts() == []
    assert platform.send(client, other(platform, 2)).status_code == 409
    (alert,) = open_alerts()
    assert alert.times_seen == 1
    assert resolver.get(f"{CONFLICTS}{kept.pk}/").json()["state"] == "open"


def test_bytes_already_decided_on_are_refused_with_no_new_alert(client, clock, platform, resolver):
    kept = conflicted(client, platform, 2)
    (first, _second) = candidates()
    assert resolve(resolver, clock, kept.pk, str(first.pk)).status_code == 200
    for body in (platform.report(), other(platform, 2)):  # the rejected report's bytes, the rejected candidate's
        assert platform.send(client, body).status_code == 409
    assert open_alerts() == []


def test_an_alert_past_the_limit_with_nothing_open_can_still_be_closed(client, clock, platform, resolver):
    kept = conflicted(client, platform, MAX_CANDIDATES)
    assert resolve(resolver, clock, kept.pk, "kept").status_code == 200
    assert platform.send(client, other(platform, MAX_CANDIDATES + 1)).status_code == 409
    assert len(open_alerts()) == 1
    detail = resolver.get(f"{CONFLICTS}{kept.pk}/").json()
    assert detail["state"] == "open"
    response = resolve(resolver, clock, kept.pk, "kept")
    assert response.status_code == 200, response.content
    assert open_alerts() == []


# --- resolving -----------------------------------------------------------------------------------------------------


def test_keeping_the_held_report_rejects_the_candidates_and_closes_every_alert(client, clock, platform, resolver):
    kept = conflicted(client, platform, 2)
    assert len(open_alerts()) == 2
    response = resolve(resolver, clock, kept.pk, "kept")
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["state"] == "resolved" and body["kept"]["state"] == "accepted"
    assert [row.state for row in candidates()] == ["rejected", "rejected"]
    assert reports() == [kept]
    assert open_alerts() == []
    (event,) = events("finance.monthly_report_conflict_resolved")
    assert event.outcome == "success" and event.actor_id == resolver.user.pk
    assert event.details["chosen"] == "kept" and event.details["kept_payload_sha256"] == kept.payload_sha256
    assert sorted(event.details["candidate_payload_sha256"]) == sorted(row.payload_sha256 for row in candidates())
    assert event.details["invoiced"] is False
    assert not has_amount(json.dumps(event.details))


def test_choosing_a_candidate_makes_it_the_versions_report(client, clock, platform, resolver):
    kept = conflicted(client, platform, 2)
    _first, second = candidates()
    response = resolve(resolver, clock, kept.pk, str(second.pk))
    assert response.status_code == 200, response.content
    old, new = reports()
    assert old.pk == kept.pk and old.state == "rejected"
    assert new.state == "accepted" and new.version == 1 and new.supersedes_id == old.pk
    assert bytes(new.payload) == bytes(second.payload) and new.payload_sha256 == second.payload_sha256
    assert new.signer_id == second.signer_id and new.received_at == second.received_at
    assert new.daily_check == "no_daily_data" and new.mismatch_days == []  # the daily check ran for the new row
    assert [row.state for row in candidates()] == ["rejected", "chosen"]
    assert open_alerts() == []
    (accepted,) = [e for e in events("finance.monthly_report_accepted") if e.details["report_id"] == str(new.pk)]
    assert accepted.details["candidate_id"] == str(second.pk)
    (event,) = events("finance.monthly_report_conflict_resolved")
    assert event.details["chosen"] == str(second.pk) and event.details["report_id"] == str(new.pk)
    assert event.details["chosen_payload_sha256"] == second.payload_sha256
    assert not has_amount(json.dumps(event.details))
    # every stored report still verifies (bytes, signature, the accepted event in the hash chain)
    assert monthly.verify_stored().failures == []
    # the screen of the rejected row says what replaced it
    detail = resolver.get(f"{CONFLICTS}{kept.pk}/").json()
    assert detail["state"] == "resolved" and detail["replaced_by"] == str(new.pk)


def test_a_newer_version_leaves_only_keep(client, clock, platform, resolver):
    kept = conflicted(client, platform, 1)
    (row,) = candidates()
    assert platform.send(client, platform.report(version=2)).status_code == 204
    detail = resolver.get(f"{CONFLICTS}{kept.pk}/").json()
    assert detail["newer_version"] == 2 and detail["state"] == "open"
    response = resolve(resolver, clock, kept.pk, str(row.pk))
    assert (response.status_code, response.json()["code"]) == (409, "conflict_outdated")
    assert candidates()[0].state == "open" and len(open_alerts()) == 1
    # the step-up is spent only on a resolution that happens: the same proof still serves "keep"
    response = resolve(resolver, clock, kept.pk, "kept", step_up=False)
    assert response.status_code == 200, response.content
    assert open_alerts() == [] and [r.state for r in reports()] == ["superseded", "accepted"]


def test_a_candidate_signed_by_a_key_revoked_since_cannot_be_chosen(client, clock, platform, resolver):
    kept = conflicted(client, platform, 1)
    (row,) = candidates()
    key = ReportSigningKey.objects.get(pk=row.signer_id)  # guard: unscoped-ok: test
    key.state = ReportSigningKey.State.REVOKED
    key.revoked_at = timezone.now()
    key.save()
    response = resolve(resolver, clock, kept.pk, str(row.pk))
    assert (response.status_code, response.json()["code"]) == (409, "candidate_key_revoked")


def test_two_resolutions_of_one_version_exactly_one_wins(client, clock, platform, resolver):
    kept = conflicted(client, platform, 2)
    first, _second = candidates()
    version = resolver.get(f"{CONFLICTS}{kept.pk}/").json()["version"]
    other_person = sign_in(clock, "second.resolver@example.test", {"finance.view": "all", "finance.manage": "all"})
    assert resolve(resolver, clock, kept.pk, str(first.pk), version=version).status_code == 200
    response = resolve(other_person, clock, kept.pk, "kept", version=version)
    assert (response.status_code, response.json()["code"]) == (409, "stale_version")
    assert response.json()["version"] != version
    assert [row.state for row in candidates()] == ["chosen", "rejected"]
    assert [e.outcome for e in events("finance.monthly_report_conflict_resolved")] == ["success", "refused"]


def test_a_resolution_needs_the_version_a_known_choice_and_a_fresh_step_up(client, clock, platform, resolver):
    kept = conflicted(client, platform, 1)
    path = f"{CONFLICTS}{kept.pk}/resolve/"
    resolver.step_up(clock, PURPOSE)
    assert resolver.send("post", path, {"choice": "kept"}).status_code == 428
    version = resolver.get(f"{CONFLICTS}{kept.pk}/").json()["version"]
    response = resolver.send("post", path, {"choice": "00000000-0000-0000-0000-000000000000", "version": version})
    assert (response.status_code, response.json()["code"]) == (400, "unknown_choice")
    response = resolver.send("post", path, {"choice": "kept", "version": version, "extra": 1})
    assert response.status_code == 400
    response = resolve(resolver, clock, kept.pk, "kept", step_up=False)  # the refusals above spent no proof
    assert response.status_code == 200
    # a second, already resolved: 409 conflict_closed
    response = resolve(resolver, clock, kept.pk, "kept")
    assert (response.status_code, response.json()["code"]) == (409, "conflict_closed")


def test_without_a_step_up_nothing_is_resolved(client, clock, platform, resolver):
    kept = conflicted(client, platform, 1)
    response = resolve(resolver, clock, kept.pk, "kept", step_up=False)
    assert (response.status_code, response.json()["code"]) == (403, "step_up_required")
    resolver.step_up(clock, "finance.invoice")  # another purpose's proof does not serve
    response = resolve(resolver, clock, kept.pk, "kept", step_up=False)
    assert response.status_code == 403
    assert candidates()[0].state == "open" and len(open_alerts()) == 1


def test_an_issued_invoice_is_never_changed_and_the_flag_is_shown_and_audited(client, clock, platform, resolver):
    kept = conflicted(client, platform, 1)
    (row,) = candidates()
    version = platform.client.finance_contracts.get().versions.get()
    invoice = Invoice.objects.create(  # guard: unscoped-ok: test: an issued invoice of the period, made directly
        client=platform.client,
        contract_version=version,
        period=date(2026, 12, 1),
        period_start=date(2026, 12, 1),
        period_end=date(2026, 12, 31),
        number="INV-2027-0001",
        status=Invoice.Status.ISSUED,
        currency="XXX",
        subtotal_minor=100,
        total_minor=100,
        monthly_report=kept,
        built_at=timezone.now(),
        issued_on=date(2027, 1, 2),
        due_on=date(2027, 1, 2) + timedelta(days=14),
        payment_terms_days=14,
        snapshot="{}",
        snapshot_sha256="0" * 64,
        issued_by=resolver.user,
        issued_at=timezone.now(),
    )
    assert resolver.get(f"{CONFLICTS}{kept.pk}/").json()["invoiced"] is True
    assert resolve(resolver, clock, kept.pk, str(row.pk)).status_code == 200
    invoice.refresh_from_db()
    assert invoice.monthly_report_id == kept.pk and invoice.total_minor == 100  # unchanged (§2.4)
    (event,) = events("finance.monthly_report_conflict_resolved")
    assert event.details["invoiced"] is True


# --- who may read and resolve --------------------------------------------------------------------------------------


def test_without_finance_view_every_conflict_endpoint_is_403_whatever_else_is_held(client, clock, platform):
    kept = conflicted(client, platform, 1)
    everything = {key: "all" for key in sorted(catalog.keys()) if key != "finance.view"}
    person = sign_in(clock, "everything.but.view@example.test", everything)
    person.step_up(clock, PURPOSE)
    assert person.get(CONFLICTS).status_code == 403
    assert person.get(f"{CONFLICTS}{kept.pk}/").status_code == 403
    response = person.send("post", f"{CONFLICTS}{kept.pk}/resolve/", {"choice": "kept", "version": 1})
    assert response.status_code == 403
    assert candidates()[0].state == "open"


def test_finance_view_reads_but_cannot_resolve(client, clock, platform):
    kept = conflicted(client, platform, 1)
    reader = sign_in(clock, "conflict.reader@example.test", {"finance.view": "all"})
    (entry,) = reader.get(CONFLICTS).json()["results"]
    assert entry["id"] == str(kept.pk) and entry["open_candidates"] == 1 and entry["period"] == "2026-12"
    detail = reader.get(f"{CONFLICTS}{kept.pk}/").json()
    assert detail["totals_visible"] is False and "totals" not in detail["kept"]  # sales need business_metrics too
    assert not has_amount(json.dumps(detail))
    reader.step_up(clock, PURPOSE)
    response = reader.send("post", f"{CONFLICTS}{kept.pk}/resolve/", {"choice": "kept", "version": detail["version"]})
    assert (response.status_code, response.json()["code"]) == (403, "permission_denied")
    assert candidates()[0].state == "open"
    (refused,) = events("finance.monthly_report_conflict_resolved")
    assert refused.outcome == "refused"


def test_the_detail_shows_both_sides_with_totals_for_sales_readers(client, clock, platform, resolver):
    kept = conflicted(client, platform, 1)
    detail = resolver.get(f"{CONFLICTS}{kept.pk}/").json()
    assert detail["state"] == "open" and detail["report_version"] == 1 and detail["period"] == "2026-12"
    assert detail["kept"]["payload_sha256"] == kept.payload_sha256
    assert detail["kept"]["signed_by"] == platform.signer.fingerprint
    (side,) = detail["candidates"]
    assert side["state"] == "open" and side["totals"] == detail["kept"]["totals"] and side["received_at"]
    assert detail["kept"]["totals"][0]["currency"] == "XXX"


def test_a_report_with_no_conflict_is_404(client, clock, platform, resolver):
    assert platform.send(client).status_code == 204
    (report,) = reports()
    assert resolver.get(f"{CONFLICTS}{report.pk}/").status_code == 404
    assert resolver.get(f"{CONFLICTS}00000000-0000-0000-0000-000000000000/").status_code == 404
    assert resolver.get(CONFLICTS).json()["results"] == []


# --- append-only ---------------------------------------------------------------------------------------------------


def test_the_model_refuses_every_change_but_the_state(client, platform):
    conflicted(client, platform, 1)
    (row,) = candidates()
    rows = MonthlyReportCandidate.objects.filter(pk=row.pk)  # guard: unscoped-ok: test
    row.totals = []
    for attempt in (
        row.save,
        lambda: row.save(update_fields=["totals"]),
        row.delete,
        lambda: rows.update(state="rejected"),
        lambda: rows.delete(),
        lambda: MonthlyReportCandidate.objects.bulk_update([row], ["state"]),
    ):
        with pytest.raises(AppendOnlyError):
            attempt()
    assert candidates()[0].totals != []


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE finance_monthlyreportcandidate SET totals = '[]'",
        "UPDATE finance_monthlyreportcandidate SET payload = 'x'",
        "UPDATE finance_monthlyreportcandidate SET state = 'chosen'; "
        "UPDATE finance_monthlyreportcandidate SET state = 'open'",
        "DELETE FROM finance_monthlyreportcandidate",
        "TRUNCATE finance_monthlyreportcandidate",
    ],
)
def test_the_database_refuses_every_change_but_the_state_moving_forward(client, platform, sql):
    conflicted(client, platform, 1)
    before = list(MonthlyReportCandidate.objects.values())  # guard: unscoped-ok: test
    with (
        pytest.raises(DatabaseError, match=r"keeps its signed bytes|are kept"),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute(sql)
    assert list(MonthlyReportCandidate.objects.values()) == before  # guard: unscoped-ok: test


def test_the_database_lets_a_report_move_only_from_accepted_to_rejected(client, platform):
    conflicted(client, platform, 0)
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("UPDATE finance_monthlyreport SET state = 'rejected'")
    with (
        pytest.raises(DatabaseError, match="keeps its signed bytes"),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute("UPDATE finance_monthlyreport SET state = 'accepted'")
