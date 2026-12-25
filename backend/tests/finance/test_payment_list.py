"""``GET /api/finance/payments/``: payments over all clients. Made-up amounts in ``XXX``."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from finance import list_params, payment_list
from finance.server_costs import cairo_today
from fleet.models import Client
from tests.fleet.conftest import make_client

from .conftest import sign_in
from .test_hub_money import classify, pay

pytestmark = pytest.mark.django_db

PAYMENTS = "/api/finance/payments/"


def named(name: str) -> Client:
    client = make_client()
    Client.objects.filter(pk=client.pk).update(name=name)  # guard: unscoped-ok: test
    client.refresh_from_db()
    return client


@pytest.fixture
def reader(db, clock):
    return sign_in(clock, "list.viewer@example.test", {"finance.view": "all"})


def get(actor, **params) -> dict:
    response = actor.client.get(PAYMENTS, params)
    assert response.status_code == 200, response.content
    return response.json()


def ids(body: dict) -> list[str]:
    return [row["id"] for row in body["results"]]


def test_newest_first_over_all_clients_with_the_per_client_row(reader):
    today = cairo_today()
    one, two = named("Bluebird Tutors"), named("Client B")
    old = pay(one, 100, on=today - timedelta(days=3))
    first = pay(two, 200)
    second = pay(one, 300)

    body = get(reader)

    assert ids(body) == [str(second.pk), str(first.pk), str(old.pk)]
    assert body["more"] is False and body["total"] == 3
    per_client = reader.client.get(f"/api/finance/clients/{one.pk}/payments/").json()["results"]
    assert [row for row in body["results"] if row["client"]["id"] == str(one.pk)] == per_client


def test_reversed_and_refunded_rows_stay_and_are_marked(reader):
    client = make_client()
    mistake = pay(client, 100)
    reversal = pay(client, 100, "reversal", reverses=mistake)
    refund = pay(client, 40, "refund")

    rows = {row["id"]: row for row in get(reader)["results"]}

    assert rows[str(mistake.pk)]["reversed_by"] == str(reversal.pk)
    assert rows[str(reversal.pk)]["kind"] == "reversal"
    assert rows[str(refund.pk)]["kind"] == "refund"
    assert set(ids(get(reader, kind="payment,refund"))) == {str(mistake.pk), str(refund.pk)}
    assert ids(get(reader, kind="refund")) == [str(refund.pk)]


def test_filters(reader):
    one, two = named("Bluebird Tutors"), named("50% Academy")
    share = pay(one, 100, purpose="revenue_share")
    other = pay(two, 200, purpose="other", on=cairo_today() - timedelta(days=20))
    unsaid = pay(two, 300, purpose=None)

    assert ids(get(reader, client=str(one.pk))) == [str(share.pk)]
    assert ids(get(reader, search=" BLUEbird ")) == [str(share.pk)]
    assert set(ids(get(reader, search="%"))) == {str(other.pk), str(unsaid.pk)}  # a character, not a wildcard
    assert ids(get(reader, purpose="other")) == [str(other.pk)]
    assert ids(get(reader, purpose="none")) == [str(unsaid.pk)]
    assert ids(get(reader, service="lms")) == [str(share.pk)]
    assert set(ids(get(reader, service="none"))) == {str(other.pk), str(unsaid.pk)}
    assert get(reader, method="wallet")["total"] == 0 and get(reader, method="cash")["total"] == 3
    assert set(ids(get(reader, period="7d"))) == {str(share.pk), str(unsaid.pk)}
    assert get(reader, period="lifetime")["total"] == 3
    assert get(reader, period="7d", client=str(two.pk), purpose="other")["total"] == 0
    assert get(reader, kind="", method="", purpose="", service="", search="")["total"] == 3

    classify(unsaid, "revenue_share")  # the purpose and the service as they count now
    assert set(ids(get(reader, purpose="revenue_share", service="lms"))) == {str(share.pk), str(unsaid.pk)}


@pytest.mark.parametrize(
    "params",
    [
        {"client": "x"},
        {"client": ""},
        {"kind": "payment,nope"},
        {"method": "card"},
        {"purpose": "nope"},
        {"service": "nope"},
        {"search": "x" * 201},
        {"search": "a\x00b"},
        {"offset": "-1"},
        {"offset": "1.5"},
        {"period": "nope"},
        {"from": "2026-01-01"},
    ],
)
def test_a_bad_parameter_is_a_400(reader, params):
    assert reader.client.get(PAYMENTS, params).status_code == 400


def test_paging_is_stable_and_total_counts_every_row(reader, monkeypatch):
    monkeypatch.setattr(payment_list, "PAGE", 2)
    client = make_client()
    made = [str(pay(client, 100 + index).pk) for index in range(5)]

    pages = [get(reader, offset=str(offset)) for offset in (0, 2, 4, 6)]

    assert [pk for page in pages for pk in ids(page)] == made[::-1]
    assert [page["more"] for page in pages] == [True, True, False, False]
    assert {page["total"] for page in pages} == {5}
    assert list_params.PAGE == 200


@pytest.mark.parametrize(
    ("perms", "status"),
    [
        ({"finance.view": "all"}, 200),
        ({"finance.record_payment": "all"}, 200),
        ({"finance.manage": "all"}, 403),
        ({"clients.view": "all"}, 403),
    ],
)
def test_the_permission_is_the_per_client_lists(clock, perms, status):
    client = make_client()
    pay(client, 100)
    actor = sign_in(clock, "list.someone@example.test", perms)
    assert actor.client.get(PAYMENTS).status_code == status
    assert actor.client.get(f"/api/finance/clients/{client.pk}/payments/").status_code == status


def test_it_is_read_only(reader):
    assert reader.send("post", PAYMENTS, {}).status_code == 405


def test_the_number_of_queries_does_not_grow_with_the_rows(reader):
    def queries() -> int:
        with CaptureQueriesContext(connection) as seen:
            get(reader)
        return len(seen)

    pay(make_client(), 100)
    queries()  # the first read of a session may do more
    before = queries()
    for _ in range(4):
        client = make_client()
        mistake = pay(client, 100)
        pay(client, 100, "reversal", reverses=mistake)
        classify(pay(client, 100, purpose=None), "upfront")
    assert queries() == before
