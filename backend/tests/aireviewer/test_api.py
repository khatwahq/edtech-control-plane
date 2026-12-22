import logging
import uuid

import pytest

from aireviewer.models import AiTenant
from audit.models import AuditEvent
from tests.fleet.conftest import make_client

from .conftest import API, client_path, link

pytestmark = pytest.mark.django_db


def events(action: str) -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))  # guard: unscoped-ok: test


def linked_count() -> int:
    return AiTenant.objects.count()  # guard: unscoped-ok: test


# --- off ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "key"),
    [
        ("", ""),
        ("https://speaking.example.test", ""),
        ("", "k" * 32),
        ("http://speaking.example.test", "k" * 32),
        ("https://user@speaking.example.test", "k" * 32),
        ("https://speaking.example.test/api", "k" * 32),
        ("https://speaking.example.test", "short"),
        ("https://speaking.example.test", "k" * 32 + "\n"),
    ],
)
def test_off_unless_both_settings_are_usable(operator, monkeypatch, url, key):
    monkeypatch.setenv("AI_REVIEWER_BASE_URL", url)
    monkeypatch.setenv("AI_REVIEWER_ADMIN_KEY", key)
    assert operator.get(f"{API}tenants/").json() == {"enabled": False, "results": [], "unlinked": []}
    assert operator.get(f"{API}extra-requests/").json() == {"enabled": False, "results": []}
    response = operator.send("post", client_path(make_client()), {})
    assert (response.status_code, response.json()["code"]) == (409, "ai_reviewer_off")


# --- setting a client up --------------------------------------------------------------------------------------------


def test_set_up_needs_a_step_up_then_creates_and_records(fake, operator, clock):
    client = make_client()
    refused = operator.send("post", client_path(client), {"pool_minutes": 500})
    assert refused.json()["code"] == "step_up_required"
    assert fake.writes() == [] and linked_count() == 0

    body = link(operator, clock, client, pool_minutes=500)
    assert body["adopted"] is False and body["tenant"]["pool_ms"] == 30_000_000
    assert fake.writes() == [
        ("POST", "/admin/tenants", {"slug": client.slug, "name": client.name, "pool_minutes": 500})
    ]
    done = [e.details["phase"] for e in events("aireviewer.tenant_linked") if e.outcome == "success"]
    assert done == ["started", "done"]

    operator.step_up(clock, "aireviewer.tenant")
    again = operator.send("post", client_path(client), {})
    assert again.json()["code"] == "already_linked"
    listed = operator.get(f"{API}tenants/").json()
    assert listed["results"][0]["client"]["slug"] == client.slug and listed["unlinked"] == []


def test_set_up_adopts_the_tenant_with_the_clients_slug(fake, operator, clock):
    client = make_client()
    existing = fake.add_tenant(client.slug)
    body = link(operator, clock, client, pool_minutes=999)
    assert body["adopted"] is True and body["tenant"]["id"] == existing["id"]
    assert fake.writes() == []  # nothing created, and its minutes are not overwritten


@pytest.mark.parametrize("value", [1.5, "10", True, 0, 10_000_001])
def test_minutes_are_whole_numbers(fake, operator, value):
    response = operator.send("post", client_path(make_client()), {"pool_minutes": value})
    assert response.status_code == 400 and fake.calls == []


def test_archived_client_is_refused(fake, operator):
    response = operator.send("post", client_path(make_client(status="archived")), {})
    assert response.json()["code"] == "client_archived" and fake.writes() == []


def test_change_plan(fake, operator, clock):
    client = make_client()
    link(operator, clock, client)
    operator.step_up(clock, "aireviewer.tenant")
    response = operator.send("patch", client_path(client), {"pool_minutes": 7, "status": "suspended"})
    assert response.status_code == 200, response.content
    assert (response.json()["tenant"]["pool_ms"], response.json()["tenant"]["status"]) == (420_000, "suspended")
    event = events("aireviewer.tenant_updated")[-1]
    assert event.details["previous_pool_ms"] == 6_000_000 and event.details["pool_minutes"] == 7


# --- permissions ----------------------------------------------------------------------------------------------------


def test_a_viewer_writes_nothing_and_each_refusal_is_recorded(fake, operator, viewer, clock):
    client = make_client()
    link(operator, clock, client)
    request = fake.add_request(next(iter(fake.tenants.values())))
    before = len(fake.writes())
    for method, path in [
        ("post", client_path(client)),
        ("patch", client_path(client)),
        ("post", client_path(client, "keys/")),
        ("post", client_path(client, f"keys/{uuid.uuid4()}/revoke/")),
        ("post", f"{API}extra-requests/{request['id']}/approve/"),
        ("post", f"{API}extra-requests/{request['id']}/reject/"),
    ]:
        response = viewer.send(method, path, {})
        assert (response.status_code, response.json()["code"]) == (403, "permission_denied"), path
    assert len(fake.writes()) == before
    refused = events("aireviewer.tenant_updated") + events("aireviewer.key_issued")
    assert [e.outcome for e in refused].count("refused") == 6


def test_no_permission_reads_nothing(fake, db, clock):
    from tests.rbac.conftest import sign_in

    nobody = sign_in(clock, "nobody@example.test", {"clients.view": "all"})
    for path in [f"{API}tenants/", f"{API}extra-requests/", f"{API}clients/{uuid.uuid4()}/"]:
        assert nobody.get(path).status_code == 403
    assert fake.calls == []


def test_cost_only_with_the_cost_permission_and_as_whole_numbers(fake, operator, viewer, clock):
    client = make_client()
    link(operator, clock, client)
    usage = operator.get(client_path(client)).json()["usage"]
    assert usage["cost"] == {"amount_micro": 4321, "currency": "USD", "exponent": 6}
    assert "cost" not in viewer.get(client_path(client)).json()["usage"]


# --- keys -----------------------------------------------------------------------------------------------------------


def test_a_new_key_is_returned_once_and_kept_nowhere(fake, operator, clock, caplog):
    caplog.set_level(logging.DEBUG)
    client = make_client()
    link(operator, clock, client)
    path = client_path(client, "keys/")
    assert operator.send("post", path, {"label": "platform"}).json()["code"] == "step_up_required"
    operator.step_up(clock, "aireviewer.key")
    response = operator.send("post", path, {"label": "platform"})
    assert response.status_code == 201, response.content
    raw = fake.issued[0]
    assert response.json()["key"] == raw and response["Cache-Control"] == "no-store"
    assert raw not in operator.get(path).content.decode()
    assert raw not in caplog.text
    assert not any(raw in str(e.details) for e in AuditEvent.objects.all())  # guard: unscoped-ok: test
    assert events("aireviewer.key_issued")[-1].details["credential_ref"] == response.json()["id"]

    operator.step_up(clock, "aireviewer.key")
    revoked = operator.send("post", client_path(client, f"keys/{response.json()['id']}/revoke/"))
    assert revoked.status_code == 200 and revoked.json()["revoked_at"]


def test_a_lost_answer_is_an_unknown_outcome_recorded_and_not_retried(fake, operator, clock):
    client = make_client()
    link(operator, clock, client)
    tenant_id = next(iter(fake.tenants))
    fake.fail[("POST", f"/admin/tenants/{tenant_id}/keys")] = TimeoutError("lost")
    operator.step_up(clock, "aireviewer.key")
    response = operator.send("post", client_path(client, "keys/"), {})
    assert (response.status_code, response.json()["code"]) == (502, "outcome_unknown")
    assert sum(1 for call in fake.writes() if call[1].endswith("/keys")) == 1
    last = events("aireviewer.key_issued")[-1]
    assert (last.outcome, last.details["refusal"], last.details["phase"]) == ("refused", "outcome_unknown", "failed")


# --- extra minutes --------------------------------------------------------------------------------------------------


def test_approval_is_once_and_safe_to_repeat(fake, operator, clock):
    client = make_client()
    link(operator, clock, client)
    request = fake.add_request(next(iter(fake.tenants.values())))
    path = f"{API}extra-requests/{request['id']}/approve/"
    pending = operator.get(f"{API}extra-requests/?status=pending").json()["results"]
    assert pending[0]["client"]["slug"] == client.slug and pending[0]["duration_ms"] == 60_000_000

    assert operator.send("post", path).json()["code"] == "step_up_required"
    operator.step_up(clock, "aireviewer.extra")
    approved = operator.send("post", path)
    assert approved.status_code == 200, approved.content
    assert (approved.json()["status"], approved.json()["already_decided"]) == ("approved", False)
    repeated = operator.send("post", path)  # no step-up: nothing changes
    assert repeated.json()["already_decided"] is True
    other = operator.send("post", f"{API}extra-requests/{request['id']}/reject/")
    assert (other.status_code, other.json()["code"]) == (409, "already_decided")
    assert sum(1 for call in fake.writes() if call[1].endswith("/approve")) == 1


def test_approval_that_lost_the_race_reports_what_happened(fake, operator, clock, monkeypatch):
    client = make_client()
    link(operator, clock, client)
    request = fake.add_request(next(iter(fake.tenants.values())))
    original = fake.route

    def someone_else_first(method, p, query, body):
        if p[0] == "extra-requests" and len(p) == 3:
            fake.requests[p[1]]["status"] = "approved"
        return original(method, p, query, body)

    monkeypatch.setattr(fake, "route", someone_else_first)
    operator.step_up(clock, "aireviewer.extra")
    response = operator.send("post", f"{API}extra-requests/{request['id']}/approve/")
    assert response.status_code == 200 and response.json()["already_decided"] is True


def test_a_request_of_an_unlinked_tenant_is_not_decided(fake, operator):
    request = fake.add_request(fake.add_tenant("someone-else"))
    response = operator.send("post", f"{API}extra-requests/{request['id']}/approve/")
    assert response.json()["code"] == "tenant_not_linked" and fake.writes() == []


# --- a bad service --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ((401, b"{}"), "ai_reviewer_unauthorized"),
        ((302, b""), "ai_reviewer_bad_response"),
        ((200, b"not json"), "ai_reviewer_bad_response"),
        ((200, b'[{"id": 1}]'), "ai_reviewer_bad_response"),
        ((200, b"x" * (1024 * 1024 + 1)), "ai_reviewer_bad_response"),
        (OSError("down"), "ai_reviewer_network"),
    ],
)
def test_bad_answers_are_502_with_a_fixed_code(fake, operator, answer, expected):
    fake.fail[("GET", "/admin/tenants")] = answer
    response = operator.get(f"{API}tenants/")
    assert (response.status_code, response.json()["code"]) == (502, expected)
    assert fake.admin_key not in response.content.decode()


def test_a_float_amount_is_refused(fake, operator, clock):
    client = make_client()
    link(operator, clock, client)
    tenant = next(iter(fake.tenants.values()))
    tenant["pool_ms"] = 1.5
    assert operator.get(client_path(client)).json()["code"] == "ai_reviewer_bad_response"
