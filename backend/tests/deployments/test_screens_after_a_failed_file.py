"""features.screens after a features file that failed, with the real signer and the real delivery (SSH faked): a file
no server took turned nothing on, so the feature still needs its screens; one that expired after a server took it (or
may have) is still on that server, so it counts as held."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from deployments import delivery
from deployments.models import FeatureDelivery
from features import signer
from features.models import FeatureFile, SigningRequest, held_file, screens_needed
from monitoring.models import ServerHealth
from tests.features.test_screens import AI, EXAMS, ON, REPORTS, STAFF_OFF, WITH_AI, refused, released  # noqa: F401
from tests.features.test_signer import ask, choose_for, confirmed_file, kek, key, later  # noqa: F401
from tests.features.test_suspension import act

from .conftest import sign_in
from .test_delivery import (  # noqa: F401  (fixtures and helpers)
    D,
    _two_servers,
    deliver,
    one_delivery,
    place,
    queued,
    refresh,
    result_line,
    run,
)

pytestmark = pytest.mark.django_db
PERMS = {"features.sign": "all", "clients.view": "all", "servers.view": "all", "clients.suspend": "all"}


@pytest.fixture
def boss(db, clock):
    return sign_in(clock, "boss@example.test", PERMS)


def flags(server, ui):
    ServerHealth.objects.update_or_create(  # guard: unscoped-ok: test setup
        server=server,
        defaults={"last_report_at": timezone.now(), "current": {"detail": {"release": {"ui": ui}}}},
    )


def last(client) -> SigningRequest:
    return SigningRequest.objects.filter(client=client).order_by("-created_at").first()  # guard: unscoped-ok: test


def signed_file(boss, clock, client) -> FeatureFile:
    """The client's file with AI speaking, asked for and signed while both screens are on."""
    choose_for(client, WITH_AI)
    assert ask(boss, clock, client)[0].status_code == 202
    assert signer.sign(last(client).pk) == "signed"
    return FeatureFile.objects.get(request=last(client))  # guard: unscoped-ok: test


def expire(file) -> None:
    FeatureFile.objects.filter(pk=file.pk).update(  # guard: unscoped-ok: test
        expires_at=timezone.now() - timedelta(minutes=1)
    )
    delivery._fail_expired(timezone.now())


def suspension(boss, clock, client, action, monkeypatch, version) -> FeatureFile:
    """The action asked for, signed (a suspend after its one hold) and confirmed; its record matches its file."""
    assert act(boss, clock, client, action, version=version).status_code == 202
    req = last(client)
    if action == "suspend":
        assert signer.sign(req.pk) == "held"
        with monkeypatch.context() as shifted:
            later(shifted, 16)
            assert signer.sign(req.pk) == "signed"
    else:
        assert signer.sign(req.pk) == "signed"  # at once
    req.refresh_from_db()
    file = FeatureFile.objects.get(request=req)  # guard: unscoped-ok: test
    assert set(file.enabled) - {"suspended_mode"} == set(req.features)
    FeatureFile.objects.filter(pk=file.pk).update(state="confirmed")  # guard: unscoped-ok: test
    return file


@pytest.mark.parametrize("then", ["ask", "suspend"])
@pytest.mark.parametrize("how", ["refused", "expired"])
def test_a_file_no_server_took_does_not_turn_it_on_later(
    released, place, boss, clock, fake, key, monkeypatch, how, then  # noqa: F811
):  # fmt: skip
    client, server = place
    flags(server, ON)
    file = signed_file(boss, clock, client)
    if how == "refused":
        assert deliver(boss, clock, file).status_code == 202
        run(fake, one_delivery(file=file), [result_line(file, "refused", reason="below_floor")], exit_status=4)
    else:
        expire(file)
    assert refresh(file).state == "failed" and held_file(client.pk) is None and screens_needed(client.pk) == {}
    flags(server, STAFF_OFF)
    if then == "ask":
        assert "AI speaking review" in refused(ask(boss, clock, client)[0])
        flags(server, ON)
        assert ask(boss, clock, client)[0].status_code == 202
        flags(server, STAFF_OFF)
        assert signer.sign(last(client).pk) == "refused" and last(client).refusal == "screens_not_on"
        return
    assert suspension(boss, clock, client, "suspend", monkeypatch, 1).enabled == ["suspended_mode", EXAMS]
    assert suspension(boss, clock, client, "unsuspend", monkeypatch, 2).enabled == [EXAMS]


@pytest.mark.parametrize("first", ["confirmed", "lost"])
def test_a_file_that_expired_after_one_of_two_servers_took_it_is_still_held(
    released, place, boss, clock, fake, key, monkeypatch, first  # noqa: F811
):  # fmt: skip
    client, one, two = _two_servers(place)
    flags(one, ON)
    flags(two, ON)
    file = signed_file(boss, clock, client)
    assert deliver(boss, clock, file).status_code == 202
    run(fake, one_delivery(file=file, server=one), [result_line(file)] if first == "confirmed" else [],
        lost=first == "lost")  # fmt: skip
    run(fake, one_delivery(file=file, server=two), [result_line(file, "refused", reason="below_floor")], exit_status=4)
    assert refresh(file).state == "delivered"
    expire(file)
    assert refresh(file).state == "failed" and held_file(client.pk).pk == file.pk
    assert set(screens_needed(client.pk)) == {"student_v2", "staff_v2"}
    flags(one, STAFF_OFF)
    assert ask(boss, clock, client)[0].status_code == 202
    assert AI in suspension(boss, clock, client, "suspend", monkeypatch, 1).enabled
    assert AI in suspension(boss, clock, client, "unsuspend", monkeypatch, 2).enabled


@pytest.mark.parametrize(
    ("state", "result", "held"),
    [("confirmed", "installed", True), ("unknown", "lost", True), ("failed", "mismatch", True),
     ("refused", "installer_refused", False), ("refused", "server_cannot_receive_features", False),
     ("refused", "host_hold", False), ("failed", "never_started", False)],
)  # fmt: skip
def test_what_a_server_answered_decides_for_a_failed_file(released, place, key, state, result, held):  # noqa: F811
    client, server = place
    old = confirmed_file(client, [EXAMS], version=10)
    file = confirmed_file(client, WITH_AI, version=11)
    FeatureFile.objects.filter(pk=file.pk).update(state="failed")  # guard: unscoped-ok: test
    FeatureDelivery.objects.create(  # guard: unscoped-ok: test setup
        file=file, client=client, server=server, trigger="manual", state=state, result=result
    )
    assert held_file(client.pk).pk == (file.pk if held else old.pk)
    server.status = "decommissioned"  # out of service: what it holds is not the client's any more
    server.save(update_fields=["status"])
    assert held_file(client.pk).pk == old.pk


def test_an_older_file_that_can_no_longer_be_delivered_is_not_held(released, place, key):  # noqa: F811
    client, _ = place
    never_sent = confirmed_file(client, WITH_AI, version=10)
    FeatureFile.objects.filter(pk=never_sent.pk).update(state="signed")  # guard: unscoped-ok: test
    assert held_file(client.pk).pk == never_sent.pk
    newer = confirmed_file(client, WITH_AI, version=11)
    FeatureFile.objects.filter(pk=newer.pk).update(state="failed")  # guard: unscoped-ok: test
    assert held_file(client.pk) is None


def test_a_suspension_keeps_the_other_features_of_a_failed_file(
    released, place, boss, clock, key, monkeypatch  # noqa: F811
):  # fmt: skip
    client, server = place
    confirmed_file(client, [EXAMS], version=10)
    file = confirmed_file(client, [*WITH_AI, REPORTS], version=11)
    FeatureFile.objects.filter(pk=file.pk).update(state="failed")  # guard: unscoped-ok: test
    flags(server, STAFF_OFF)
    suspended = suspension(boss, clock, client, "suspend", monkeypatch, 1)
    assert set(suspended.enabled) == {EXAMS, REPORTS, "suspended_mode"} and suspended.package_id is None
    assert set(suspension(boss, clock, client, "unsuspend", monkeypatch, 2).enabled) == {EXAMS, REPORTS}


def test_a_renewal_is_signed_with_no_report_above_a_failed_file(released, place, key):  # noqa: F811
    client, _ = place
    confirmed_file(client, WITH_AI, version=10, expires_in=timedelta(days=5))
    file = confirmed_file(client, [*WITH_AI, REPORTS], version=11)
    FeatureFile.objects.filter(pk=file.pk).update(state="failed")  # guard: unscoped-ok: test
    assert signer.renew_due() == 1
    assert last(client).state == "signed"
    assert AI in FeatureFile.objects.get(request=last(client)).enabled  # guard: unscoped-ok: test


def test_a_file_that_fails_during_the_hold_neither_restarts_it_nor_turns_it_on(
    released, place, boss, clock, key, monkeypatch  # noqa: F811
):  # fmt: skip
    client, server = place
    flags(server, ON)
    file = signed_file(boss, clock, client)
    assert act(boss, clock, client, "suspend").status_code == 202
    req = last(client)
    assert set(req.features) == set(WITH_AI) and signer.sign(req.pk) == "held"
    req.refresh_from_db()
    started = req.hold_started_at
    FeatureFile.objects.filter(pk=file.pk).update(state="failed")  # guard: unscoped-ok: test
    later(monkeypatch, 16)
    assert signer.sign(req.pk) == "signed"
    req.refresh_from_db()
    new = FeatureFile.objects.get(request=req)  # guard: unscoped-ok: test
    assert req.hold_started_at == started and new.enabled == ["suspended_mode", EXAMS] and req.features == [EXAMS]
    from features.models import SignEvent

    event = SignEvent.objects.get(action="features.file_signed", details__file_id=str(new.pk))
    assert "Left out: AI speaking review." in event.owners_body and AI not in event.details["features"]
