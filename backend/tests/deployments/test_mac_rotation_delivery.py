"""GAP 7 (design/signer.md §6.6): the delivery of a Mac rotation with its paired file, ``features rotate`` with both on
one stdin, with SSH faked (tests/remote's autouse ``fake``). The exact command and stdin, the result line and its map,
per-server delivery records and their audit, the one-job-per-server rule, the rotation's states (delivered, confirmed
when every server confirmed, failed), the Owner-only manual send, and that the paired file never goes by ``features
install``. Test-only bytes (no signature is checked here: the server's installer does that); neutral names only."""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta

import pytest
from django.utils import timezone

from audit.models import AuditEvent
from deployments import delivery, prechecks
from deployments.models import FeatureDelivery
from features.models import FeatureFile, MacRotation, SigningKey, SigningRequest

from . import test_delivery
from .conftest import add_key, events, make_client, sign_in
from .test_delivery import CONTENT, deliver, make_file, one_delivery, refresh, run, running_server

queued = test_delivery.queued  # a fixture (autouse there): the ssh-worker's task is recorded, the tests run it

ROTATION = b'{\n  "format": "edtech-features-rotation/1",\n  "payload": "test-only-rotation",\n  "signature": "t"\n}\n'
NEW = "sha256:" + "b" * 64
D = FeatureDelivery.State


@pytest.fixture
def owner_actor(db, clock):
    return sign_in(clock, "owner@example.test", owner=True)


@pytest.fixture
def pair(db, request):
    """A client with two running servers, and a Mac rotation whose paired file the signer signed after its hold."""
    request.getfixturevalue("ssh_kek")
    client = make_client(slug="client-a", domain="client-a.example.com")
    servers = [running_server(client=client) for _ in range(2)]
    for server in servers:
        add_key(server)
    file = make_file(client, kind="mac_rotation", risky=True, held=True)
    uploader = _user()
    rotation = MacRotation.objects.create(  # guard: unscoped-ok: test setup
        client=client, request=file.request, uploaded_by=uploader, old_fingerprint="sha256:" + "a" * 64,
        new_fingerprint=NEW, issued_at=timezone.now(), not_before=timezone.now(),
        expires_at=timezone.now() + timedelta(days=6), content=ROTATION,
        sha256=hashlib.sha256(ROTATION).hexdigest(), state="signed",
    )  # fmt: skip
    return client, servers, file, rotation


def _user(email="uploader@example.test"):
    from tests.accounts.conftest import make_user

    return make_user(email)[0]


def rotated(file, rotation, *, status="rotated", **changes) -> str:
    data = {"step": "features", "kind": "rotation", "status": status, "old_fingerprint": rotation.old_fingerprint,
            "new_fingerprint": rotation.new_fingerprint, "sha256": rotation.sha256, "version": file.version,
            "paired_sha256": file.sha256, "paired_status": "installed", "reason": None, "trust_repaired": False,
            "exit_code": 0} | changes  # fmt: skip
    return json.dumps(data)


def _tick_and_rows(file):
    delivery.tick()
    return list(FeatureDelivery.objects.filter(file=file).order_by("server_id"))


# --- the command, the stdin, the records ---------------------------------------------------------------------------


def test_after_the_hold_the_tick_sends_the_rotation_and_its_file_on_one_stdin_to_every_server(pair, fake, queued):
    _, servers, file, rotation = pair
    rows = _tick_and_rows(file)
    assert len(rows) == 2 and {row.trigger for row in rows} == {"hold_release"}
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert {row.mac_rotation_id for row in rows} == {rotation.pk}
    first = run(fake, rows[0], [rotated(file, rotation)])
    (call,) = fake.calls
    assert call["command"] == "features rotate" and call["username"] == "edtech-ops"
    assert call["stdin"] == ROTATION + CONTENT  # the rotation verbatim, then the paired file, nothing between
    assert first.state == D.CONFIRMED and first.reported_fingerprint == NEW and first.reported_status == "rotated"
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert MacRotation.objects.get().state == "delivered"  # one server of two
    assert refresh(file).state == "delivered"
    second = run(fake, rows[1], [rotated(file, rotation, status="unchanged", paired_status="unchanged")])
    assert second.state == D.CONFIRMED
    moved = MacRotation.objects.get()
    assert moved.state == "confirmed" and moved.confirmed_at is not None and refresh(file).state == "confirmed"
    delivery.chain_events()
    delivered = events("features.file_delivered")
    assert len(delivered) == 2 and all(e.details["rotation_id"] == str(rotation.pk) for e in delivered)
    assert {e.details["server_id"] for e in delivered} == {str(s.pk) for s in servers}
    (done,) = events("features.mac_rotation_confirmed")
    assert done.details == {"rotation_id": str(rotation.pk), "file_id": str(file.pk), "new_fingerprint": NEW,
                            "servers": 2}  # fmt: skip
    stored = json.dumps([event.details for event in AuditEvent.objects.all()])
    assert "test-only-rotation" not in stored and "test-only-payload" not in stored


def test_it_is_sent_once_after_the_hold_never_retried_by_the_tick(pair, fake, queued):
    _, _, file, rotation = pair
    rows = _tick_and_rows(file)
    refused = rotated(file, rotation, status="refused", reason="runtime_too_old", exit_code=1)
    run(fake, rows[0], exit_status=1, lines=[refused])
    later = timezone.now() + timedelta(hours=3)
    delivery.tick(later)
    assert FeatureDelivery.objects.filter(file=file).count() == 2


@pytest.mark.parametrize(
    ("changes", "status"),
    [({"sha256": "c" * 64}, "rotated"), ({"new_fingerprint": "sha256:" + "d" * 64}, "rotated"),
     ({"version": 7}, "rotated"), ({"paired_sha256": "e" * 64}, "unchanged"), ({"paired_status": "absent"}, "rotated"),
     ({"kind": "features"}, "installed")],
)  # fmt: skip
def test_any_other_answer_with_exit_0_is_a_mismatch_never_a_confirmation(pair, fake, changes, status):
    _, _, file, rotation = pair
    row = _tick_and_rows(file)[0]
    done = run(fake, row, [rotated(file, rotation, status=status, **changes)])
    assert done.state != D.CONFIRMED
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert MacRotation.objects.get().state != "confirmed"


def test_the_map(pair):
    _, _, file, rotation = pair
    kw = {"version": file.version, "sha256": file.sha256, "rotation_sha256": rotation.sha256, "new_fingerprint": NEW}
    good = delivery.parse_rotate_result([rotated(file, rotation)])
    assert delivery.map_rotate(0, False, good, **kw).state == D.CONFIRMED
    assert delivery.map_rotate(None, True, good, **kw).result == "lost"
    assert delivery.map_rotate(126, False, None, **kw).result == "server_cannot_rotate"
    assert delivery.map_rotate(0, False, None, **kw).result == "no_result"
    line = rotated(file, rotation, status="refused", reason="paired_refused", exit_code=59)
    refused = delivery.parse_rotate_result([line])
    mapped = delivery.map_rotate(59, False, refused, **kw)
    assert (mapped.state, mapped.result, mapped.reason) == (D.REFUSED, "installer_refused", "paired_refused")
    assert delivery.map_rotate(0, False, refused, **kw).result == "result_disagrees"
    assert delivery.parse_rotate_result([rotated(file, rotation), rotated(file, rotation)]) is None
    assert delivery.parse_rotate_result([rotated(file, rotation, new_fingerprint="a public key")]).new_fingerprint == ""


def test_a_refusal_on_every_server_fails_the_file_and_the_rotation(pair, fake):
    _, _, file, rotation = pair
    for row in _tick_and_rows(file):
        line = rotated(file, rotation, status="refused", reason="bad_signature", exit_code=15)
        run(fake, row, exit_status=15, lines=[line])
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert refresh(file).state == "failed" and MacRotation.objects.get().state == "failed"
    (failed,) = events("features.mac_rotation_failed")
    assert failed.details == {"rotation_id": str(rotation.pk), "file_id": str(file.pk), "cause": "refused"}


def test_a_dispatcher_without_features_rotate_is_refused_and_says_so(pair, fake):
    _, _, file, _ = pair
    row = run(fake, _tick_and_rows(file)[0], exit_status=126)
    assert (row.state, row.result) == (D.REFUSED, "server_cannot_rotate")
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert MacRotation.objects.get().state == "signed"  # the installer never saw it


# --- the rules --------------------------------------------------------------------------------------------------------


def test_the_paired_file_never_goes_by_features_install(pair):
    _, _, file, rotation = pair
    with pytest.raises(delivery.CheckRefused) as refused:
        delivery.check_file(file)
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert refused.value.code == "rotation_pair_needs_rotate"
    other = make_file(pair[0], version=1_800_000_001)
    with pytest.raises(delivery.CheckRefused):
        delivery.check_file(other, rotation=rotation)
    SigningKey.objects.create(  # guard: unscoped-ok: test setup (public part only; never opened here)
        state="active", public_key="test-only", fingerprint="x", private_nonce=b"\0" * 12,
        private_ciphertext=b"\0" * 48,
    )  # fmt: skip
    assert prechecks.shippable_file(pair[0]) is not None  # the newer, plain file
    FeatureFile.objects.filter(pk=other.pk).delete()
    SigningRequest.objects.filter(pk=other.request_id).delete()
    assert prechecks.shippable_file(pair[0]) is None  # never a Mac rotation's pair with a first deploy


def test_an_expired_rotation_is_not_sent_and_the_tick_fails_it(pair):
    _, _, file, rotation = pair
    MacRotation.objects.filter(pk=rotation.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    delivery.tick()
    assert not FeatureDelivery.objects.filter(file=file).exists()
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert MacRotation.objects.get().state == "failed" and refresh(file).state == "failed"
    assert events("features.mac_rotation_failed")[0].details["cause"] == "expired"


def test_a_busy_server_refuses(pair, owner_actor, clock):
    client, servers, file, _ = pair
    other = make_file(client, version=1_700_000_000, state="superseded")
    FeatureDelivery.objects.create(file=other, client=client, server=servers[0], trigger="manual", state="running")
    response = deliver(owner_actor, clock, file)
    assert response.status_code == 409 and response.json()["code"] == "server_busy"


def test_only_an_owner_sends_it_by_hand_and_the_rows_name_the_rotation(pair, owner_actor, clock, queued):
    _, _, file, rotation = pair
    person = sign_in(clock, "deliverer@example.test",
                     {"features.sign": "all", "clients.view": "all", "servers.view": "all"})  # fmt: skip
    response = deliver(person, clock, file)
    assert response.status_code == 403 and response.json()["code"] == "owner_required"
    response = deliver(owner_actor, clock, file)
    assert response.status_code == 202, response.content
    rows = FeatureDelivery.objects.filter(file=file)
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert rows.count() == 2 and {row.mac_rotation_id for row in rows} == {rotation.pk}
    assert {row.trigger for row in rows} == {"manual"}
    requested = events("features.delivery_requested")
    assert {e.details.get("rotation_id") for e in requested if e.outcome == "success"} == {str(rotation.pk)}


def test_the_worker_rechecks_and_refuses_an_expired_rotation_before_connecting(pair, fake):
    _, _, file, rotation = pair
    row = _tick_and_rows(file)[0]
    MacRotation.objects.filter(pk=rotation.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    done = run(fake, row, [rotated(file, rotation)])
    assert (done.state, done.result) == (D.REFUSED, "rotation_expired") and fake.calls == []


def test_the_record_and_api_never_carry_the_bytes(pair, fake, owner_actor):
    client, _, file, rotation = pair
    run(fake, _tick_and_rows(file)[0], [rotated(file, rotation)])
    response = owner_actor.get(f"/api/clients/{client.pk}/features/deliveries/")
    assert response.status_code == 200
    body = response.content.decode()
    assert "test-only-rotation" not in body and "test-only-payload" not in body
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert one_delivery(state=D.CONFIRMED).mac_rotation_id == rotation.pk


def test_the_line_must_report_the_real_exit_status(pair):
    _, _, file, rotation = pair
    kw = {"version": file.version, "sha256": file.sha256, "rotation_sha256": rotation.sha256, "new_fingerprint": NEW}
    for code in (1, None, "0"):
        line = delivery.parse_rotate_result([rotated(file, rotation, exit_code=code)])
        mapped = delivery.map_rotate(0, False, line, **kw)
        assert (mapped.state, mapped.result) == (D.UNKNOWN, "result_disagrees")
    refused = delivery.parse_rotate_result([rotated(file, rotation, status="refused", reason="x", exit_code=15)])
    assert delivery.map_rotate(59, False, refused, **kw).result == "result_disagrees"


# --- a move confirmed on some servers only (the review's blocker 1) ------------------------------------------------


def _partly_moved(pair, fake, owner_actor, clock):
    """Server A confirms, B refuses (the platform's runtime too old); B is sent again by an Owner while the rotation is
    valid (only B), refuses again; then the rotation expires."""
    client, servers, file, rotation = pair
    older = make_file(client, version=1_700_000_000, state="superseded")
    rows = _tick_and_rows(file)
    run(fake, rows[0], [rotated(file, rotation)])
    run(fake, rows[1], exit_status=51, lines=[rotated(file, rotation, status="refused", reason="runtime_too_old",
                                                       exit_code=51)])  # fmt: skip
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert refresh(file).state == "delivered" and MacRotation.objects.get().state == "delivered"
    response = deliver(owner_actor, clock, file)
    assert response.status_code == 202, response.content
    (again,) = FeatureDelivery.objects.filter(file=file, trigger="manual")
    assert again.server_id == rows[1].server_id  # A confirmed it: only B is sent it again
    run(fake, again, exit_status=126)
    MacRotation.objects.filter(pk=rotation.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    delivery.tick()
    return client, servers, file, rotation, older, rows


def test_a_partly_confirmed_move_settles_at_expiry_and_holds_nothing_back(pair, fake, owner_actor, clock):
    client, _, file, rotation, older, rows = _partly_moved(pair, fake, owner_actor, clock)
    moved = MacRotation.objects.get()
    assert moved.state == "partial"
    assert refresh(file).state == "confirmed"  # for A, which runs it: renewable, never pending again
    assert FeatureFile.objects.get(pk=older.pk).state == "superseded"
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert delivery.on_mac_key(client.pk) == {rows[1].server_id}
    assert not FeatureFile.objects.filter(client=client, state__in=("signed", "delivered")).exists()
    (failed,) = events("features.mac_rotation_failed")
    assert failed.details == {"rotation_id": str(rotation.pk), "file_id": str(file.pk), "cause": "expired",
                              "servers_confirmed": 1}  # fmt: skip
    from features import signer

    assert signer.servers_on_mac_key(client) and signer.trusts_panel_key(client)  # a new Mac rotation is accepted


def test_after_a_partial_move_a_renews_and_b_is_never_sent_an_ordinary_file(pair, fake, owner_actor, clock):
    client, _, file, _, _, rows = _partly_moved(pair, fake, owner_actor, clock)
    a, b = rows[0].server_id, rows[1].server_id
    renewal = make_file(client, kind="renewal", version=file.version + 100, content=CONTENT)
    delivery.tick()
    (row,) = FeatureDelivery.objects.filter(file=renewal)
    assert row.server_id == a and row.trigger == "renewal"  # B keeps the Mac key and its Mac file: nothing goes OFF
    done = run(fake, row, [json.dumps({"step": "features", "status": "installed", "version": renewal.version,
                                        "sha256": renewal.sha256, "reason": None})])  # fmt: skip
    assert done.state == D.CONFIRMED and refresh(renewal).state == "confirmed"
    assert refresh(file).state == "superseded"
    delivery.tick(timezone.now() + timedelta(hours=3))
    assert not FeatureDelivery.objects.filter(file=renewal, server_id=b).exists()


def _second_move(client, file):
    second = make_file(client, kind="mac_rotation", version=file.version + 50, risky=True, held=True)
    content = ROTATION.replace(b"test-only-rotation", b"test-only-rotation-2")
    MacRotation.objects.create(  # guard: unscoped-ok: test setup
        client=client, request=second.request, uploaded_by=_user("uploader2@example.test"),
        old_fingerprint="sha256:" + "a" * 64, new_fingerprint=NEW, issued_at=timezone.now(), not_before=timezone.now(),
        expires_at=timezone.now() + timedelta(days=6), content=content, sha256=hashlib.sha256(content).hexdigest(),
        state="signed",
    )  # fmt: skip
    return second


def test_renewal_after_the_second_rotation_confirms(pair, fake, owner_actor, clock):
    """The first move reached A only; a second one reaches B. A's file is never superseded under it: the second
    move's file (A's own set) goes to A as an ordinary file, then the client is one again and the renewal reaches
    both servers. Nothing goes OFF and A's modules never change."""
    client, _, file, _, _, rows = _partly_moved(pair, fake, owner_actor, clock)
    a, b = rows[0].server_id, rows[1].server_id
    second = _second_move(client, file)
    (row,) = _tick_and_rows(second)
    assert row.server_id == b and row.mac_rotation_id is not None
    again = MacRotation.objects.get(request=second.request)
    run(fake, row, [rotated(second, again)])
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert MacRotation.objects.get(pk=again.pk).state == "confirmed" and delivery.on_mac_key(client.pk) == set()
    assert refresh(file).state == "confirmed"  # A still runs it: not superseded, it times A's renewal
    assert refresh(second).state == "delivered"
    delivery.tick()
    (to_a,) = FeatureDelivery.objects.filter(file=second, server_id=a)
    assert to_a.mac_rotation_id is None and to_a.trigger == "hold_release"  # an ordinary install: A trusts the panel
    assert second.enabled == file.enabled  # A's own set: its modules do not change
    run(fake, to_a, [json.dumps({"step": "features", "status": "installed", "version": second.version,
                                 "sha256": second.sha256, "reason": None})])  # fmt: skip
    assert refresh(second).state == "confirmed" and refresh(file).state == "superseded"
    renewal = make_file(client, kind="renewal", version=second.version + 100, content=CONTENT)
    delivery.tick()
    assert set(FeatureDelivery.objects.filter(file=renewal).values_list("server_id", flat=True)) == {a, b}


def test_a_renewal_of_a_while_bs_move_waits_goes_to_a_and_leaves_bs_move_alone(pair, fake, owner_actor, clock):
    client, _, file, _, _, rows = _partly_moved(pair, fake, owner_actor, clock)
    a, _b = rows[0].server_id, rows[1].server_id
    second = _second_move(client, file)
    (row,) = _tick_and_rows(second)
    renewal = make_file(client, kind="renewal", version=second.version + 10, content=CONTENT)
    delivery.tick()
    (to_a,) = FeatureDelivery.objects.filter(file=renewal)
    assert to_a.server_id == a
    run(fake, to_a, [json.dumps({"step": "features", "status": "installed", "version": renewal.version,
                                 "sha256": renewal.sha256, "reason": None})])  # fmt: skip
    assert refresh(renewal).state == "confirmed" and refresh(second).state == "signed"  # B's move still waits
    run(fake, row, [rotated(second, MacRotation.objects.get(request=second.request))])
    # A runs a newer file already: the move's file is confirmed for the client without being sent to A
    assert refresh(second).state == "confirmed" and refresh(renewal).state == "confirmed"
    assert not FeatureDelivery.objects.filter(file=second, server_id=a).exists()
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert delivery.on_mac_key(client.pk) == set()


def test_a_server_on_the_mac_key_near_its_files_expiry_raises_a_warning(pair, fake, owner_actor, clock):
    from notifications.models import Alert

    _client, _, _, _, _, rows = _partly_moved(pair, fake, owner_actor, clock)
    b = rows[1].server
    test_delivery.report(b, version=1_600_000_000, valid=True,
                         expires_at=int((timezone.now() + timedelta(days=4)).timestamp()))  # fmt: skip
    delivery.tick()
    (alert,) = Alert.objects.filter(kind=delivery.MAC_KEY_ALERT, resolved_at__isnull=True)
    assert alert.subject_id == b.pk and alert.severity == "warning" and "Mac key" in alert.text
    test_delivery.report(b, version=1_600_000_000, valid=True,
                         expires_at=int((timezone.now() + timedelta(days=40)).timestamp()))  # fmt: skip
    delivery.tick()
    assert not Alert.objects.filter(kind=delivery.MAC_KEY_ALERT, resolved_at__isnull=True).exists()


def test_a_failed_newer_file_does_not_settle_the_second_move_for_a(pair, fake, owner_actor, clock):
    client, _, file, _, _, rows = _partly_moved(pair, fake, owner_actor, clock)
    a = rows[0].server_id
    second = _second_move(client, file)
    (row,) = _tick_and_rows(second)
    make_file(client, version=second.version + 10, state="failed")  # never ran anywhere
    run(fake, row, [rotated(second, MacRotation.objects.get(request=second.request))])
    assert refresh(second).state == "delivered" and refresh(file).state == "confirmed"
    delivery.tick()
    assert FeatureDelivery.objects.filter(file=second, server_id=a).exists()  # A still gets it


def test_the_renewal_alerts_read_the_file_each_server_runs(pair):
    """B confirmed a newer file (25 days left) while A still runs one with 2 days left: the client's alerts follow
    A's file, never hidden by B's."""
    from notifications.models import Alert

    client, servers, file, _ = pair
    file.delete()
    older = make_file(client, version=1_700_000_000, state="confirmed", expires_in=timedelta(days=2))
    newer = make_file(client, version=1_800_000_000, state="confirmed", expires_in=timedelta(days=25))
    for server, confirmed in ((servers[0], older), (servers[1], newer)):
        FeatureDelivery.objects.create(  # guard: unscoped-ok: test setup
            file=confirmed, client=client, server=server, trigger="hold_release", state="confirmed"
        )
    assert delivery.running_expiry(client.pk, newer.expires_at) == older.expires_at
    delivery.tick()
    kinds = set(Alert.objects.filter(subject_id=client.pk, resolved_at__isnull=True).values_list("dedupe", flat=True))
    assert any(kind.endswith("3_days") for kind in kinds), kinds
