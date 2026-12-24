"""``POST /hooks/sales-totals/`` (``edtech-sales-totals/1``) and ``GET /api/finance/sales-reconciliation/``. Keys are
generated per test; names are neutral and amounts made up, in ``XXX``. Time is real: the month is the current one."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from django.core.cache import cache
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from audit.models import AuditEvent
from finance import monthly, report_signature, sales_reconciliation, sales_totals
from finance.models import SalesTotalsReport
from notifications.models import Alert

from .conftest import sign_in
from .monthly_kit import Platform, Signer
from .test_sales_intake import OTHER_IP, event, make_source, second_server, send

pytestmark = pytest.mark.django_db

URL = "/hooks/sales-totals/"
STAMP = "%Y-%m-%dT%H:%M:%SZ"
NO_CHECKS = dict.fromkeys(sales_totals.CHECK_KEYS, 0)


@pytest.fixture(autouse=True)
def receiver(settings):
    settings.SALES_RECEIVER_ENABLED = True
    cache.clear()


@pytest.fixture
def platform():
    platform = Platform()
    platform.trust()
    return platform


def month() -> str:
    return f"{timezone.localdate():%Y-%m}"


def now_stamp(offset: int = 0) -> str:
    now = datetime.now(UTC)
    start = timezone.localtime(now).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return max(now + timedelta(seconds=offset), start.astimezone(UTC)).strftime(STAMP)


def currency(paid=(0, 0), reversed_=(0, 0), orders=None, code="XXX", exponent=2) -> dict:
    orders = paid if orders is None else orders
    return {
        "currency": code,
        "exponent": exponent,
        "events": {
            "paid_count": paid[0],
            "paid_minor": paid[1],
            "reversed_count": reversed_[0],
            "reversed_minor": reversed_[1],
        },
        "orders": {"paid_count": orders[0], "paid_minor": orders[1]},
    }


def report(platform, **changes) -> dict:
    return {
        "schema": "edtech-sales-totals/1",
        "server": str(platform.server.pk),
        "client": platform.client.slug,
        "stream": "stream-of-this-agent-000",
        "period": month(),
        "tz": "Africa/Cairo",
        "generated_at": now_stamp(),
        "through_seq": 2,
        "outbox_since": "2026-01-01T00:00:00Z",
        "currencies": [currency(paid=(2, 62_674))],
        "checks": NO_CHECKS,
        **changes,
    }


def post(
    http, server, body: dict, *, signer: Signer | None = None, prefix=report_signature.SALES_TOTALS_PREFIX, **extra
):
    payload = json.dumps(body, separators=(",", ":")).encode()
    signed = (signer or server.signer).envelope(payload, prefix=prefix)
    return http.generic(
        "POST",
        URL,
        json.dumps(signed).encode(),
        content_type="application/json",
        REMOTE_ADDR=extra.get("ip", server.server.address),
        HTTP_AUTHORIZATION=f"Bearer {extra.get('bearer', server.bearer)}",
    )


def sales(http, platform, count: int = 2) -> None:
    stamp = now_stamp()
    events = [event(n, occurred_at=stamp) for n in range(1, count + 1)]
    assert send(http, platform, events).status_code == 200


def open_alerts(kind: str) -> int:
    return Alert.objects.filter(kind=kind, resolved_at__isnull=True).count()  # guard: unscoped-ok: test


def stored() -> int:
    return SalesTotalsReport.objects.count()  # guard: unscoped-ok: test


def status() -> str:
    latest = SalesTotalsReport.objects.order_by("-received_at").first()  # guard: unscoped-ok: test
    return sales_reconciliation.compare(latest)["status"]


def test_off_by_default_answers_410(client, platform, settings):
    settings.SALES_RECEIVER_ENABLED = False
    response = post(client, platform, report(platform))
    assert (response.status_code, response.json()) == (410, {"code": "sales_disabled"})
    assert stored() == 0


def test_totals_that_match_the_stored_events_raise_nothing(client, platform):
    sales(client, platform)
    assert post(client, platform, report(platform)).status_code == 204
    assert status() == "matched"
    assert not Alert.objects.exists()  # guard: unscoped-ok: test


@pytest.mark.parametrize(
    "rows",
    [
        [currency(paid=(3, 62_674))],
        [currency(paid=(2, 62_675))],
        [currency(paid=(2, 62_674), exponent=3)],
        [],
        [currency(paid=(1, 1), code="XTS"), currency(paid=(2, 62_674))],
    ],
    ids=["count", "amount", "exponent", "currency missing", "currency unknown here"],
)
def test_a_difference_alerts_without_an_amount_and_a_matching_report_clears_it(client, platform, rows):
    sales(client, platform)
    assert post(client, platform, report(platform, currencies=rows, generated_at=now_stamp(-60))).status_code == 204
    assert status() == "mismatch"
    alert = Alert.objects.get(kind="finance.sales_mismatch")  # guard: unscoped-ok: test
    # The client's name ends in a session-wide counter (tests/fleet/conftest.py make_client: "Client D862"), which can
    # itself contain "62" depending on how many tests ran before. Take the name out so only an amount could match.
    assert "62" not in alert.text.replace(platform.client.name, "") and alert.audience == "finance.view"
    assert post(client, platform, report(platform)).status_code == 204
    assert open_alerts("finance.sales_mismatch") == 0


def test_events_past_through_seq_or_outside_the_cairo_month_are_left_out(client, platform):
    start, end = sales_reconciliation.month_bounds(monthly.month_start(timezone.localdate()))
    stamps = [start - timedelta(seconds=1), start, end - timedelta(seconds=1), end, start]
    events = [event(n, occurred_at=s.astimezone(UTC).strftime(STAMP)) for n, s in enumerate(stamps, start=1)]
    send(client, platform, events)
    post(client, platform, report(platform, through_seq=4))  # seq 5 is past the snapshot
    assert status() == "matched"


def test_a_reversal_is_counted_on_its_own_side(client, platform):
    stamp = now_stamp()
    send(client, platform, [event(1, occurred_at=stamp), event(2, occurred_at=stamp, kind="reversed")])
    rows = [currency(paid=(1, 31_337), reversed_=(1, 31_337), orders=(0, 0))]
    post(client, platform, report(platform, currencies=rows))
    assert status() == "matched"


def test_a_month_ahead_of_the_held_events_is_pending_then_alerts_after_an_hour(client, platform):
    sales(client, platform, 1)
    post(client, platform, report(platform))
    assert status() == "pending"
    sales_reconciliation.evaluate_all()
    assert not Alert.objects.exists()  # guard: unscoped-ok: test
    sales_reconciliation.evaluate_all(timezone.now() + timedelta(minutes=61))
    assert open_alerts("finance.sales_totals_pending") == 1
    sales(client, platform, 2)  # the missing event arrives
    sales_reconciliation.evaluate_all()
    assert status() == "matched"
    assert open_alerts("finance.sales_totals_pending") == 0


def test_the_platforms_checks_and_delivery_age_alert_and_clear(client, platform):
    sales(client, platform)
    bad = {**NO_CHECKS, "amount_mismatch": 1, "undelivered": 3, "oldest_undelivered_age_s": 901}
    post(client, platform, report(platform, checks=bad, generated_at=now_stamp(-60)))
    assert open_alerts("finance.sales_checks") == 1
    assert open_alerts("finance.sales_undelivered") == 1
    post(client, platform, report(platform, checks={**NO_CHECKS, "oldest_undelivered_age_s": 900}))
    assert open_alerts("finance.sales_checks") == 0
    assert open_alerts("finance.sales_undelivered") == 0


def test_resends_and_older_snapshots_change_nothing_and_other_bytes_at_one_time_conflict(client, platform):
    body = report(platform, generated_at=now_stamp(-10))
    for _ in range(2):
        assert post(client, platform, body).status_code == 204
    assert post(client, platform, report(platform, generated_at=now_stamp(-100))).status_code == 204
    assert stored() == 1
    other = post(client, platform, {**body, "through_seq": 9})
    assert (other.status_code, other.json()) == (409, {"code": "conflict"})
    assert stored() == 1
    assert open_alerts("finance.sales_totals_conflict") == 1
    audited = AuditEvent.objects.get(action="finance.sales_totals_conflict")  # guard: unscoped-ok: test
    assert "minor" not in json.dumps(audited.details)


def test_only_the_business_source_reports(client, platform):
    make_source(platform, platform)
    new = second_server(platform)
    response = post(client, new, report(new))
    assert (response.status_code, response.json()) == (403, {"code": "not_business_source"})
    make_source(platform, new)
    assert post(client, new, report(new), ip=OTHER_IP).status_code == 204
    assert post(client, platform, report(platform)).status_code == 403


def test_the_events_signature_domain_and_a_wrong_token_are_refused(client, platform):
    other = post(client, platform, report(platform), prefix=report_signature.SALES_PREFIX)
    assert other.json() == {"code": "bad_signature"}
    assert post(client, platform, report(platform), bearer="").status_code == 401
    assert post(client, platform, report(platform), signer=Signer()).json() == {"code": "unknown_key"}
    assert stored() == 0


def months_ago(count: int) -> str:
    start = monthly.month_start(timezone.localdate())
    for _ in range(count):
        start = monthly.previous_month(start)
    return f"{start:%Y-%m}"


@pytest.mark.parametrize(
    "changes, refusal",
    [
        ({"note": "x"}, "unknown_field"),
        ({"schema": "edtech-sales-totals/2"}, "bad_schema"),
        ({"tz": "UTC"}, "bad_text"),
        ({"period": "2026-13"}, "bad_period"),
        ({"period": "2999-01"}, "bad_period"),
        ({"period": months_ago(14)}, "period_too_old"),
        ({"server": "00000000-0000-0000-0000-000000000009"}, "wrong_server"),
        ({"client": "another-client"}, "wrong_client"),
        ({"through_seq": True}, "bad_number"),
        ({"through_seq": -1}, "out_of_range"),
        ({"currencies": [currency(), currency()]}, "bad_list"),
        ({"currencies": [currency(code="XXX"), currency(code="XTS")]}, "bad_list"),
        ({"currencies": [currency(paid=(1, -1))]}, "out_of_range"),
        ({"currencies": [{**currency(), "order_ref": "x"}]}, "unknown_field"),
        ({"checks": dict.fromkeys(sales_totals.CHECK_KEYS[1:], 0)}, "missing_field"),
        ({"generated_at": "yesterday"}, "bad_text"),
        ({"generated_at": "2999-01-01T00:00:00Z"}, "future_time"),
        ({"generated_at": "2020-01-01T00:00:00Z"}, "bad_period"),  # before its own month began
    ],
)
def test_a_signed_report_that_breaks_the_contract_is_refused_whole(client, platform, changes, refusal):
    response = post(client, platform, report(platform, **changes))
    assert (response.status_code, response.json()) == (422, {"code": refusal})
    assert stored() == 0


def test_a_report_from_a_fast_clock_is_refused_and_does_not_hide_the_next_one(client, platform):
    ahead = (datetime.now(UTC) + timedelta(hours=1)).strftime(STAMP)
    response = post(client, platform, report(platform, generated_at=ahead))
    assert (response.status_code, response.json()) == (422, {"code": "future_time"})
    assert stored() == 0
    assert post(client, platform, report(platform)).status_code == 204
    assert stored() == 1


def test_thirteen_months_back_and_a_null_outbox_are_accepted(client, platform):
    body = report(platform, period=months_ago(13), outbox_since=None, through_seq=0, currencies=[])
    assert post(client, platform, body).status_code == 204


def test_size_and_rate_are_bounded(client, platform, monkeypatch):
    assert post(client, platform, report(platform, stream="a" * 20_000)).status_code == 413
    monkeypatch.setattr(sales_totals, "PER_HOUR", 2)
    assert post(client, platform, report(platform)).status_code == 204
    assert post(client, platform, report(platform)).status_code == 429


def test_the_database_refuses_a_change_of_a_stored_report(client, platform):
    post(client, platform, report(platform))
    for sql in ("UPDATE finance_salestotalsreport SET through_seq = 0", "DELETE FROM finance_salestotalsreport"):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql)
    assert stored() == 1


def test_reading_needs_sales_view_and_amounts_also_business_metrics(client, clock, platform):
    sales(client, platform)
    post(client, platform, report(platform))
    path = f"/api/finance/sales-reconciliation/?client={platform.client.pk}&period={month()}"
    both = sign_in(clock, "both@example.test", {"sales.view": "all", "clients.business_metrics": "all"})
    body = both.get(path).json()
    assert body["results"][0]["status"] == "matched"
    assert body["results"][0]["currencies"][0]["stored_events"]["paid_minor"] == 62_674
    reader = sign_in(clock, "reader@example.test", {"sales.view": "all"})
    body = reader.get(path).json()
    assert body["amounts"] == "hidden"
    assert "_minor" not in json.dumps(body["results"])
    assert body["results"][0]["currencies"][0]["orders"] == {"paid_count": 2}
    finance = sign_in(clock, "finance@example.test", {"finance.view": "all", "clients.business_metrics": "all"})
    assert finance.get(path).status_code == 403
    assert both.get(f"/api/finance/sales-reconciliation/?client={platform.client.pk}&period=x").status_code == 400


def test_a_reporting_period_gives_every_month_it_touches(client, clock, platform):
    sales(client, platform)
    post(client, platform, report(platform))
    post(client, platform, report(platform, period=months_ago(13), through_seq=0, currencies=[]))
    reader = sign_in(clock, "both@example.test", {"sales.view": "all", "clients.business_metrics": "all"})
    base = f"/api/finance/sales-reconciliation/?client={platform.client.pk}"
    body = reader.get(f"{base}&period=lifetime").json()
    assert [r["period"] for r in body["results"]] == [month(), months_ago(13)]
    assert body["period"]["from"] == f"{months_ago(13)}-01" and body["series_truncated"] is False
    body = reader.get(f"{base}&period=this_month").json()
    assert [r["period"] for r in body["results"]] == [month()] and body["period"]["name"] == "this_month"
    assert "period" not in reader.get(base).json()
