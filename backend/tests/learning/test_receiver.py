"""``POST /hooks/learning/`` and the switch for each client (docs/design/DATA_LAYER.md §13.5, §13.8). Keys are made in
the test, names are neutral and every number is made up."""

from __future__ import annotations

import gzip
import json
import random
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from audit.models import AuditEvent
from finance import report_signature
from finance.models import ReportSigningKey
from fleet.models import Client
from learning import document, receiver
from learning.models import AppendOnlyError, LearningCollection, LearningDocument
from notifications.models import Alert
from tests.finance.monthly_kit import IP, OTHER_IP, Platform, Signer
from tests.fleet.conftest import make_server
from tests.rbac.conftest import clock, sign_in  # noqa: F401  (clock: a fixture)

from .test_document import PAYLOAD

pytestmark = pytest.mark.django_db

URL = "/hooks/learning/"
PREFIX = report_signature.LEARNING_PREFIX


@pytest.fixture(autouse=True)
def receiver_on(settings):
    settings.LEARNING_RECEIVER_ENABLED = True
    cache.clear()


@pytest.fixture
def platform():
    platform = Platform()
    platform.trust()
    LearningCollection.objects.create(client=platform.client, enabled=True)  # guard: unscoped-ok: test
    return platform


def doc(platform, **changes) -> dict:
    data = json.loads(PAYLOAD)
    return {**data, "server": str(platform.server.pk), "client": platform.client.slug, **changes}


def post(http, platform, body: bytes, *, ip=IP, **headers):
    return http.generic(
        "POST",
        URL,
        body,
        content_type="application/json",
        REMOTE_ADDR=ip,
        HTTP_AUTHORIZATION=f"Bearer {platform.bearer}",
        **headers,
    )


def send(http, platform, data=None, *, signer=None, prefix=PREFIX, present=False, packed=True, **kw):
    payload = document.canonical(data if data is not None else doc(platform))
    body = json.dumps((signer or platform.signer).envelope(payload, prefix=prefix, present=present)).encode()
    if packed:
        return post(http, platform, gzip.compress(body), HTTP_CONTENT_ENCODING="gzip", **kw)
    return post(http, platform, body, **kw)


def rows(platform):
    return list(LearningDocument.objects.filter(client=platform.client).order_by("revision"))  # guard: unscoped-ok


def refused(response, status: int, why: str) -> None:
    assert (response.status_code, response.json()["code"]) == (status, why)
    assert LearningDocument.objects.count() == 0  # guard: unscoped-ok: test


# --- what is kept ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("packed", [True, False])
def test_a_document_is_kept_as_it_was_signed(client, platform, packed):
    data = doc(platform)
    assert send(client, platform, data, packed=packed).status_code == 204
    (row,) = rows(platform)
    payload = bytes(row.payload)
    assert payload == document.canonical(data)
    assert report_signature.verify(platform.signer.public, bytes(row.signature), payload, PREFIX)
    assert (str(row.day), row.revision, row.has_state) == (data["day"], 1, True)
    assert row.content_sha256 == document.content_sha256(data)
    assert row.server_id == platform.server.pk


def test_the_same_document_again_writes_nothing(client, platform):
    assert send(client, platform).status_code == 204
    later = doc(platform, generated_at="2026-12-02T00:20:00Z")  # the same content, made again
    assert send(client, platform, later).status_code == 204
    assert len(rows(platform)) == 1


def test_a_higher_revision_and_a_late_lower_one_are_both_kept(client, platform):
    assert send(client, platform, doc(platform, revision=3, state=None)).status_code == 204
    assert send(client, platform, doc(platform, revision=2)).status_code == 204
    assert [(row.revision, row.has_state) for row in rows(platform)] == [(2, True), (3, False)]


def test_the_same_revision_with_other_content_is_refused_and_told_the_highest(client, platform):
    send(client, platform)
    send(client, platform, doc(platform, revision=5, state=None))
    response = send(client, platform, doc(platform, state=None))
    assert response.status_code == 409
    assert response.json() == {"code": "conflict", "highest_revision": 5}
    assert [row.revision for row in rows(platform)] == [1, 5]
    alert = Alert.objects.get(kind="learning.conflict")  # guard: unscoped-ok: test
    event = AuditEvent.objects.get(action="learning.conflict")  # guard: unscoped-ok: test
    assert event.outcome == "refused" and event.details["revision"] == 1
    ids_and_hashes = {"client_id", "server_id", "day", "revision", "content_sha256", "kept_content_sha256"}
    assert set(event.details) <= ids_and_hashes  # no figure of the document
    assert "240" not in alert.text.replace(platform.client.name, "").replace(platform.server.label, "")


def test_the_state_of_a_day_is_taken_once(client, platform):
    send(client, platform)
    again = send(client, platform, doc(platform, revision=2))
    assert (again.status_code, again.json()["code"]) == (422, "state_twice")
    assert send(client, platform, doc(platform, revision=2, state=None)).status_code == 204
    assert send(client, platform).status_code == 204  # the first one again is still "already here"
    assert [(row.revision, row.has_state) for row in rows(platform)] == [(1, True), (2, False)]


def many(platform, count: int) -> None:
    key = ReportSigningKey.objects.get(server=platform.server)  # guard: unscoped-ok: test
    LearningDocument.objects.bulk_create(  # guard: unscoped-ok: test
        LearningDocument(
            client=platform.client,
            server=platform.server,
            signer=key,
            day="2026-11-30",
            revision=number,
            generated_at=timezone.now(),
            has_state=False,
            content_sha256=f"{number:064d}",
            payload=b"{}",
            payload_sha256="0" * 64,
            signature=b"0" * 64,
            received_at=timezone.now(),
        )
        for number in range(1, count + 1)
    )


@pytest.mark.parametrize(("held", "status", "alerts"), [(30, 204, 0), (31, 204, 1), (99, 204, 1), (100, 422, 1)])
def test_a_day_that_keeps_changing_is_told_and_then_refused(client, platform, held, status, alerts):
    many(platform, held)
    response = send(client, platform, doc(platform, revision=500, state=None))
    assert response.status_code == status
    assert len(rows(platform)) == held + (status == 204)
    assert Alert.objects.filter(kind="learning.many_revisions").count() == alerts  # guard: unscoped-ok: test
    if status != 204:
        assert response.json()["code"] == "too_many_revisions"


# --- the switches ----------------------------------------------------------------------------------------------------


def test_the_panel_switch_is_off_by_default(client, platform, settings):
    from config.settings import base

    assert base.LEARNING_RECEIVER_ENABLED is False
    settings.LEARNING_RECEIVER_ENABLED = False
    refused(send(client, platform), 410, "learning_disabled")


@pytest.mark.parametrize("row", [False, True])
def test_a_client_is_off_until_it_is_switched_on(client, platform, row):
    switches = LearningCollection.objects.filter(client=platform.client)  # guard: unscoped-ok: test
    if row:
        switches.update(enabled=False)
    else:
        switches.delete()
    refused(send(client, platform), 410, "client_off")


def test_a_client_switched_off_while_the_body_is_read(client, platform, monkeypatch):
    answers = iter([True, False])
    monkeypatch.setattr(receiver, "_collected", lambda client_id: next(answers))
    refused(send(client, platform), 410, "client_off")


# --- who may send ----------------------------------------------------------------------------------------------------


def test_no_token_and_another_address(client, platform):
    platform.bearer, real = "nothing", platform.bearer
    assert send(client, platform).status_code == 401
    platform.bearer = real
    refused(send(client, platform, ip=OTHER_IP), 403, "wrong_source")


def test_an_unknown_key_waits_for_a_person(client, platform):
    other = Signer()
    refused(send(client, platform, signer=other), 422, "unknown_key")
    refused(send(client, platform, signer=other, present=True), 422, "key_pending")
    refused(send(client, platform, signer=other), 422, "key_pending")
    assert AuditEvent.objects.filter(action="learning.key_refused").exists()  # guard: unscoped-ok: test


def test_a_signature_for_another_kind_of_document_is_refused(client, platform):
    refused(send(client, platform, prefix=report_signature.PREFIX), 422, "bad_signature")
    refused(send(client, platform, prefix=report_signature.SALES_PREFIX), 422, "bad_signature")


def test_a_document_of_another_server_or_client(client, platform):
    refused(send(client, platform, doc(platform, server="00000000-0000-4000-8000-000000000009")), 422, "wrong_server")
    refused(send(client, platform, doc(platform, client="somebody-else")), 422, "wrong_client")


def test_only_the_business_source_is_kept(client, platform):
    other = make_server(client=platform.client, status="ready", address="11.0.0.7")
    Client.objects.filter(pk=platform.client.pk).update(business_source=other)  # guard: unscoped-ok: test
    refused(send(client, platform), 403, "not_business_source")
    assert Alert.objects.filter(kind="learning.other_server").count() == 1  # guard: unscoped-ok: test


def test_requests_of_an_hour(client, platform, settings):
    settings.LEARNING_DOCUMENTS_PER_HOUR = 1
    assert send(client, platform).status_code == 204
    assert send(client, platform).json()["code"] == "too_many"


# --- the body --------------------------------------------------------------------------------------------------------


def test_a_small_body_that_unpacks_to_a_huge_one_is_refused_early(client, platform, monkeypatch):
    bomb = gzip.compress(b"a" * (100 * 1024 * 1024))
    assert len(bomb) < receiver.MAX_SENT
    seen = []
    real = receiver.zlib.decompressobj

    class Watched:
        def __init__(self, **kw):
            self.inner = real(**kw)

        def decompress(self, data, most):
            out = self.inner.decompress(data, most)
            seen.append(len(out))
            return out

    monkeypatch.setattr(receiver.zlib, "decompressobj", Watched)
    refused(post(client, platform, bomb, HTTP_CONTENT_ENCODING="gzip"), 413, "too_large")
    assert seen == [receiver.MAX_ENVELOPE + 1]


def test_bodies_that_are_not_one_whole_gzip(client, platform):
    good = gzip.compress(b"{}")
    for body in (b"plain", good[:-4], good + b"more", good + good):
        refused(post(client, platform, body, HTTP_CONTENT_ENCODING="gzip"), 422, "bad_encoding")
    refused(post(client, platform, good, HTTP_CONTENT_ENCODING="br"), 415, "content_encoding")
    refused(post(client, platform, good, HTTP_CONTENT_ENCODING="gzip, gzip"), 415, "content_encoding")
    refused(post(client, platform, b"a" * (receiver.MAX_SENT + 1)), 413, "too_large")
    refused(post(client, platform, b"{}"), 422, "bad_envelope")


def test_the_other_paths_still_take_no_encoding(client, platform, settings):
    settings.SALES_RECEIVER_ENABLED = True
    response = client.generic(
        "POST",
        "/hooks/sales/",
        gzip.compress(b"{}"),
        content_type="application/json",
        REMOTE_ADDR=IP,
        HTTP_AUTHORIZATION=f"Bearer {platform.bearer}",
        HTTP_CONTENT_ENCODING="gzip",
    )
    assert response.json()["code"] == "content_encoding"


def test_a_document_against_the_rules_and_one_from_the_future(client, platform):
    small = doc(platform)
    small["state"]["activity"]["active_30d"] = 3
    refused(send(client, platform, small), 422, "small_count")
    ahead = (timezone.now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    refused(send(client, platform, doc(platform, generated_at=ahead)), 422, "future_time")


def test_a_document_at_every_cap_fits_when_it_is_compressed(client, platform):
    """The caps of §13.7 with numbers as varied as real ones: a real document is much smaller."""
    chance = random.Random(1)  # noqa: S311  (made-up numbers for a size, the same every time)
    n = chance.randint
    data = doc(platform)
    data["state"]["courses"] = [
        {
            "id": course,
            "title": None,
            "lectures": [
                {"id": course * 1000 + i, "opened": n(5000, 9999), "completed": n(10, 2000), "reached": n(2000, 4900)}
                for i in range(document.MAX_LECTURES)
            ],
        }
        for course in range(1, document.MAX_COURSES + 1)
    ]
    data["counts"]["exams"] = [
        {
            "id": exam,
            "title": None,
            "attempts": n(5000, 9999),
            "retakes": n(10, 999),
            "ungraded": 0,
            "with_pass_mark": 4000,
            "passed": (passed := n(100, 3900)),
            "failed": 4000 - passed,
            "score_sum": n(10**6, 10**7),
        }
        for exam in range(1, document.MAX_EXAMS + 1)
    ]
    data["counts"]["questions"] = [
        {
            "id": 90000 + i,
            "exam_id": 1 + i // 3,
            "answered": n(1000, 9999),
            "marks_earned": n(10**4, 10**5),
            "marks_possible": n(10**5, 10**6),
            "small_side": None,
        }
        for i in range(document.MAX_QUESTIONS)
    ]
    payload = document.canonical(data)
    body = gzip.compress(json.dumps(platform.signer.envelope(payload, prefix=PREFIX)).encode())
    assert len(payload) > 370_000 and len(body) < 128_000  # half of the edge's 256KB
    assert send(client, platform, data).status_code == 204


# --- nothing changes a document ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE learning_learningdocument SET revision = 9",
        "DELETE FROM learning_learningdocument",
        "TRUNCATE learning_learningdocument",
    ],
)
def test_the_database_refuses_a_change(client, platform, sql):
    send(client, platform)
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(sql)
    assert len(rows(platform)) == 1


def test_the_model_refuses_a_change(client, platform):
    send(client, platform)
    (row,) = rows(platform)
    everything = LearningDocument.objects.all()  # guard: unscoped-ok: test
    for change in (row.save, row.delete, everything.delete, lambda: everything.update(revision=2)):
        with pytest.raises(AppendOnlyError):
            change()


# --- the switch's page ------------------------------------------------------------------------------------------------


READ = {"clients.business_metrics": "all"}
WRITE = {**READ, "clients.manage": "all"}


def path(platform) -> str:
    return f"/api/clients/{platform.client.pk}/learning/"


def test_turning_a_client_on_and_off(clock):  # noqa: F811
    platform = Platform()
    actor = sign_in(clock, "switch@example.test", WRITE)
    first = actor.get(path(platform)).json()
    assert first == {"panel_enabled": True, "enabled": False, "version": 0, "days": []}
    answer = actor.send("put", path(platform), {"enabled": True, "version": 0})
    assert (answer.status_code, answer.json()["enabled"], answer.json()["version"]) == (200, True, 1)
    stale = actor.send("put", path(platform), {"enabled": False, "version": 0})
    assert (stale.status_code, stale.json()["code"]) == (409, "stale_version")
    actor.send("put", path(platform), {"enabled": True, "version": 1})  # already so: nothing is written
    assert actor.send("put", path(platform), {"enabled": False, "version": 1}).json()["enabled"] is False
    events = AuditEvent.objects.filter(action="learning.collection_changed", outcome="success")  # guard: unscoped-ok
    assert sorted(event.details["enabled"] for event in events) == [False, True]


def test_the_page_lists_the_days_and_no_figure(client, platform, clock):  # noqa: F811
    send(client, platform)
    send(client, platform, doc(platform, revision=4, state=None))
    (day,) = sign_in(clock, "reader@example.test", READ).get(path(platform)).json()["days"]
    assert (day["day"], day["revision"], day["documents"]) == ("2026-11-30", 4, 2)
    assert set(day) == {"day", "revision", "documents", "received_at"}


def test_who_may_read_and_who_may_switch(platform, clock):  # noqa: F811
    reader = sign_in(clock, "reader@example.test", READ)
    manager = sign_in(clock, "manager@example.test", {"clients.manage": "all", "clients.view": "all"})
    body = {"enabled": False, "version": 1}
    assert reader.get(path(platform)).status_code == 200
    assert reader.send("put", path(platform), body).status_code == 403
    assert manager.get(path(platform)).status_code == 403
    assert manager.send("put", path(platform), body).status_code == 403
    assert LearningCollection.objects.get(client=platform.client).enabled  # guard: unscoped-ok: test


def test_an_archived_client_is_not_switched_on(clock):  # noqa: F811
    platform = Platform(status=Client.Status.ARCHIVED)
    actor = sign_in(clock, "switch@example.test", WRITE)
    answer = actor.send("put", path(platform), {"enabled": True, "version": 0})
    assert (answer.status_code, answer.json()["code"]) == (409, "archived")
