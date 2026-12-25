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
from features.models import (
    FeatureFile,
    SignEvent,
    SigningKey,
    SigningRequest,
    features_on,
    held_file,
    screens_needed,
)
from fleet.models import Server
from monitoring.models import ServerHealth
from tests.features.test_screens import AI, EXAMS, ON, REPORTS, STAFF_OFF, WITH_AI, refused, released, took  # noqa: F401
from tests.features.test_signer import ask, choose_for, confirmed_file, kek, key, later, make_request  # noqa: F401
from tests.features.test_signer_rotation import rotation_request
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
    running_server,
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


def in_service(server, back: bool) -> None:
    Server.objects.filter(pk=server.pk).update(  # guard: unscoped-ok: test
        status="ready" if back else "decommissioned"
    )


def expired_on(client, server) -> FeatureFile:
    """A file with AI speaking that was never confirmed: it failed after ``server`` took it."""
    file = took(confirmed_file(client, WITH_AI), server)
    FeatureFile.objects.filter(pk=file.pk).update(state="failed")  # guard: unscoped-ok: test
    return file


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
    for server in Server.objects.filter(client=client, status="ready"):  # guard: unscoped-ok: test
        took(file, server)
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
    assert refresh(file).state == "failed" and held_file(client.pk) is None and screens_needed(server) == {}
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
    assert set(screens_needed(one)) == {"student_v2", "staff_v2"} and screens_needed(two) == {}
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
    old = took(confirmed_file(client, [EXAMS], version=10), server)
    file = confirmed_file(client, WITH_AI, version=11)
    FeatureFile.objects.filter(pk=file.pk).update(state="failed")  # guard: unscoped-ok: test
    FeatureDelivery.objects.create(  # guard: unscoped-ok: test setup
        file=file, client=client, server=server, trigger="manual", state=state, result=result
    )
    assert held_file(client.pk).pk == (file.pk if held else old.pk)
    in_service(server, False)  # what it holds is not the client's any more
    assert held_file(client.pk) is None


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
    event = SignEvent.objects.get(action="features.file_signed", details__file_id=str(new.pk))
    assert "Left out: AI speaking review." in event.owners_body and AI not in event.details["features"]


def test_what_the_hold_showed_as_left_out_stays_out_when_the_server_comes_back(
    released, place, boss, clock, key, monkeypatch  # noqa: F811
):  # fmt: skip
    client, server = place
    expired_on(client, server)
    in_service(server, False)
    assert act(boss, clock, client, "suspend").status_code == 202
    req = last(client)
    assert req.features == [EXAMS] and signer.sign(req.pk) == "held"
    req.refresh_from_db()
    started = req.hold_started_at
    in_service(server, True)
    assert held_file(client.pk) is not None  # held again, before the file is signed
    assert signer.sign(req.pk) == "held"
    later(monkeypatch, 16)
    assert signer.sign(req.pk) == "signed"
    req.refresh_from_db()
    new = FeatureFile.objects.get(request=req)  # guard: unscoped-ok: test
    assert req.hold_started_at == started and new.enabled == ["suspended_mode", EXAMS] and req.features == [EXAMS]


def test_a_server_gone_only_while_the_hold_starts_is_shown_and_stays_out(
    released, place, boss, clock, key, monkeypatch  # noqa: F811
):  # fmt: skip
    """Asked with the feature, held without it: the request takes the set the hold shows, and the Owners are told."""
    client, server = place
    expired_on(client, server)
    assert act(boss, clock, client, "suspend").status_code == 202
    req = last(client)
    assert set(req.features) == set(WITH_AI)
    in_service(server, False)
    assert signer.sign(req.pk) == "held"
    req.refresh_from_db()
    assert req.features == [EXAMS]
    hold = SignEvent.objects.get(action="features.hold_started", details__request_id=str(req.pk))
    assert "Left out: AI speaking review." in hold.owners_body and AI not in hold.details["features"]
    in_service(server, True)
    later(monkeypatch, 16)
    assert signer.sign(req.pk) == "signed"
    assert FeatureFile.objects.get(request=req).enabled == ["suspended_mode", EXAMS]  # guard: unscoped-ok: test


def test_a_server_that_leaves_during_the_hold_and_an_un_suspend_at_once(
    released, place, boss, clock, key, monkeypatch  # noqa: F811
):  # fmt: skip
    client, server = place
    expired_on(client, server)
    assert act(boss, clock, client, "suspend").status_code == 202
    req = last(client)
    assert signer.sign(req.pk) == "held"
    req.refresh_from_db()
    started = req.hold_started_at
    in_service(server, False)
    with monkeypatch.context() as shifted:
        later(shifted, 16)
        assert signer.sign(req.pk) == "signed"
    req.refresh_from_db()
    new = FeatureFile.objects.get(request=req)  # guard: unscoped-ok: test
    assert req.hold_started_at == started and new.enabled == ["suspended_mode", EXAMS]
    event = SignEvent.objects.get(action="features.file_signed", details__file_id=str(new.pk))
    assert "Left out: AI speaking review." in event.owners_body
    FeatureFile.objects.filter(pk=new.pk).update(state="confirmed")  # guard: unscoped-ok: test
    in_service(server, True)
    assert suspension(boss, clock, client, "unsuspend", monkeypatch, 2).enabled == [EXAMS]


@pytest.mark.parametrize("ui", [STAFF_OFF, ON], ids=["off", "on"])
def test_a_replacement_server_does_not_inherit_what_the_old_one_held(
    released, place, boss, clock, key, ui  # noqa: F811
):  # fmt: skip
    client, old = place
    took(confirmed_file(client, WITH_AI), old)
    choose_for(client, WITH_AI)
    flags(old, STAFF_OFF)
    assert ask(boss, clock, client)[0].status_code == 202  # the old server holds it: nothing is turned on
    in_service(old, False)
    flags(running_server(client=client, label="replacement"), ui)
    assert signer.sign(last(client).pk) == ("signed" if ui is ON else "refused")
    if ui is not ON:
        assert last(client).refusal == "screens_not_on"
        refused(ask(boss, clock, client)[0])


@pytest.mark.parametrize("kind", ["renewal", "rotation"])
def test_a_renewal_and_a_rotation_of_a_client_with_a_replaced_server_never_ask(
    released, place, key, monkeypatch, kind  # noqa: F811
):  # fmt: skip
    if kind == "rotation":
        signer.generate_key(next_key=True)
    client, old = place
    active = signer._private_key(SigningKey.objects.get(state="active"))
    took(confirmed_file(client, WITH_AI, private=active, expires_in=timedelta(days=5)), old)
    in_service(old, False)
    flags(running_server(client=client, label="replacement"), STAFF_OFF)
    assert held_file(client.pk) is None
    if kind == "renewal":
        assert signer.renew_due() == 1
        req = last(client)
    else:
        req = rotation_request(client)
        assert signer.sign(req.pk) == "held"
        later(monkeypatch, 61)
        assert signer.sign(req.pk) == "signed"
    req.refresh_from_db()
    assert req.state == "signed"
    assert AI in FeatureFile.objects.get(request=req).enabled  # guard: unscoped-ok: test


EVERYTHING = [*WITH_AI, REPORTS]


def gone(server, how: str) -> None:
    fields = {"archived": {"archived_at": timezone.now()}, "unassigned": {"client": None}}[how]
    Server.objects.filter(pk=server.pk).update(**fields)  # guard: unscoped-ok: test


@pytest.mark.parametrize("how", ["archived", "unassigned"])
@pytest.mark.parametrize("before", ["cancelled", "signed", "delivered", "confirmed"])
def test_an_un_suspend_gives_back_all_the_client_had_while_its_server_is_away(
    released, place, boss, clock, fake, key, monkeypatch, before, how  # noqa: F811
):  # fmt: skip
    client, server = place
    took(confirmed_file(client, EVERYTHING), server)
    flags(server, STAFF_OFF)
    assert act(boss, clock, client, "suspend").status_code == 202
    req = last(client)
    assert signer.sign(req.pk) == "held"
    if before == "cancelled":
        owner = sign_in(clock, "owner@example.test", owner=True)
        owner.step_up(clock, "features.hold_cancel")
        assert owner.send("post", f"/api/features/requests/{req.pk}/cancel/").status_code == 200
    else:
        with monkeypatch.context() as shifted:
            later(shifted, 16)
            assert signer.sign(req.pk) == "signed"
        file = FeatureFile.objects.get(request=req)  # guard: unscoped-ok: test
        assert set(file.enabled) == {*EVERYTHING, "suspended_mode"}
        if before != "signed":
            took(file, server, *(("unknown", "lost") if before == "delivered" else ()))
            FeatureFile.objects.filter(pk=file.pk).update(state=before)  # guard: unscoped-ok: test
    gone(server, how)
    assert act(boss, clock, client, "unsuspend", version=2).status_code == 202
    back = last(client)
    assert set(back.features) == set(EVERYTHING)  # web and the signer agree
    assert signer.sign(back.pk) == "signed"  # at once
    back.refresh_from_db()
    new = FeatureFile.objects.get(request=back)  # guard: unscoped-ok: test
    assert set(new.enabled) == set(back.features) == set(EVERYTHING) and back.hold_started_at is None
    Server.objects.filter(pk=server.pk).update(client=client, archived_at=None)  # guard: unscoped-ok: test
    delivery.tick(timezone.now())
    run(fake, one_delivery(file=new, server=server), [result_line(new)])
    server.refresh_from_db()
    assert refresh(new).state == "confirmed" and features_on(server) == set(EVERYTHING)


def test_a_suspend_asked_while_the_server_is_away_keeps_what_the_confirmed_file_has(
    released, place, boss, clock, key, monkeypatch  # noqa: F811
):  # fmt: skip
    client, server = place
    took(confirmed_file(client, EVERYTHING), server)
    gone(server, "archived")
    replacement = running_server(client=client, label="replacement")
    flags(replacement, STAFF_OFF)
    assert set(suspension(boss, clock, client, "suspend", monkeypatch, 1).enabled) == {*EVERYTHING, "suspended_mode"}
    assert set(suspension(boss, clock, client, "unsuspend", monkeypatch, 2).enabled) == set(EVERYTHING)
    assert set(screens_needed(replacement)) == {"student_v2", "staff_v2"}  # its alert tells it, as after a renewal


def test_what_the_request_left_out_is_not_brought_back_by_the_confirmed_file(
    released, place, key, clock  # noqa: F811
):  # fmt: skip
    """The request says what the Owners were told: the confirmed file adds nothing to it."""
    client, server = place
    took(confirmed_file(client, [*EVERYTHING, "suspended_mode"]), server)
    asker = sign_in(clock, "asker@example.test", PERMS)
    req = make_request(asker, client, [EXAMS, REPORTS], kind="unsuspend")
    assert signer.sign(req.pk) == "signed"
    assert set(FeatureFile.objects.get(request=req).enabled) == {EXAMS, REPORTS}  # guard: unscoped-ok: test


def test_the_normal_request_still_does_not_count_a_confirmed_file_on_no_server(
    released, place, boss, clock, key  # noqa: F811
):  # fmt: skip
    client, server = place
    took(confirmed_file(client, EVERYTHING), server)
    choose_for(client, EVERYTHING)
    gone(server, "archived")
    flags(running_server(client=client, label="replacement"), STAFF_OFF)
    refused(ask(boss, clock, client)[0])
