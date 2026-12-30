"""The 1-hour hold after a change of a server's address or host-key pin, and an Owner's instant revert
(design/phase-3.md §2.1, PR 3e). Includes the three tests named there:

- A -> B (hold) -> revert to A applies at once;
- A -> B (hold) -> C (hold) -> "revert to B" is a new change with a new hold, and no SSH job runs before it ends;
- A -> B (hold) -> C (hold) -> revert to A applies at once.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from audit.models import AuditEvent
from fleet import services
from fleet.models import Server
from tests.rbac.conftest import commit_per_request  # noqa: F401  (a fixture)

from .conftest import make_release, make_server, sign_in

pytestmark = pytest.mark.django_db
PURPOSE = "servers.set_host_key"
A = ("203.0.113.10", "SHA256:" + "A" * 43)
B = ("203.0.113.11", "SHA256:" + "B" * 43)
C = ("203.0.113.12", "SHA256:" + "C" * 43)


def _values(server) -> tuple[str, str]:
    row = Server.objects.get(pk=server.pk)
    return row.address, row.ssh_host_key_fingerprint


def _version(server) -> int:
    return Server.objects.get(pk=server.pk).version


def _set(actor, clock, server, values):
    actor.step_up(clock, PURPOSE)
    body = {"version": _version(server), "address": values[0], "ssh_host_key_fingerprint": values[1]}
    response = actor.send("post", f"/api/servers/{server.pk}/host-key/", body)
    assert response.status_code == 200, response.content
    return response.json()


def _revert(actor, clock, server, *, step_up=True):
    if step_up:
        actor.step_up(clock, PURPOSE)
    return actor.send("post", f"/api/servers/{server.pk}/host-key/revert/", {"version": _version(server)})


def _end_hold(server):
    Server.objects.filter(pk=server.pk).update(host_hold_until=timezone.now() - timedelta(seconds=1))


@pytest.fixture
def server(db):
    return make_server(status="ready", address=A[0], ssh_host_key_fingerprint=A[1])


@pytest.mark.usefixtures("commit_per_request")
def test_a_change_starts_a_one_hour_hold_and_tells_every_owner(owner, server, clock):
    second = sign_in(clock, "owner2@example.test", owner=True)
    before = timezone.now()
    body = _set(owner, clock, server, B)
    row = Server.objects.get(pk=server.pk)
    assert services.host_hold_active(row)
    assert timedelta(minutes=59) < row.host_hold_until - before <= timedelta(hours=1, seconds=5)
    assert (row.host_prior_address, row.host_prior_fingerprint) == A
    assert body["host_hold_until"] and body["host_prior_fingerprint"] == A[1]
    told = {message.to[0] for message in mail.outbox if "address or host key changed" in message.subject}
    assert told == {owner.user.email, second.user.email}
    message = next(m for m in mail.outbox if "address or host key changed" in m.subject)
    assert A[1] in message.body and B[1] in message.body and A[0] not in message.subject


def test_a_to_b_then_revert_to_a_applies_at_once(owner, server, clock):
    _set(owner, clock, server, B)
    response = _revert(owner, clock, server)
    assert response.status_code == 200, response.content
    row = Server.objects.get(pk=server.pk)
    assert _values(server) == A and row.host_hold_until is None and not services.host_hold_active(row)
    event = AuditEvent.objects.filter(action="server.host_key_set").order_by("-seq").first()
    assert event.details["reverted"] is True and event.details["hold_until"] is None
    assert (event.details["old_fingerprint"], event.details["new_fingerprint"]) == (B[1], A[1])


def test_a_to_b_to_c_then_b_again_is_a_new_change_with_a_new_hold(owner, server, clock):
    _set(owner, clock, server, B)
    _set(owner, clock, server, C)
    first_hold = Server.objects.get(pk=server.pk).host_hold_until
    _set(owner, clock, server, B)  # "revert to B": not the pre-hold value, so a change like any other
    row = Server.objects.get(pk=server.pk)
    assert _values(server) == B
    assert services.host_hold_active(row) and row.host_hold_until >= first_hold
    assert (row.host_prior_address, row.host_prior_fingerprint) == A  # the revert target stays A


def test_a_to_b_to_c_then_revert_to_a_applies_at_once(owner, server, clock):
    _set(owner, clock, server, B)
    _set(owner, clock, server, C)
    assert _revert(owner, clock, server).status_code == 200
    row = Server.objects.get(pk=server.pk)
    assert _values(server) == A and row.host_hold_until is None


def test_after_a_hold_completes_the_new_values_are_the_revert_target(owner, server, clock):
    _set(owner, clock, server, B)
    _end_hold(server)
    assert _revert(owner, clock, server).json()["code"] == "no_host_hold"
    _set(owner, clock, server, C)
    row = Server.objects.get(pk=server.pk)
    assert (row.host_prior_address, row.host_prior_fingerprint) == B
    assert _revert(owner, clock, server).status_code == 200
    assert _values(server) == B


def test_only_an_owner_reverts_with_a_fresh_step_up(owner, server, clock):
    holder = sign_in(clock, "hostkey-holder@example.test", {"servers.set_host_key": "all"})
    _set(holder, clock, server, B)
    refused = _revert(holder, clock, server)
    assert refused.status_code == 403 and refused.json()["code"] == "owner_required"
    no_proof = _revert(owner, clock, server, step_up=False)
    assert no_proof.status_code == 403 and no_proof.json()["code"] == "step_up_required"
    assert _values(server) == B
    assert AuditEvent.objects.filter(action="server.host_key_set", outcome="refused").exists()
    assert _revert(owner, clock, server).status_code == 200 and _values(server) == A


def test_a_revert_without_a_hold_is_refused(owner, server, clock):
    response = _revert(owner, clock, server)
    assert response.status_code == 409 and response.json()["code"] == "no_host_hold"
    assert _values(server) == A


def test_a_revert_names_the_version(owner, server, clock):
    _set(owner, clock, server, B)
    owner.step_up(clock, PURPOSE)
    response = owner.send("post", f"/api/servers/{server.pk}/host-key/revert/", {"version": 1})
    assert response.status_code == 409 and response.json()["code"] == "stale_version"
    assert _values(server) == B


def test_a_new_server_marked_as_set_up_by_hand_waits_the_hour(clock, django_capture_on_commit_callbacks):
    """design/phase-3.md §2.1: the pin is confirmed by an Owner. Entering it is servers.set_host_key with a fresh
    step-up, like any later change, and every Owner hears of it. Only Prepare may use it at once: moving the server on
    to provisioned by hand starts the 1-hour hold."""
    sign_in(clock, "first-pin-owner@example.test", owner=True)
    holder = sign_in(clock, "first-pin@example.test", {"servers.set_host_key": "all", "servers.manage": "all"})
    server = make_server()
    with django_capture_on_commit_callbacks(execute=True):
        answer = _set(holder, clock, server, A)
    assert answer["host_hold_until"] is None
    assert (answer["host_prior_address"], answer["host_prior_fingerprint"]) == ("", "")
    assert [message.to for message in mail.outbox] == [["first-pin-owner@example.test"]]
    assert "(none) -> " + A[1] in mail.outbox[0].body
    moved = holder.send("patch", f"/api/servers/{server.pk}/", {"version": _version(server), "status": "provisioned"})
    assert moved.status_code == 200 and moved.json()["host_hold_until"] is not None
    assert services.host_hold_active(Server.objects.get(pk=server.pk))
    event = AuditEvent.objects.get(action="server.host_key_set")
    assert event.details["old_fingerprint"] == "" and event.details["new_fingerprint"] == A[1]


@pytest.mark.usefixtures("commit_per_request")
def test_a_new_server_takes_its_address_and_key_at_once(owner, clock):
    """Owner, 17 Dec 2026: no hold before the first prepare. Every Owner is still told, and it is still audited."""
    server = make_server(status="planned")
    for values in (A, B):  # the first pin, and a correction of it
        body = _set(owner, clock, server, values)
        assert body["host_hold_until"] is None and _values(server) == values
    message = [m for m in mail.outbox if "address or host key changed" in m.subject][-1]
    assert "takes effect at once" in message.body and "wait until" not in message.body
    # guard: unscoped-ok: test
    event = AuditEvent.objects.filter(action="server.host_key_set", outcome="success").latest("seq")
    assert event.details["hold_until"] is None and event.details["new_fingerprint"] == B[1]
    refused = _revert(owner, clock, server)
    assert (refused.status_code, refused.json()["code"]) == (409, "no_host_hold")


@pytest.mark.parametrize("status", ["provisioned", "ready"])
def test_a_server_already_set_up_keeps_its_hold(owner, clock, status):
    server = make_server(status=status, address=A[0], ssh_host_key_fingerprint=A[1])
    assert _set(owner, clock, server, B)["host_hold_until"] is not None


def test_a_planned_server_with_a_recorded_release_keeps_its_hold(owner, clock):
    server = make_server(status="planned", installed_release=make_release(), installed_recorded_at=timezone.now())
    assert _set(owner, clock, server, A)["host_hold_until"] is not None


def test_no_status_leads_back_to_planned():
    """The rule above depends on it: a server in use can never lose its hold."""
    assert all(Server.Status.PLANNED not in after for after in services.NEXT_STATUS.values())
