"""``POST /hooks/monthly/`` (design/finance.md §2; PR F2): every refusal code of the verification order with nothing of
the body stored, the key pinning (pending, never trusted on first sight, rotation candidates), replays, duplicates,
corrections, late reports, the daily cross-check and the conflict alert."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from django.core.cache import cache

from audit.models import AuditEvent
from finance import monthly
from finance.models import MonthlyReport, MonthlyReportRefusal, ReportSigningKey
from monitoring.models import BusinessDay, ServerHealth
from notifications.models import Alert, Notification

from .monthly_kit import IP, OTHER_IP, PERIOD, T0, Clock, Platform, Signer, encode

pytestmark = pytest.mark.django_db
VECTOR_FINGERPRINT = "sha256:21fe31dfa154a261626bf854046fd2271b7bed4b6abe45aa58877ef47f9721b9"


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


def reports():
    return MonthlyReport.objects.order_by("version")  # guard: unscoped-ok: test


def refusals() -> list[str]:
    return list(MonthlyReportRefusal.objects.order_by("id").values_list("code", flat=True))  # guard: unscoped-ok: test


def events(action):
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))  # guard: unscoped-ok: test


def open_alerts(kind):
    return list(Alert.objects.filter(kind=kind, resolved_at__isnull=True))  # guard: unscoped-ok: test


def answer(response) -> tuple[int, str | None]:
    if not response.content:
        return response.status_code, None
    return response.status_code, response.json()["code"]


def assert_nothing_kept(*refused: str):
    """Nothing of the body: no report, and a refusal row and a refused audit event with the code only."""
    assert reports().count() == 0
    assert refusals() == list(refused)
    for row in MonthlyReportRefusal.objects.all():  # guard: unscoped-ok: test
        assert {f.name for f in row._meta.fields} == {"id", "server", "period", "code", "at"}
    logged = events("finance.monthly_report_refused")
    assert [e.details["refusal"] for e in logged] == list(refused)
    assert all(e.outcome == "refused" and set(e.details) <= {"server_id", "period", "refusal"} for e in logged)


# --- acceptance -----------------------------------------------------------------------------------------------------


def test_a_signed_report_from_the_trusted_key_is_stored_exactly_as_signed(client, platform):
    payload = encode(platform.report())
    response = platform.post(client, platform.signer.envelope(payload))
    assert response.status_code == 204 and response.content == b""
    row = reports().get()
    assert bytes(row.payload) == payload and row.payload_sha256 in (hashlib.sha256(payload).hexdigest(),)
    assert (row.client, row.server, row.period, row.version) == (platform.client, platform.server, date(2026, 12, 1), 1)
    assert row.state == "accepted" and row.signer.fingerprint == platform.signer.fingerprint and not row.late
    assert row.totals == [
        {"currency": "XXX", "method": "DUMMY_WALLET", "paid_count": 1, "paid_minor": 4_242, "exponent": 2},
        {"currency": "XXX", "method": "INSTAPAY", "paid_count": 2, "paid_minor": 31_337, "exponent": 2},
    ]
    assert row.daily_check == "no_daily_data" and row.mismatch_days == []
    (event,) = events("finance.monthly_report_accepted")
    assert event.details == {
        "client_id": str(platform.client.pk),
        "server_id": str(platform.server.pk),
        "report_id": str(row.pk),
        "period": PERIOD,
        "version": 1,
        "supersedes_version": None,
        "payload_sha256": row.payload_sha256,
        "check": "no_daily_data",
        "late": False,
    }
    assert refusals() == []


def test_the_payload_bytes_are_kept_even_when_not_compact(client, platform):
    payload = json.dumps(platform.report(), indent=1).encode()  # the panel never re-serialises what was signed
    assert platform.post(client, platform.signer.envelope(payload)).status_code == 204
    assert bytes(reports().get().payload) == payload


# --- each refusal of the verification order, with nothing stored ------------------------------------------------------


def test_no_token_is_401_with_no_body_and_nothing_kept(client, platform):
    response = platform.send(client, bearer="")
    assert (response.status_code, response.content) == (401, b"")
    response = platform.send(client, bearer="AAAAAAAAAAAA." + "A" * 43)
    assert (response.status_code, response.content) == (401, b"")
    assert reports().count() == 0 and refusals() == []  # no server known: nothing to count against


def test_the_live_reports_token_from_another_address_is_wrong_source_with_its_critical_alert(client, platform):
    assert answer(platform.send(client, ip=OTHER_IP)) == (403, "wrong_source")
    assert_nothing_kept("wrong_source")
    assert ServerHealth.objects.get(server=platform.server).wrong_source_at is not None  # guard: unscoped-ok: test
    assert len(open_alerts("report.source")) == 1


def test_guesses_on_this_path_are_counted_apart_from_the_live_report(client, platform, now):
    for _ in range(20):
        assert platform.send(client, bearer="AAAAAAAAAAAA." + "B" * 43).status_code == 401
    assert answer(platform.send(client, bearer="AAAAAAAAAAAA." + "B" * 43)) == (429, "blocked")
    assert cache.get(f"monthly:block:{IP}") is not None and cache.get(f"ingest:block:{IP}") is None
    assert platform.send(client).status_code == 204  # a valid token is never blocked by that rule


def test_at_most_ten_monthly_requests_per_server_an_hour(client, platform, now):
    for _ in range(10):
        assert platform.send(client).status_code == 204
    assert answer(platform.send(client)) == (429, "too_many")
    now.now = T0 + timedelta(hours=1)
    assert platform.send(client).status_code == 204


@pytest.mark.parametrize(
    ("headers", "raw", "expected"),
    [
        ({"CONTENT_LENGTH": str(32 * 1024 + 1)}, None, (413, "too_large")),
        ({"HTTP_CONTENT_ENCODING": "gzip"}, None, (415, "content_encoding")),
    ],
)
def test_the_size_and_body_rules(client, platform, headers, raw, expected):
    payload = encode(platform.report())
    body = json.dumps(platform.signer.envelope(payload)).encode()
    assert answer(platform.post(client, None, raw=body, **headers)) == expected
    assert_nothing_kept(expected[1])


def test_a_body_over_32_kb_is_refused(client, platform):
    days = [
        {"day": f"2026-12-{d:02d}", "currency": "XXX", "method": f"M{m:02d}", "paid_count": 1, "paid_minor": 1}
        for d in range(1, 32)
        for m in range(10)
    ]
    assert answer(platform.send(client, platform.report(days=days))) == (413, "too_large")
    assert_nothing_kept("too_large")


def test_a_bad_envelope_is_refused(client, platform):
    assert answer(platform.post(client, {"payload": "x"})) == (422, "bad_envelope")
    assert answer(platform.post(client, None, raw=b"not json")) == (422, "bad_envelope")
    assert_nothing_kept("bad_envelope", "bad_envelope")


def test_an_unknown_key_without_its_public_half_is_refused(client, platform):
    assert answer(platform.send(client, signer=Signer())) == (422, "unknown_key")
    assert_nothing_kept("unknown_key")


def test_the_rfc_test_key_is_refused_from_any_server(client, platform):
    vector = json.loads((Path(monthly.__file__).parent / "schema/monthly-v1.json").read_text())
    envelope = {**vector["envelope"], "public": vector["public"]}  # the published key, presented
    assert envelope["signed_by"] in (VECTOR_FINGERPRINT,)
    assert answer(platform.post(client, envelope)) == (422, "test_key")
    assert answer(platform.post(client, vector["envelope"])) == (422, "test_key")
    assert_nothing_kept("test_key", "test_key")
    # never stored, so it can never be trusted
    assert not ReportSigningKey.objects.filter(fingerprint=VECTOR_FINGERPRINT).exists()  # guard: unscoped-ok: test


def test_a_public_half_that_is_not_the_named_key_is_refused(client, platform):
    other = Signer()
    body = platform.signer.envelope(encode(platform.report()))
    body["public"] = other.envelope(b"x", present=True)["public"]
    assert answer(platform.post(client, body)) == (422, "key_mismatch")
    assert_nothing_kept("key_mismatch")
    assert ReportSigningKey.objects.count() == 1  # guard: unscoped-ok: test


def test_a_bad_signature_is_refused(client, platform):
    payload = encode(platform.report())
    body = platform.signer.envelope(payload)
    tampered = bytearray(payload)
    tampered[-3] ^= 0x01
    body["payload"] = platform.signer.envelope(bytes(tampered))["payload"]  # the bytes changed, not the signature
    assert answer(platform.post(client, body)) == (422, "bad_signature")
    unprefixed = platform.signer.envelope(payload, prefix=b"")  # signed without the domain separation
    assert answer(platform.post(client, unprefixed)) == (422, "bad_signature")
    other = platform.signer.envelope(payload, prefix=b"edtech-report/2\n")  # a signature over another kind of message
    assert answer(platform.post(client, other)) == (422, "bad_signature")
    assert_nothing_kept("bad_signature", "bad_signature", "bad_signature")


@pytest.mark.parametrize(
    ("changes", "refusal"),
    [
        ({"student_count": 3}, "unknown_field"),
        ({"tz": "UTC"}, "bad_tz"),
        ({"version": 1.0}, "bad_number"),
        ({"schema": "edtech-monthly/0"}, "schema_version"),
    ],
)
def test_a_signed_report_that_breaks_the_schema_is_refused(client, platform, changes, refusal):
    assert answer(platform.send(client, platform.report(**changes))) == (422, refusal)
    assert_nothing_kept(refusal)


def test_totals_that_differ_from_the_days_are_refused(client, platform):
    report = platform.report()
    report["totals"][0]["paid_minor"] += 1
    assert answer(platform.send(client, report)) == (422, "totals_mismatch")
    assert_nothing_kept("totals_mismatch")


def test_a_report_for_another_server_or_client_is_refused(client, platform):
    other = Platform()
    other.trust()
    assert answer(platform.send(client, other.report())) == (422, "wrong_server")  # replayed from another server
    assert answer(platform.send(client, platform.report(client=other.client.slug))) == (422, "wrong_client")
    assert refusals() == ["wrong_server", "wrong_client"] and reports().count() == 0
    logged = events("finance.monthly_report_refused")
    assert [e.details["period"] for e in logged] == [PERIOD, PERIOD]


def test_the_period_rules(client, platform, now):
    assert answer(platform.send(client, platform.report(period="2027-01"))) == (422, "period_open")
    assert answer(platform.send(client, platform.report(period="2027-03"))) == (422, "period_open")
    assert answer(platform.send(client, platform.report(period="2025-11"))) == (422, "period_too_old")  # 14 back
    early = platform.report(generated_at="2026-12-31T21:59:59Z")  # before Cairo's midnight of 1 January
    assert answer(platform.send(client, early)) == (422, "generated_early")
    assert answer(platform.send(client, platform.report(period="2025-12"))) == (422, "no_contract")  # 13 back: late
    assert_nothing_kept("period_open", "period_open", "period_too_old", "generated_early", "no_contract")
    assert platform.send(client, platform.report(generated_at="2026-12-31T22:00:00Z")).status_code == 204


def test_a_month_before_the_first_contract_version_is_refused_and_none_without_a_contract(client, now):
    late_start = Platform(contract_start=date(2027, 1, 1))
    late_start.trust()
    assert answer(late_start.send(client)) == (422, "no_contract")
    without = Platform(contract_start=None)
    without.trust()
    assert answer(without.send(client)) == (422, "no_contract")
    mid_month = Platform(contract_start=date(2026, 12, 20))  # a partial first month is the client's first month
    mid_month.trust()
    assert mid_month.send(client).status_code == 204


def test_a_server_out_of_service_is_401(client, platform):
    platform.server.status = "maintenance"
    platform.server.save()
    assert platform.send(client).status_code == 204
    platform.server.status = "decommissioned"
    platform.server.save()
    assert platform.send(client, platform.report(version=2)).status_code == 401


# --- key pinning: pending, never trusted on first sight, rotation ---------------------------------------------------


def test_a_first_key_is_stored_pending_and_the_report_refused_with_nothing_of_it_kept(client, db):
    p = Platform()
    assert answer(p.send(client, present=True)) == (422, "key_pending")
    key = ReportSigningKey.objects.get(server=p.server)  # guard: unscoped-ok: test
    assert (
        key.state == "pending"
        and key.fingerprint == p.signer.fingerprint
        and bytes(key.public_bytes) == p.signer.public
    )
    assert key.trusted_at is None and key.trusted_by is None
    assert_nothing_kept("key_pending")
    (presented,) = events("finance.report_key_presented")
    assert presented.details == {
        "server_id": str(p.server.pk),
        "fingerprint": p.signer.fingerprint,
        "rotation": False,
    }
    # the agent resends: still pending, never trusted by being seen again
    assert answer(p.send(client, present=True)) == (422, "key_pending")
    assert answer(p.send(client)) == (422, "key_pending")
    assert ReportSigningKey.objects.get(server=p.server).state == "pending"  # guard: unscoped-ok: test
    assert reports().count() == 0


def test_a_server_may_have_at_most_five_keys_waiting(client, db):
    p = Platform()
    for _ in range(5):
        assert answer(p.send(client, present=True, signer=Signer())) == (422, "key_pending")
    assert answer(p.send(client, present=True, signer=Signer())) == (422, "key_limit")
    assert ReportSigningKey.objects.filter(server=p.server).count() == 5  # guard: unscoped-ok: test


def test_a_rotation_candidate_is_pending_while_the_trusted_key_keeps_working(client, platform):
    new = Signer()
    assert answer(platform.send(client, present=True, signer=new)) == (422, "key_pending")
    assert events("finance.report_key_presented")[-1].details["rotation"] is True
    assert answer(platform.send(client, signer=new)) == (422, "key_pending")  # refused until a person trusts it
    assert platform.send(client).status_code == 204  # the trusted key still reports
    states = dict(ReportSigningKey.objects.values_list("fingerprint", "state"))  # guard: unscoped-ok: test
    assert states == {platform.signer.fingerprint: "trusted", new.fingerprint: "pending"}


def test_a_retired_or_revoked_key_is_refused(client, platform):
    key = ReportSigningKey.objects.get(server=platform.server)  # guard: unscoped-ok: test
    key.state = "retired"
    key.retired_at = T0
    key.save()
    assert answer(platform.send(client)) == (422, "key_retired")
    key.state = "revoked"
    key.save()
    assert answer(platform.send(client, present=True)) == (422, "key_revoked")
    assert_nothing_kept("key_retired", "key_revoked")


def test_another_servers_trusted_key_is_not_this_servers(client, platform):
    other = Platform()
    assert answer(other.send(client, signer=platform.signer)) == (422, "unknown_key")


# --- replay, duplicates, corrections ---------------------------------------------------------------------------------


def test_a_resend_of_the_same_bytes_is_204_and_changes_nothing(client, platform):
    payload = encode(platform.report())
    assert platform.post(client, platform.signer.envelope(payload)).status_code == 204
    before = reports().get()
    for _ in range(3):
        assert platform.post(client, platform.signer.envelope(payload)).status_code == 204
    after = reports().get()
    assert (after.pk, after.updated_at) == (before.pk, before.updated_at)
    assert len(events("finance.monthly_report_accepted")) == 1 and refusals() == []


def test_the_same_version_with_other_bytes_is_a_conflict_the_first_stays_and_finance_is_alerted(client, platform):
    assert platform.send(client).status_code == 204
    first = reports().get()
    changed = platform.report(cancelled_count=7)
    assert answer(platform.send(client, changed)) == (409, "version_conflict")
    assert reports().get().payload_sha256 == first.payload_sha256  # the first one stays
    assert refusals() == ["version_conflict"]
    (alert,) = open_alerts("finance.report_conflict")
    assert alert.severity == "critical" and alert.audience == "finance.view"
    assert alert.subject_type == "client" and alert.subject_id == platform.client.pk
    assert platform.client.name in alert.text and "4242" not in alert.text and "31337" not in alert.text
    # FQ11 is open: no Telegram message for it, critical or not
    assert not Notification.objects.filter(alert=alert, channel="telegram").exists()  # guard: unscoped-ok: test
    assert alert.link == f"/finance/conflicts/{first.pk}"  # the "Resolve conflict" screen
    # FQ12 (decision 44): a correction (a higher version) no longer closes it; only a person resolving it does
    assert platform.send(client, platform.report(version=2)).status_code == 204
    assert open_alerts("finance.report_conflict") == [alert]


def test_a_higher_version_supersedes_and_both_stay(client, platform):
    assert platform.send(client).status_code == 204
    second = platform.report(version=3, cancelled_count=2)
    assert platform.send(client, second).status_code == 204
    old, new = reports()
    assert (old.version, old.state, new.version, new.state) == (1, "superseded", 3, "accepted")
    assert new.supersedes == old and old.superseded_by == new
    assert events("finance.monthly_report_accepted")[-1].details["supersedes_version"] == 1
    # a lower version than the newest: 204, ignored, counted
    assert platform.send(client, platform.report(version=2)).status_code == 204
    assert reports().count() == 2 and refusals() == ["older_version"]
    # the same version 1 bytes again: held already, 204
    assert platform.send(client).status_code == 204 and reports().count() == 2


def test_a_late_report_is_accepted_and_marked(client, platform, now):
    now.now = datetime(2027, 1, 3, 0, 0, tzinfo=UTC)  # 02:00 on the 3rd in Cairo: past due
    assert platform.send(client).status_code == 204
    assert reports().get().late is True
    now.now = datetime(2027, 12, 15, 10, 0, tzinfo=UTC)  # 12 months later: still within 13
    assert platform.send(client, platform.report(period="2026-11")).status_code == 204
    assert reports().filter(period=date(2026, 11, 1)).get().late is True


def test_the_report_comes_in_on_the_hooks_route_only_by_post(client, platform):
    assert client.get("/hooks/monthly/").status_code == 405
    assert client.generic("PUT", "/hooks/monthly/", b"{}", content_type="application/json").status_code == 405


# --- the daily cross-check (§2.6): a mark, never a block -----------------------------------------------------------


def _business_days(platform, orders_by_day: dict):
    for day, orders in orders_by_day.items():
        BusinessDay.objects.create(  # guard: unscoped-ok: test
            client=platform.client,
            day=day,
            server=platform.server,
            sampled_at=datetime(day.year, day.month, day.day, 20, tzinfo=UTC),
            orders=orders,
        )


def _every_day(platform, special: dict):
    start = date(2026, 12, 1)
    days = {start + timedelta(days=n): [] for n in range(31)}
    days.update(special)
    _business_days(platform, days)


def test_daily_numbers_that_match_mark_the_report_ok(client, platform):
    _every_day(
        platform,
        {
            date(2026, 12, 3): [{"currency": "XXX", "count": 2, "amount": 313.37}],
            date(2026, 12, 17): [{"currency": "XXX", "count": 1, "amount": 42.43}],  # one minor unit off: allowed
        },
    )
    assert platform.send(client).status_code == 204
    row = reports().get()
    assert (row.daily_check, row.mismatch_days) == ("ok", [])


def test_daily_numbers_that_differ_mark_a_mismatch_with_its_days_and_still_accept(client, platform):
    _every_day(
        platform,
        {
            date(2026, 12, 3): [{"currency": "XXX", "count": 3, "amount": 313.37}],  # a count differs
            date(2026, 12, 17): [{"currency": "XXX", "count": 1, "amount": 42.45}],  # two minor units off
            date(2026, 12, 20): [{"currency": "XXX", "count": 1, "amount": 10.0}],  # a sale the report lacks
        },
    )
    assert platform.send(client).status_code == 204
    row = reports().get()
    assert row.daily_check == "mismatch"
    assert row.mismatch_days == ["2026-12-03", "2026-12-17", "2026-12-20"]


def test_a_day_without_daily_numbers_marks_no_daily_data(client, platform):
    _business_days(platform, {date(2026, 12, 3): [{"currency": "XXX", "count": 2, "amount": 313.37}]})
    assert platform.send(client).status_code == 204
    assert reports().get().daily_check == "no_daily_data"


@pytest.mark.parametrize("day", [3, 20], ids=["a day with sales", "a quiet day"])
def test_a_day_whose_orders_could_not_be_read_proves_nothing(client, platform, day):
    sales = {
        date(2026, 12, 3): [{"currency": "XXX", "count": 2, "amount": 313.37}],
        date(2026, 12, 17): [{"currency": "XXX", "count": 1, "amount": 42.43}],
    }
    _every_day(platform, {**sales, date(2026, 12, day): None})
    assert platform.send(client).status_code == 204
    row = reports().get()
    assert (row.daily_check, row.mismatch_days) == ("no_daily_data", [])


def test_a_provisioned_server_cannot_send_a_monthly_report(client, platform):
    """Decision 54 opens the live report to a provisioned server, never the money report."""
    type(platform.server).objects.filter(pk=platform.server.pk).update(status="provisioned")
    assert platform.send(client).status_code == 401
    assert reports().count() == 0
