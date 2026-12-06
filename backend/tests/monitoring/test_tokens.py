"""Report tokens (observability O2): issue and rotate by an Owner holding servers.secrets with a fresh step-up, the
token shown once and stored hashed; revoke by any holder of servers.secrets with a step-up; every change audited with
public ids only. servers.secrets is dangerous, like servers.set_host_key."""

from __future__ import annotations

import json

import pytest

from audit.models import AuditEvent
from core.security import constant_time_equals
from monitoring import tokens
from monitoring.models import ReportToken
from rbac import catalog

from .conftest import IP, make_client, make_server, sign_in

pytestmark = pytest.mark.django_db
PURPOSE = "servers.secrets"


@pytest.fixture
def server(db):
    return make_server(client=make_client(), status="ready", address=IP)


def path(server, action=""):
    return f"/api/servers/{server.pk}/report-tokens/" + (f"{action}/" if action else "")


def rows(server):
    return list(ReportToken.objects.filter(server=server).order_by("created_at"))  # guard: unscoped-ok: test


def events(action):
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))  # guard: unscoped-ok: test


def test_servers_secrets_is_dangerous_and_needs_its_own_step_up_purpose():
    from accounts.services import STEP_UP_PURPOSES

    assert catalog.get("servers.secrets").dangerous
    assert PURPOSE in STEP_UP_PURPOSES


def test_an_owner_issues_a_token_once_with_a_fresh_step_up(owner, clock, server):
    refused = owner.send("post", path(server, "issue"))
    assert refused.status_code == 403 and refused.json()["code"] == "step_up_required"
    assert not rows(server)
    owner.step_up(clock, PURPOSE)
    response = owner.send("post", path(server, "issue"))
    assert response.status_code == 201 and response["Cache-Control"] == "no-store"
    bearer = response.json()["token"]
    key_id, secret = bearer.split(".")
    (row,) = rows(server)
    assert row.key_id == key_id and response.json()["key_id"] == key_id
    assert constant_time_equals(tokens.digest(secret), row.secret_sha256)
    assert tokens.BEARER.fullmatch(f"Bearer {bearer}")
    refusal, event = events("report_token.issued")
    assert refusal.outcome == "refused" and refusal.details == {"refusal": "step_up_required"}
    assert event.details == {"public_id": key_id} and secret not in json.dumps(event.details)
    listed = owner.get(path(server)).json()["results"]
    assert [item["key_id"] for item in listed] == [key_id]
    assert secret not in json.dumps(listed) and "secret_sha256" not in json.dumps(listed)
    exists = owner.send("post", path(server, "issue"))
    assert exists.status_code == 409 and exists.json()["code"] == "token_exists"
    spent = owner.send("post", path(server, "revoke"))
    assert spent.status_code == 403 and spent.json()["code"] == "step_up_required"  # the proof was spent


def test_a_step_up_for_another_purpose_does_not_count(owner, clock, server):
    owner.step_up(clock, "servers.set_host_key")
    assert owner.send("post", path(server, "issue")).json()["code"] == "step_up_required"


def test_a_holder_who_is_not_an_owner_cannot_see_a_new_token(clock, server):
    holder = sign_in(clock, "secrets@example.test", {"servers.view": "all", "servers.secrets": "all"})
    holder.step_up(clock, PURPOSE)
    response = holder.send("post", path(server, "issue"))
    assert response.status_code == 403 and response.json()["code"] == "token_owner_required"
    assert not rows(server)
    assert events("report_token.issued")[0].outcome == "refused"


def test_without_servers_secrets_every_change_is_refused(clock, server):
    manager = sign_in(clock, "manager@example.test", {"servers.view": "all", "servers.manage": "all"})
    for action in ("issue", "rotate", "revoke"):
        assert manager.send("post", path(server, action)).status_code == 403
    assert manager.get(path(server)).status_code == 200  # a server reader sees the key ids and dates


def test_a_server_out_of_service_gets_no_token(owner, clock):
    for status in ("planned", "decommissioned"):
        planned = make_server(status=status, address="11.0.0.5")
        owner.step_up(clock, PURPOSE)
        response = owner.send("post", path(planned, "issue"))
        assert response.status_code == 409 and response.json()["code"] == "not_in_service"


def test_rotate_adds_a_second_token_and_refuses_a_second_rotation(owner, clock, server):
    owner.step_up(clock, PURPOSE)
    assert owner.send("post", path(server, "rotate")).json()["code"] == "no_token"
    owner.step_up(clock, PURPOSE)
    first = owner.send("post", path(server, "issue")).json()["key_id"]
    owner.step_up(clock, PURPOSE)
    rotated = owner.send("post", path(server, "rotate"))
    assert rotated.status_code == 201 and rotated["Cache-Control"] == "no-store"
    old, new = rows(server)
    assert old.revoked_at is None and new.replaces_id == old.pk and new.key_id == rotated.json()["key_id"]
    (event,) = events("report_token.rotated")
    assert event.details == {"public_id": new.key_id, "replaces": first}
    owner.step_up(clock, PURPOSE)
    pending = owner.send("post", path(server, "rotate"))
    assert pending.status_code == 409 and pending.json()["code"] == "rotation_pending"


def test_revoke_ends_every_live_token_and_needs_no_owner(owner, clock, server):
    owner.step_up(clock, PURPOSE)
    owner.send("post", path(server, "issue"))
    owner.step_up(clock, PURPOSE)
    owner.send("post", path(server, "rotate"))
    holder = sign_in(clock, "revoker@example.test", {"servers.view": "all", "servers.secrets": "all"})
    assert holder.send("post", path(server, "revoke")).json()["code"] == "step_up_required"
    holder.step_up(clock, PURPOSE)
    response = holder.send("post", path(server, "revoke"))
    assert response.status_code == 200
    assert all(row.ended == "revoked" and row.revoked_at for row in rows(server))
    (event,) = [e for e in events("report_token.revoked") if e.outcome == "success"]
    assert event.details == {"public_ids": [row.key_id for row in rows(server)], "reason": "revoked"}
    holder.step_up(clock, PURPOSE)
    assert holder.send("post", path(server, "revoke")).json()["code"] == "no_token"
    owner.step_up(clock, PURPOSE)
    assert owner.send("post", path(server, "issue")).status_code == 201  # a new one after a revoke


def test_an_unknown_or_unreadable_server_is_404(owner, clock):
    import uuid

    owner.step_up(clock, PURPOSE)
    assert owner.send("post", f"/api/servers/{uuid.uuid4()}/report-tokens/issue/").status_code == 404
