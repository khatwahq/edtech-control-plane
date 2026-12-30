"""Making a server's SSH keys from the panel (deployments.ssh_keys): who may ask, what is made, and what never leaves
the ssh-worker. No connection is opened."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from deployments import ssh_keys
from deployments.models import ServerKeyRequest, ServerPrepare
from fleet import services as fleet
from fleet.models import Server, ServerCredential
from remote import keys, prepare_jobs

from .conftest import events
from .test_prepare import (  # noqa: F401
    LABEL,
    boss,
    url,
    world,
)

BOOTSTRAP, OPS = ServerCredential.Kind.SSH_BOOTSTRAP, ServerCredential.Kind.SSH_EDTECH_OPS


@pytest.fixture(autouse=True)
def queued(monkeypatch):
    calls = []
    monkeypatch.setattr(ssh_keys, "_send", lambda pk: calls.append(str(pk)))
    return calls


@pytest.fixture
def bare(world):  # noqa: F811
    """The server as the wizard leaves it: no keys."""
    ServerCredential.objects.filter(server=world.server).delete()  # guard: unscoped-ok: test
    return world


def ask(actor, clock, world, step_up=True, **body):  # noqa: F811
    if step_up:
        actor.step_up(clock, "deploy.provision")
    return actor.send("post", url(world, "keys"), body)


def active(world, kind):  # noqa: F811
    return fleet.active_ssh_key(world.server.pk, kind)


def test_the_owner_asks_and_the_worker_makes_both(boss, clock, bare, queued, django_capture_on_commit_callbacks):  # noqa: F811
    assert boss.get(url(bare)).json()["keys_request"] is None
    with django_capture_on_commit_callbacks(execute=True):
        answer = ask(boss, clock, bare)
    assert answer.status_code == 202 and answer.json()["keys_request"]["state"] == "requested"
    assert answer.json()["provisioning_key"] is None and len(queued) == 1

    prepare_jobs.make_keys(queued[0])
    body = boss.get(url(bare)).json()
    assert body["keys_request"]["state"] == "ok"
    bootstrap, ops = active(bare, BOOTSTRAP), active(bare, OPS)
    assert body["provisioning_key"]["public_key"] == bootstrap.public_key
    assert bootstrap.public_key.endswith(f" cp-bootstrap-{LABEL}") and ops.public_key.endswith(
        f" cp-edtech-ops-{LABEL}"
    )
    assert bootstrap.expires_at is not None and ops.expires_at is None
    for row in (bootstrap, ops):  # stored encrypted, and it opens in the ssh-worker
        assert b"PRIVATE KEY" in fleet.ssh_private_key(row) and b"PRIVATE" not in bytes(row.private_ciphertext)
    assert not {"no_provisioning_key", "no_edtech_ops_key"} & set(body["blockers"])
    assert "PRIVATE" not in str(body)

    prepare_jobs.make_keys(queued[0])  # a repeated task
    assert active(bare, BOOTSTRAP).pk == bootstrap.pk and active(bare, OPS).pk == ops.pk
    fleet.chain_ssh_events()
    (asked,) = events("server.ssh_keys_requested")
    assert asked.details["replace"] is False
    (ended,) = events("server.ssh_keys_ended")  # once: the repeated task adds none
    assert (ended.outcome, ended.details["result"]) == ("success", "ok")
    made = events("server.ssh_key_generated")
    assert {row.details["kind"] for row in made} == {"ssh_bootstrap", "ssh_edtech_ops"}
    assert "PRIVATE" not in str([row.details for row in made])


def test_only_what_is_missing_is_made(boss, clock, world):  # noqa: F811
    old_bootstrap, old_ops = active(world, BOOTSTRAP), active(world, OPS)
    refused = ask(boss, clock, world)
    assert (refused.status_code, refused.json()["code"]) == (409, "keys_ready")

    assert ask(boss, clock, world, new_provisioning_key=True).status_code == 202
    prepare_jobs.make_keys(str(ServerKeyRequest.objects.get().pk))  # guard: unscoped-ok: test
    assert active(world, BOOTSTRAP).pk != old_bootstrap.pk and active(world, OPS).pk == old_ops.pk
    old_bootstrap.refresh_from_db()
    assert old_bootstrap.destroyed_at is not None and bytes(old_bootstrap.private_ciphertext) == b""


def test_an_expired_provisioning_key_is_made_again(boss, clock, world):  # noqa: F811
    old = active(world, BOOTSTRAP)
    ServerCredential.objects.filter(pk=old.pk).update(  # guard: unscoped-ok: test
        expires_at=timezone.now() - timedelta(minutes=1)
    )
    assert ask(boss, clock, world).status_code == 202
    prepare_jobs.make_keys(str(ServerKeyRequest.objects.get().pk))  # guard: unscoped-ok: test
    assert active(world, BOOTSTRAP).pk != old.pk


def test_asking_again_sends_the_same_request(boss, clock, bare, queued, django_capture_on_commit_callbacks):  # noqa: F811
    with django_capture_on_commit_callbacks(execute=True):
        assert ask(boss, clock, bare).status_code == 202
        clock.tick(60)
        assert ask(boss, clock, bare, new_provisioning_key=True).status_code == 202
    row = ServerKeyRequest.objects.get()  # guard: unscoped-ok: test
    assert queued == [str(row.pk)] * 2 and row.replace_root


def test_who_may_ask(boss, clock, bare):  # noqa: F811
    from tests.rbac.conftest import sign_in

    other = sign_in(clock, "ops@example.test", {"servers.view": "all"})
    refused = ask(other, clock, bare, step_up=False)
    assert (refused.status_code, refused.json()["code"]) == (403, "owner_required")
    refused = ask(boss, clock, bare, step_up=False)
    assert (refused.status_code, refused.json()["code"]) == (403, "step_up_required")
    assert ask(boss, clock, bare, surprise=1).status_code == 400
    assert not ServerKeyRequest.objects.exists()  # guard: unscoped-ok: test


def change(world, what, actor):  # noqa: F811
    server = Server.objects.filter(pk=world.server.pk)  # guard: unscoped-ok: test
    if what == "archived":
        server.update(archived_at=timezone.now())
    elif what == "live":
        server.update(status="ready")
    else:
        ServerPrepare.objects.create(  # guard: unscoped-ok: test
            server=world.server, client=world.client, release=world.release, state="key_left", requested_by=actor.user
        )


REFUSED = [("archived", "server_archived"), ("live", "server_state"), ("key_left", "prepare_in_progress")]


@pytest.mark.parametrize(("what", "code"), REFUSED)
def test_a_server_that_gets_no_keys(boss, clock, bare, what, code):  # noqa: F811
    change(bare, what, boss)
    refused = ask(boss, clock, bare)
    assert refused.status_code == 409 and refused.json()["code"] in (code,)


@pytest.mark.parametrize(("what", "code"), [*REFUSED, ("late", "timeout"), ("not_owner", "requester_not_owner")])
def test_the_worker_checks_everything_again(boss, clock, bare, monkeypatch, what, code):  # noqa: F811
    assert ask(boss, clock, bare).status_code == 202
    row = ServerKeyRequest.objects.get()  # guard: unscoped-ok: test
    if what == "late":
        ServerKeyRequest.objects.update(deadline=timezone.now())  # guard: unscoped-ok: test
        assert ssh_keys.latest(bare.server)["failure_code"] in (code,)
    elif what == "not_owner":
        monkeypatch.setattr(ssh_keys.rbac, "is_owner", lambda user: False)
    else:
        change(bare, what, boss)
    prepare_jobs.make_keys(str(row.pk))
    row.refresh_from_db()
    assert row.state == "failed" and row.failure_code in (code,)
    assert active(bare, BOOTSTRAP) is None and active(bare, OPS) is None
    (ended,) = events("server.ssh_keys_ended")
    assert ended.outcome == "refused" and ended.details["result"] in (code,)


def test_both_keys_or_none(boss, clock, bare, monkeypatch, caplog):  # noqa: F811
    assert ask(boss, clock, bare).status_code == 202
    row = ServerKeyRequest.objects.get()  # guard: unscoped-ok: test
    made = []

    def generate(comment):
        if made:
            raise RuntimeError("stopped half way")
        made.append(keys.generate(comment))
        return made[0]

    monkeypatch.setattr(prepare_jobs.keys, "generate", generate)
    prepare_jobs.make_keys(str(row.pk))
    row.refresh_from_db()
    assert row.state == "failed" and row.failure_code in ("worker_error",)
    assert active(bare, BOOTSTRAP) is None
    (ended,) = events("server.ssh_keys_ended")  # written although the making was rolled back
    assert ended.details["result"] in ("worker_error",)
    assert "PRIVATE" not in caplog.text and "stopped half way" not in caplog.text


def test_only_the_ssh_worker_can_make_them(boss, clock, bare, settings):  # noqa: F811
    assert ask(boss, clock, bare).status_code == 202
    settings.SSH_KEK = ""
    row = ServerKeyRequest.objects.get()  # guard: unscoped-ok: test
    prepare_jobs.make_keys(str(row.pk))
    row.refresh_from_db()
    assert row.state == "failed" and row.failure_code in ("not_ssh_worker",)


def test_every_code_is_listed():
    assert {code for _, code in REFUSED} | {"timeout", "requester_not_owner", "not_ssh_worker", "worker_error"} <= set(
        ssh_keys.FAILURE_CODES
    )
