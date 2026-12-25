"""A feature that needs the platform's screens (features.screens): turning AI speaking on for a client is refused unless
the newest report of every server of it in service says both screens are on, at every place where a set becomes a
client's and again just before the signer signs. A client that already has it is never refused by this rule.

``ai_speaking`` is not released yet (refused earlier, ``unreleased_feature``), so the catalog is patched here."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from django.utils import timezone

from deployments.models import FeatureDelivery
from features import catalog, screens, signer
from features.models import NEEDS_SCREENS, SCREEN_NAMES, ChosenPackage, FeatureFile, Package, SigningKey, SigningRequest
from fleet.models import Client
from monitoring.models import ServerHealth
from notifications.models import Alert
from tests.features.conftest import PURPOSE, client_path, create, make_client, package_path, sign_in
from tests.features.test_mac_rotation import active, check, mac, rotation  # noqa: F401  (fixtures and helpers)
from tests.features.test_mac_rotation import ask as ask_move
from tests.features.test_signer import (  # noqa: F401  (fixtures and helpers)
    ask,
    choose_for,
    confirmed_file,
    file_of,
    kek,
    key,
    later,
    make_request,
    requester,
)
from tests.features.test_signer_rotation import rotation_request
from tests.features.test_suspension import act, confirmed
from tests.fleet.conftest import make_server
from tests.rbac import conftest as rbac_conftest

pytestmark = pytest.mark.django_db
commit_per_request = rbac_conftest.commit_per_request  # a fixture: on_commit callbacks run at each request's end
AI, EXAMS, REPORTS = "ai_speaking", "exams", "reports"
WITH_AI = [AI, EXAMS]
ON = {"student_v2": True, "staff_v2": True}
STUDENT_OFF, STAFF_OFF = {**ON, "student_v2": False}, {**ON, "staff_v2": False}
UNKNOWN = object()  # a report before /3: no ``ui`` key at all


@pytest.fixture
def released(monkeypatch):
    """The panel's list on the day AI speaking is marked released."""
    features = tuple(replace(f, released=True) if f.key == AI else f for f in catalog.FEATURES)
    monkeypatch.setattr(catalog, "FEATURES", features)


@pytest.fixture
def suspender(db, clock):
    return sign_in(clock, "suspender@example.test", {"clients.suspend": "all", "clients.view": "all"})


def reporting(client, ui=ON, *, status="ready", ago=timedelta(minutes=1), **fields):
    """A server of ``client`` whose newest live report, ``ago`` old, carries these screen flags."""
    server = make_server(client=client, status=status, **fields)
    release = {} if ui is UNKNOWN else {"ui": ui}
    ServerHealth.objects.create(  # guard: unscoped-ok: test setup
        server=server, last_report_at=timezone.now() - ago, current={"detail": {"release": release}}
    )
    return server


def took(file, server, state="confirmed", result="installed") -> FeatureFile:
    """``server`` answered for ``file``: by default it confirmed it."""
    FeatureDelivery.objects.create(  # guard: unscoped-ok: test setup
        file=file, client=file.client, server=server, trigger="manual", state=state, result=result
    )
    return file


def choose(actor, clock, client, version=0, **body):
    actor.step_up(clock, PURPOSE)
    return actor.send("post", client_path(client), {"reason": "Bigger plan", "version": version, **body})


def refused(response) -> str:
    assert response.status_code == 409, response.content
    assert response.json()["code"] == "screens_not_on"
    return response.json()["message"]


# --- the rule ---------------------------------------------------------------------------------------------------------


def test_the_table_names_catalog_features_and_known_screens():
    assert set(NEEDS_SCREENS) <= set(catalog.by_key())
    assert {flag for flags in NEEDS_SCREENS.values() for flag in flags} <= set(SCREEN_NAMES)


def test_until_it_is_released_it_is_refused_earlier_as_before(manager, clock):
    client = make_client()
    reporting(client)
    response = choose(manager, clock, client, features=WITH_AI)
    assert response.status_code == 400 and response.json()["code"] == "unreleased_feature"


@pytest.mark.parametrize(
    ("servers", "off", "unknown"),
    [
        ([STUDENT_OFF], ["student"], []),
        ([STAFF_OFF], ["staff"], []),
        ([ON, STAFF_OFF], ["staff"], []),  # every server, not one of them
        ([None], [], ["student", "staff"]),
        ([UNKNOWN], [], ["student", "staff"]),  # /1 and /2
        ([ON, None], [], ["student", "staff"]),
        ([STUDENT_OFF, None], ["student"], ["staff"]),
    ],
)
def test_a_custom_set_is_refused_and_the_message_names_the_screens_never_a_server(
    released, manager, clock, servers, off, unknown
):
    client = make_client()
    labels = [reporting(client, ui).label for ui in servers]
    detail = refused(choose(manager, clock, client, features=WITH_AI))
    said_off = detail.partition("Off: ")[2].partition(".")[0]
    said_unknown = detail.partition("Not reported lately: ")[2].partition(".")[0]
    assert [name for name in ("student", "staff") if name in said_off] == off
    assert [name for name in ("student", "staff") if name in said_unknown] == unknown
    assert not any(label in detail for label in labels)
    assert detail.startswith("AI speaking review needs") and AI not in detail
    assert manager.get(client_path(client)).json()["chosen_package"] is None


def test_with_both_on_everywhere_it_is_chosen(released, manager, clock):
    client = make_client()
    reporting(client)
    reporting(client, status="maintenance")
    reporting(client, STAFF_OFF, status="decommissioned")  # not in service: not asked
    reporting(make_client(), STAFF_OFF)  # another client's
    assert choose(manager, clock, client, features=WITH_AI).status_code == 200


def test_a_client_without_a_server_in_service_is_refused(released, manager, clock):
    client = make_client()
    reporting(client, status="provisioned")
    assert "no server in service" in refused(choose(manager, clock, client, features=WITH_AI))


def test_a_report_counts_until_the_server_is_shown_as_silent(released, manager, clock):
    old, fresh, never = make_client(), make_client(), make_client()
    reporting(old, ago=timedelta(minutes=5))
    reporting(fresh, ago=timedelta(minutes=4))
    make_server(client=never, status="ready")
    assert "Not reported" in refused(choose(manager, clock, old, features=WITH_AI))
    assert "Not reported" in refused(choose(manager, clock, never, features=WITH_AI))
    assert choose(manager, clock, fresh, features=WITH_AI).status_code == 200


def test_with_no_reader_registered_nothing_is_known(monkeypatch):
    monkeypatch.setattr(screens, "_readers", {})
    assert "Not reported" in screens.problem(None, [AI]) and screens.problem(None, [EXAMS]) == ""


# --- where a set becomes a client's -----------------------------------------------------------------------------------


def test_choosing_and_re_applying_a_package_are_refused_and_editing_one_is_not(released, manager, clock):
    client = make_client()
    package = create(manager, clock, name="Exams", features=[EXAMS])  # about no client
    assert choose(manager, clock, client, package=package["id"]).status_code == 200
    manager.step_up(clock, PURPOSE)
    edited = manager.send("patch", package_path(package["id"]), {"version": 1, "features": WITH_AI})
    assert edited.status_code == 200, edited.content
    assert manager.get(client_path(client)).json()["chosen_package"]["features"] == [EXAMS]  # the edit reached nobody
    again = client_path(client, "reapply")
    manager.step_up(clock, PURPOSE)
    refused(manager.send("post", again, {"reason": "Bigger plan", "version": 1}))
    other = make_client()
    refused(choose(manager, clock, other, package=package["id"]))
    reporting(client)
    # the refusal spent no step-up: the same one is still good
    assert manager.send("post", again, {"reason": "Bigger plan", "version": 1}).status_code == 200


def test_asking_for_a_file_is_refused_when_the_choice_is_old(released, requester, clock):  # noqa: F811
    client = make_client()
    choose_for(client, WITH_AI)
    server = reporting(client, STAFF_OFF)
    response, delay = ask(requester, clock, client)
    refused(response)
    assert not delay.called and not SigningRequest.objects.filter(client=client).exists()  # guard: unscoped-ok: test
    ServerHealth.objects.filter(server=server).update(  # guard: unscoped-ok: test
        current={"detail": {"release": {"ui": ON}}}
    )
    response, _ = ask(requester, clock, client)
    assert response.status_code in (201, 202), response.content


def test_the_move_from_the_mac_key_is_refused_when_it_would_turn_it_on(
    released, commit_per_request, clock, mac, active  # noqa: F811
):  # fmt: skip
    client = make_client(slug="client-a")
    server = reporting(client, STUDENT_OFF)
    boss = sign_in(clock, "owner@example.test", owner=True)
    raw = rotation(mac)
    refused(check(boss, client, raw))
    response, _ = ask_move(boss, clock, client, raw)
    refused(response)
    ServerHealth.objects.filter(server=server).update(  # guard: unscoped-ok: test
        current={"detail": {"release": {"ui": ON}}}
    )
    assert AI in check(boss, client, raw).json()["features"]


# --- the signer -------------------------------------------------------------------------------------------------------


def test_the_signer_asks_again_just_before_it_signs(released, requester, key):  # noqa: F811
    client = make_client()
    server = reporting(client, STAFF_OFF)
    req = make_request(requester, client, WITH_AI)
    assert signer.sign(req.pk) == "refused"
    req.refresh_from_db()
    assert req.refusal == "screens_not_on"
    ServerHealth.objects.filter(server=server).update(  # guard: unscoped-ok: test
        current={"detail": {"release": {"ui": ON}}}
    )
    assert signer.sign(make_request(requester, client, WITH_AI).pk) == "signed"


def test_after_a_hold_the_signer_asks_with_the_reports_of_that_moment(
    released, requester, key, monkeypatch  # noqa: F811
):  # fmt: skip
    client = make_client()
    confirmed_file(client, [EXAMS, REPORTS])
    server = reporting(client, None)
    req = make_request(requester, client, WITH_AI)  # drops reports: held
    assert signer.sign(req.pk) == "held"
    ServerHealth.objects.filter(server=server).update(  # guard: unscoped-ok: test
        current={"detail": {"release": {"ui": ON}}}
    )
    later(monkeypatch, 61)
    assert signer.sign(req.pk) == "signed"


# --- a suspension of a client with no file yet: never refused, and never turns it on ----------------------------------


@pytest.mark.parametrize("before", ["no_report", STAFF_OFF, ON], ids=["no_report", "off", "on"])
@pytest.mark.parametrize("first", ["suspend", "unsuspend"])
def test_a_first_file_through_a_suspension_goes_through_without_it(
    released, suspender, clock, key, monkeypatch, first, before  # noqa: F811
):  # fmt: skip
    client = make_client(status=Client.Status.ACTIVE if first == "suspend" else Client.Status.SUSPENDED)
    choice = choose_for(client, [*WITH_AI, REPORTS], suspender.user)
    package = Package.objects.create(  # guard: unscoped-ok: test setup
        name="Everything", features=choice.features, created_by=suspender.user, updated_by=suspender.user
    )
    ChosenPackage.objects.filter(pk=choice.pk).update(package=package, package_version=1)  # guard: unscoped-ok: test
    server = make_server(client=client, status="ready") if before == "no_report" else reporting(client, before)
    version = 1
    for action in ("suspend", "unsuspend") if first == "suspend" else ("unsuspend",):
        assert act(suspender, clock, client, action, version=version).status_code == 202
        version += 1
        req = SigningRequest.objects.get(client=client, state="pending")  # guard: unscoped-ok: test
        assert set(req.features) == {EXAMS, REPORTS} and req.package_id is None
        # the screens change between the request and the signing: nothing depends on them
        ServerHealth.objects.filter(server=server).update(  # guard: unscoped-ok: test
            current={"detail": {"release": {"ui": STUDENT_OFF}}}
        )
        if action == "suspend":
            assert signer.sign(req.pk) == "held"
            later(monkeypatch, 61)
        assert signer.sign(req.pk) == "signed"
        file = file_of(req)
        assert set(file.enabled) - {"suspended_mode"} == set(req.features)  # what was asked is what was signed
        assert ("suspended_mode" in file.enabled) is (action == "suspend")
        assert file.package_id is None  # shown as a custom set: it is not the package's
        FeatureFile.objects.filter(pk=file.pk).update(state="confirmed")  # guard: unscoped-ok: test
    texts = [alert.text for alert in Alert.objects.filter(kind="clients.suspension_pending").order_by("opened_at")]
    assert ["AI speaking review" in text for text in texts] == ([True, True] if first == "suspend" else [True])
    choice.refresh_from_db()
    assert AI in choice.features and choice.package_id == package.pk  # the choice itself did not change


@pytest.mark.parametrize("when", ["before", "during"])
def test_a_first_file_waits_for_a_suspension_so_its_record_and_its_file_match(
    released, requester, suspender, clock, key, monkeypatch, when  # noqa: F811
):  # fmt: skip
    client = make_client()
    reporting(client)
    choose_for(client, WITH_AI)
    if when == "before":  # asked before the suspension, not taken by the signer yet
        assert ask(requester, clock, client)[0].status_code == 202
    assert act(suspender, clock, client, "suspend").status_code == 202
    suspend = SigningRequest.objects.get(client=client, kind="suspend")  # guard: unscoped-ok: test
    if when == "during":
        assert signer.sign(suspend.pk) == "held"
        make_request(requester, client, WITH_AI)  # web refuses it; the signer does not count on that
    first = SigningRequest.objects.get(client=client, kind="sign")  # guard: unscoped-ok: test
    assert signer.sign(first.pk) == "refused"
    first.refresh_from_db()
    assert first.refusal == "suspension_waiting"
    if when == "before":
        assert signer.sign(suspend.pk) == "held"
    later(monkeypatch, 61)
    assert signer.sign(suspend.pk) == "signed"
    assert suspend.features == [EXAMS] and file_of(suspend).enabled == ["suspended_mode", EXAMS]


def test_after_it_the_feature_needs_the_normal_request(released, suspender, requester, clock, key):  # noqa: F811
    client = make_client(status=Client.Status.SUSPENDED)
    choose_for(client, WITH_AI, suspender.user)
    server = reporting(client, None)
    assert act(suspender, clock, client, "unsuspend").status_code == 202
    assert signer.sign(SigningRequest.objects.get(client=client).pk) == "signed"  # guard: unscoped-ok: test
    FeatureFile.objects.filter(client=client).update(state="confirmed")  # guard: unscoped-ok: test
    refused(ask(requester, clock, client)[0])
    ServerHealth.objects.filter(server=server).update(  # guard: unscoped-ok: test
        current={"detail": {"release": {"ui": ON}}}
    )
    assert ask(requester, clock, client)[0].status_code in (201, 202)


@pytest.mark.parametrize("kind", ["suspend", "unsuspend"])
def test_the_signer_leaves_it_out_by_itself_whatever_the_request_says(
    released, requester, key, monkeypatch, kind  # noqa: F811
):  # fmt: skip
    client = make_client(status=Client.Status.SUSPENDED if kind == "suspend" else Client.Status.ACTIVE)
    reporting(client)
    req = make_request(requester, client, WITH_AI, kind=kind)
    if kind == "suspend":
        assert signer.sign(req.pk) == "held"
        req.refresh_from_db()
        assert req.features == [EXAMS]  # what the hold shows; correcting it does not start the hold again
        later(monkeypatch, 61)
    assert signer.sign(req.pk) == "signed" and AI not in file_of(req).enabled


def test_leaving_it_out_takes_what_requires_it_along(monkeypatch):
    more = (
        catalog.Feature("ai_scores", "AI scores", "Test only.", requires=(AI,), group="learning"),
        catalog.Feature("ai_league", "AI league", "Test only.", requires=("ai_scores",), group="learning"),
    )
    monkeypatch.setattr(catalog, "FEATURES", (*catalog.FEATURES, *more))
    assert screens.without(["ai_league", "ai_scores", *WITH_AI, REPORTS]) == [EXAMS, REPORTS]
    assert screens.without([EXAMS, REPORTS]) == [EXAMS, REPORTS]


def test_a_valid_set_never_ends_empty_or_without_a_core_feature():
    """What keeps a suspension possible when such features are left out: a new line of the table that breaks this needs
    another answer first."""
    known = catalog.by_key()
    for name in NEEDS_SCREENS:
        assert not known[name].core
        assert any(need not in NEEDS_SCREENS for need in known[name].requires)


@pytest.mark.parametrize("action", ["suspend", "unsuspend"])
@pytest.mark.parametrize("has_file", [True, False])
def test_web_refuses_a_normal_request_while_a_suspension_is_undecided(
    released, requester, suspender, clock, key, action, has_file  # noqa: F811
):  # fmt: skip
    suspended = action == "unsuspend"
    client = make_client(status=Client.Status.SUSPENDED if suspended else Client.Status.ACTIVE)
    choose_for(client, [EXAMS])
    if has_file:
        confirmed_file(client, [EXAMS, "suspended_mode"] if suspended else [EXAMS])
    other = make_client(slug="other")
    choose_for(other, [EXAMS])
    assert act(suspender, clock, client, action).status_code == 202
    assert ask(requester, clock, other)[0].status_code == 202  # another client is not concerned
    waiting = SigningRequest.objects.get(client=client, kind=action)  # guard: unscoped-ok: test
    response, _ = ask(requester, clock, client)
    assert response.status_code == 409 and response.json()["code"] == "suspension_waiting"
    assert "once the client is active" in response.json()["message"]
    assert not SigningRequest.objects.filter(client=client, kind="sign", state="pending").exists()
    if action == "suspend":
        assert signer.sign(waiting.pk) == "held"
        assert ask(requester, clock, client)[0].json()["code"] == "suspension_waiting"  # during its hold too
        SigningRequest.objects.filter(pk=waiting.pk).update(state="cancelled")  # guard: unscoped-ok: test
        response, _ = ask(requester, clock, client)  # the status stays: the signer would refuse it later
        assert response.status_code == 409 and response.json()["code"] == "end_suspension_first"
        assert "End the suspension first" in response.json()["message"]
        by_hand = make_request(requester, client, [EXAMS])  # the signer does not count on web, with or without a file
        assert signer.sign(by_hand.pk) == "refused"
        by_hand.refresh_from_db()
        assert by_hand.refusal == "end_suspension_first"
        assert act(suspender, clock, client, "unsuspend", version=2).status_code == 202
        back = SigningRequest.objects.get(client=client, kind="unsuspend")  # guard: unscoped-ok: test
        assert signer.sign(back.pk) == "signed"
    else:
        assert signer.sign(waiting.pk) == "signed"
    assert ask(requester, clock, client)[0].status_code == 202


def test_choosing_a_package_for_a_suspended_client_signs_nothing(manager, clock):
    client = make_client(status=Client.Status.SUSPENDED)
    assert choose(manager, clock, client, features=[EXAMS]).status_code == 200
    assert not SigningRequest.objects.filter(client=client).exists()  # guard: unscoped-ok: test


# --- a client that already has it: never refused, with no report at all -----------------------------------------------


def test_a_renewal_is_signed_with_no_report(released, key):  # noqa: F811
    client = make_client()
    make_server(client=client, status="ready")
    confirmed_file(client, WITH_AI, expires_in=timedelta(days=5))
    assert signer.renew_due() == 1
    req = SigningRequest.objects.get(client=client, kind="renewal")  # guard: unscoped-ok: test
    assert req.state == "signed" and AI in file_of(req).enabled


def test_a_suspension_and_an_un_suspension_are_signed_with_no_report(
    released, requester, key, monkeypatch  # noqa: F811
):  # fmt: skip
    client = make_client(status=Client.Status.SUSPENDED)
    server = make_server(client=client, status="ready")
    took(confirmed_file(client, WITH_AI), server)
    req = make_request(requester, client, WITH_AI, kind="suspend")
    assert signer.sign(req.pk) == "held"
    later(monkeypatch, 61)
    assert signer.sign(req.pk) == "signed"
    assert set(file_of(req).enabled) == {*WITH_AI, "suspended_mode"}
    took(file_of(req), server)
    FeatureFile.objects.filter(request=req).update(state="confirmed")  # guard: unscoped-ok: test
    Client.objects.filter(pk=client.pk).update(status="active")  # guard: unscoped-ok: test
    back = make_request(requester, client, WITH_AI, kind="unsuspend")
    assert signer.sign(back.pk) == "signed" and set(file_of(back).enabled) == set(WITH_AI)


@pytest.mark.parametrize("action", ["suspend", "unsuspend"])
def test_web_accepts_both_with_no_report(released, suspender, clock, action):
    suspended = action == "unsuspend"
    client = make_client(status=Client.Status.SUSPENDED if suspended else Client.Status.ACTIVE)
    make_server(client=client, status="ready")
    confirmed(client, [*WITH_AI, "suspended_mode"] if suspended else WITH_AI)
    assert act(suspender, clock, client, action).status_code == 202


def test_a_key_rotation_is_signed_with_no_report(released, key, monkeypatch):  # noqa: F811
    signer.generate_key(next_key=True)
    client = make_client()
    make_server(client=client, status="ready")
    confirmed_file(client, WITH_AI, private=signer._private_key(SigningKey.objects.get(state="active")))
    req = rotation_request(client)
    assert signer.sign(req.pk) == "held"
    later(monkeypatch, 61)
    assert signer.sign(req.pk) == "signed" and AI in file_of(req).enabled


def test_a_change_of_its_other_features_is_not_turning_it_on(released, manager, requester, clock, key):  # noqa: F811
    client = make_client()
    server = make_server(client=client, status="ready")
    took(confirmed_file(client, WITH_AI), server)
    assert choose(manager, clock, client, features=[*WITH_AI, REPORTS]).status_code == 200
    response, _ = ask(requester, clock, client)
    assert response.status_code in (201, 202), response.content
    req = SigningRequest.objects.get(client=client, state="pending")  # guard: unscoped-ok: test
    assert signer.sign(req.pk) == "signed"


def test_a_client_whose_newest_file_dropped_it_is_turning_it_on_again(released, manager, clock):
    client = make_client()
    server = make_server(client=client, status="ready")
    took(confirmed(client, WITH_AI, version=100), server)
    took(confirmed(client, [EXAMS], version=101), server)
    refused(choose(manager, clock, client, features=WITH_AI))
