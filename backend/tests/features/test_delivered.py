"""Whether a client's servers run its chosen set (``features.delivered``): said only when every server in service
confirmed exactly that set, and nothing newer with another set may be on one of them."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from deployments.models import FeatureDelivery
from features import delivered
from features.models import FeatureFile, SigningRequest

from ..fleet.conftest import make_client, make_server
from .conftest import client_path

pytestmark = pytest.mark.django_db
A, AB = ["exams"], ["exams", "reports"]


@pytest.fixture
def client(db):
    return make_client()


@pytest.fixture
def one(client):
    return make_server(client=client, status="ready")


@pytest.fixture
def two(client):
    return make_server(client=client, status="maintenance")


def file(client, version, enabled, expires_in=30) -> FeatureFile:
    now = timezone.now()
    request = SigningRequest.objects.create(client=client, kind="sign", state="signed")  # guard: unscoped-ok: test
    return FeatureFile.objects.create(  # guard: unscoped-ok: test
        client=client, version=version, issued_at=now, expires_at=now + timedelta(days=expires_in), enabled=enabled,
        request=request, content=b"{}", sha256="0" * 64, state="confirmed", signer_fingerprint="x",
    )  # fmt: skip


def sent(row, server, state="confirmed", result="") -> FeatureDelivery:
    return FeatureDelivery.objects.create(  # guard: unscoped-ok: test
        file=row, client=row.client, server=server, trigger="manual", state=state, result=result
    )


def said(client, chosen=A) -> tuple:
    found = delivered.of(client, chosen)
    return found.state, found.in_service, found.matching


def test_every_server_confirmed_the_set(client, one, two):
    row = file(client, 1, [*A, "suspended_mode"])  # a suspension's own switch is no choice of a person
    assert said(client) == ("nothing", 2, 0)
    sent(row, one)
    assert said(client) == ("partly", 2, 1)
    sent(row, two)
    assert said(client) == ("current", 2, 2) and said(client, AB) == ("other_set", 2, 0)
    assert said(client, None) == ("other_set", 2, 0)  # no set is chosen


def test_a_server_that_took_a_newer_set_is_not_forgotten(client, one, two):
    first, newer = file(client, 1, A), file(client, 2, AB)
    for server in (one, two):
        sent(first, server)
    sent(newer, one), sent(newer, two, "refused", "installer_refused")
    assert said(client) == ("partly", 2, 1) == said(client, AB)


def test_servers_out_of_service_and_new_ones_count_as_they_are(client, one):
    sent(file(client, 1, A), one)
    one.archived_at = timezone.now()
    one.save()
    assert said(client) == ("nothing", 0, 0)
    make_server(client=client, status="ready")  # the replacement has no file
    assert said(client) == ("nothing", 1, 0)


def test_an_expired_file_is_not_delivered(client, one):
    sent(file(client, 1, A, expires_in=-1), one)
    assert said(client) == ("nothing", 1, 0)


@pytest.mark.parametrize("state", ["queued", "running", "unknown"])
def test_a_newer_file_whose_answer_is_not_known_makes_it_uncertain(client, one, state):
    sent(file(client, 1, A), one)
    renewal = sent(file(client, 2, A), one, state)
    assert said(client) == ("current", 1, 1)  # a renewal has the same set: on either file, the set is on
    renewal.delete()
    other = file(client, 3, AB)
    sent(other, one, state)
    assert said(client) == ("nothing", 1, 0) == said(client, AB)
    FeatureDelivery.objects.filter(file=other).update(state="unknown")  # guard: unscoped-ok: test
    sent(other, one, "refused", "installer_refused")  # the later answer counts
    assert said(client) == ("current", 1, 1)


@pytest.mark.parametrize(("state", "result"), [("failed", "mismatch"), ("unknown", "result_disagrees")])
def test_a_server_that_reported_another_file_is_uncertain_until_it_confirms_again(client, one, state, result):
    sent(file(client, 1, A), one)
    second = file(client, 2, A)
    sent(second, one, state, result)
    assert said(client) == ("nothing", 1, 0)
    sent(second, one, "failed", "never_started")
    sent(second, one, "refused", "installer_refused")  # says nothing about the other file
    assert said(client) == ("nothing", 1, 0)
    sent(second, one)
    assert said(client) == ("current", 1, 1)


def test_a_server_that_was_another_clients_meanwhile_must_confirm_again(client, one):
    row = file(client, 1, A)
    sent(row, one)
    theirs = sent(file(make_client(), 1, A), one)
    assert said(client) == ("nothing", 1, 0)
    theirs.state = "unknown"  # the answer was lost: their file may be on it
    theirs.save()
    assert said(client) == ("nothing", 1, 0)
    sent(row, one)
    assert said(client) == ("current", 1, 1)


def test_a_server_that_came_from_another_client_has_none_of_this_one(client, one):
    sent(file(make_client(), 1, A), one)
    assert said(client) == ("nothing", 1, 0)


def test_the_queries_do_not_grow(client, one, two):
    sent(file(client, 1, A), one)
    with CaptureQueriesContext(connection) as few:
        said(client)
    for n in range(2, 12):
        row = file(client, n, A)
        sent(row, one), sent(row, two)
    with CaptureQueriesContext(connection) as many:
        assert said(client) == ("current", 2, 2)
    assert len(few) == len(many) == 2


def test_the_answer_of_the_package_route(manager, client, one):
    sent(file(client, 1, A), one)
    body = manager.get(client_path(client)).json()
    assert (body["delivered"], body["delivery"]) == (False, "other_set")
    assert body["servers"] == {"in_service": 1, "matching": 0} and "suspended" not in body["note"]
    client.status = "suspended"
    client.save()
    assert manager.get(client_path(client)).json()["note"].endswith("The client is suspended.")
