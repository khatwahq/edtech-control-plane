"""``POST /hooks/sales/`` and ``GET /api/finance/sales-events/`` (``edtech-sales/1``). Keys are generated per test;
names are neutral and amounts made up, in ``XXX``. The event and payload shapes are those of the platform's sender."""

from __future__ import annotations

import json
import uuid

import pytest
from django.core.cache import cache
from django.db import DatabaseError, connection, transaction

from audit.models import AuditEvent
from finance import report_signature
from finance.models import ReportSigningKey, SalesEvent, SalesEventCandidate
from fleet.models import Client
from monitoring import tokens
from notifications.models import Alert
from tests.fleet.conftest import make_server

from .conftest import sign_in
from .monthly_kit import IP, OTHER_IP, Platform, Signer

pytestmark = pytest.mark.django_db

URL = "/hooks/sales/"
STREAM = "stream-of-this-agent-000"


@pytest.fixture(autouse=True)
def receiver(settings):
    settings.SALES_RECEIVER_ENABLED = True
    cache.clear()


@pytest.fixture
def platform():
    platform = Platform()
    platform.trust()
    return platform


def event(seq: int, **changes) -> dict:
    return {
        "event_id": str(uuid.UUID(int=seq)),
        "seq": seq,
        "order_ref": f"ORD-{seq}",
        "kind": "paid",
        "amount_minor": 31_337,
        "currency": "XXX",
        "exponent": 2,
        "occurred_at": "2027-01-02T09:00:00Z",
        "order_status": "PAID",
        **changes,
    }


def payload(platform, events, **changes) -> bytes:
    body = {
        "schema": "edtech-sales/1",
        "server": str(platform.server.pk),
        "client": platform.client.slug,
        "stream": STREAM,
        "events": events,
        **changes,
    }
    return json.dumps(body, separators=(",", ":")).encode()


def post(http, platform, body: dict, *, ip: str = IP, bearer: str | None = None):
    extra = {"HTTP_AUTHORIZATION": f"Bearer {platform.bearer if bearer is None else bearer}"}
    return http.generic(
        "POST", URL, json.dumps(body).encode(), content_type="application/json", REMOTE_ADDR=ip, **extra
    )


def send(http, platform, events, *, signer: Signer | None = None, present: bool = False, **changes):
    signed = (signer or platform.signer).envelope(
        payload(platform, events, **changes), present=present, prefix=report_signature.SALES_PREFIX
    )
    return post(http, platform, signed)


def stored() -> list[int]:
    return list(SalesEvent.objects.values_list("seq", flat=True).order_by("seq"))  # guard: unscoped-ok: test


def alerts(kind: str) -> int:
    return Alert.objects.filter(kind=kind).count()  # guard: unscoped-ok: test


def test_off_by_default_answers_410_and_keeps_nothing(client, platform, settings):
    settings.SALES_RECEIVER_ENABLED = False
    response = send(client, platform, [event(1)])
    assert (response.status_code, response.json()) == (410, {"code": "sales_disabled"})
    assert stored() == []


def test_a_batch_is_stored_once_however_often_it_is_sent(client, platform):
    batch = [
        event(1),
        event(2, kind="reversed", order_status="CANCELLED"),
        event(3, amount_minor=-500, kind="adjusted"),
    ]
    for _ in range(2):
        response = send(client, platform, batch)
        assert (response.status_code, response.json()) == (200, {"accepted_through": 3})
    assert stored() == [1, 2, 3]
    assert not SalesEventCandidate.objects.exists()  # guard: unscoped-ok: test


def test_nothing_after_a_gap_is_kept_and_the_gap_alerts(client, platform):
    response = send(client, platform, [event(1), event(3)])
    assert response.json() == {"accepted_through": 1}
    assert stored() == [1]
    assert alerts("finance.sales_gap") == 1
    assert send(client, platform, [event(2), event(3)]).json() == {"accepted_through": 3}


@pytest.mark.parametrize(
    "second",
    [event(1, amount_minor=1), event(2, event_id=str(uuid.UUID(int=1)))],
    ids=["same seq", "same event id"],
)
def test_other_content_under_a_held_identity_is_kept_apart_and_alerts(client, platform, second):
    send(client, platform, [event(1)])
    for _ in range(2):
        assert send(client, platform, [second]).json() == {"accepted_through": second["seq"]}
    assert stored() == [1]
    assert SalesEvent.objects.get().amount_minor == 31_337  # guard: unscoped-ok: test
    assert SalesEventCandidate.objects.count() == 1  # guard: unscoped-ok: test
    assert alerts("finance.sales_conflict") == 1
    audited = AuditEvent.objects.get(action="finance.sales_candidate_kept")  # guard: unscoped-ok: test
    assert "amount" not in json.dumps(audited.details)


def second_server(platform) -> Platform:
    """Another server record of the same client, as after a move or a re-registration, with its own token and key."""
    other = object.__new__(Platform)
    other.client = platform.client
    other.server = make_server(client=platform.client, status="ready", address=OTHER_IP)
    other.bearer = tokens._new(other.server, None).bearer
    other.signer = Signer()
    other.trust()
    return other


def send_from(http, server: Platform, events):
    signed = server.signer.envelope(payload(server, events), prefix=report_signature.SALES_PREFIX)
    return post(http, server, signed, ip=server.server.address)


def make_source(platform, server: Platform | None):
    Client.objects.filter(pk=platform.client.pk).update(  # guard: unscoped-ok: test
        business_source=server.server if server else None
    )


def test_new_server_record_seq_continues_from_n(client, platform):
    make_source(platform, platform)
    assert send(client, platform, [event(1), event(2)]).json() == {"accepted_through": 2}
    new = second_server(platform)
    make_source(platform, new)
    # an event the old server delivered but never acked comes again from the copied database: held once
    assert send_from(client, new, [event(2), event(3)]).json() == {"accepted_through": 3}
    assert stored() == [1, 2, 3]
    assert alerts("finance.sales_gap") == 0
    assert alerts("finance.sales_conflict") == 0


def test_only_the_business_source_adds_to_the_clients_stream(client, platform):
    make_source(platform, platform)
    send(client, platform, [event(1)])
    new = second_server(platform)
    response = send_from(client, new, [event(2)])
    assert (response.status_code, response.json()) == (403, {"code": "not_business_source"})
    make_source(platform, new)
    assert send_from(client, new, [event(2)]).status_code == 200
    stale = send(client, platform, [event(3, event_id=str(uuid.UUID(int=99)))])  # the old server went its own way
    assert stale.status_code == 403
    assert send_from(client, new, [event(3)]).json() == {"accepted_through": 3}
    assert not SalesEventCandidate.objects.exists()  # guard: unscoped-ok: test
    assert alerts("finance.sales_other_server") == 2


def test_with_no_business_source_and_two_servers_nothing_is_kept(client, platform):
    second_server(platform)
    make_source(platform, None)
    assert send(client, platform, [event(1)]).status_code == 403
    assert stored() == []


def test_a_restored_platform_database_overwrites_nothing_and_goes_on(client, platform):
    send(client, platform, [event(1), event(2)])
    again = event(2, event_id=str(uuid.UUID(int=99)), order_ref="ORD-99")  # the number given out a second time
    assert send(client, platform, [again, event(3)]).json() == {"accepted_through": 3}
    assert stored() == [1, 2, 3]
    assert SalesEventCandidate.objects.get().order_ref == "ORD-99"  # guard: unscoped-ok: test
    assert alerts("finance.sales_conflict") == 1


def test_the_database_refuses_a_change_of_a_stored_event(client, platform):
    send(client, platform, [event(1)])
    for sql in ("UPDATE finance_salesevent SET amount_minor = 0", "DELETE FROM finance_salesevent"):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql)
    assert stored() == [1]


def test_token_and_source_are_checked_first(client, platform):
    signed = platform.signer.envelope(payload(platform, [event(1)]), prefix=report_signature.SALES_PREFIX)
    assert post(client, platform, signed, bearer="").status_code == 401
    assert post(client, platform, signed, ip=OTHER_IP).json() == {"code": "wrong_source"}
    assert stored() == []


def test_the_monthly_reports_signature_domain_is_not_accepted(client, platform):
    signed = platform.signer.envelope(payload(platform, [event(1)]))  # signed with edtech-monthly/1
    assert post(client, platform, signed).json() == {"code": "bad_signature"}
    assert stored() == []


def test_a_first_seen_key_is_pending_until_a_person_trusts_it(client):
    platform = Platform()
    response = send(client, platform, [event(1)], present=True)
    assert (response.status_code, response.json()) == (422, {"code": "key_pending"})
    key = ReportSigningKey.objects.get()  # guard: unscoped-ok: test
    assert key.state == ReportSigningKey.State.PENDING
    assert stored() == []


def test_an_unknown_key_without_its_public_half_is_refused(client, platform):
    assert send(client, platform, [event(1)], signer=Signer()).json() == {"code": "unknown_key"}


@pytest.mark.parametrize(
    "events, changes, refusal",
    [
        ([{**event(1), "student": "a name"}], {}, "unknown_field"),
        ([{k: v for k, v in event(1).items() if k != "currency"}], {}, "missing_field"),
        ([event(1, amount_minor=1.5)], {}, "bad_number"),
        ([event(1, amount_minor=True)], {}, "bad_number"),
        ([event(2), event(1)], {}, "seq_order"),
        ([], {}, "bad_list"),
        ([event(n) for n in range(1, 52)], {}, "bad_list"),
        ([event(1)], {"schema": "edtech-sales/2"}, "bad_schema"),
        ([event(1)], {"server": str(uuid.UUID(int=9))}, "wrong_server"),
        ([event(1)], {"client": "another-client"}, "wrong_client"),
        ([event(1, kind="refund")], {}, "unknown_value"),
        ([event(1, order_status="REFUNDED")], {}, "unknown_value"),
    ],
)
def test_a_signed_batch_that_breaks_the_contract_is_refused_whole(client, platform, events, changes, refusal):
    response = send(client, platform, events, **changes)
    assert (response.status_code, response.json()) == (422, {"code": refusal})
    assert stored() == []


def test_batches_per_server_an_hour_are_bounded(client, platform, settings):
    settings.SALES_BATCHES_PER_HOUR = 1
    assert send(client, platform, [event(1)]).status_code == 200
    assert send(client, platform, [event(2)]).status_code == 429


def test_only_post(client):
    assert client.get(URL).status_code == 405


def test_reading_needs_sales_view_and_amounts_also_business_metrics(client, clock, platform):
    send(client, platform, [event(1), event(2)])
    path = f"/api/finance/sales-events/?client={platform.client.pk}"
    both = sign_in(clock, "both@example.test", {"sales.view": "all", "clients.business_metrics": "all"})
    body = both.get(path).json()
    assert [row["seq"] for row in body["results"]] == [2, 1]
    assert body["results"][0]["amount_minor"] == 31_337
    reader = sign_in(clock, "reader@example.test", {"sales.view": "all"})
    body = reader.get(path).json()
    assert body["amounts"] == "hidden"
    assert all("amount_minor" not in row for row in body["results"])
    finance = sign_in(clock, "finance@example.test", {"finance.view": "all", "clients.business_metrics": "all"})
    assert finance.get(path).status_code == 403
