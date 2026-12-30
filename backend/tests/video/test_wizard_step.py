"""The onboarding wizard's optional video step: there only while a library can be made, never in the way."""

from __future__ import annotations

import uuid

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from onboarding import readiness, services
from onboarding.models import STEP_KEYS, Onboarding
from tests.onboarding.conftest import make_client
from tests.video.conftest import sign_in
from video.models import VideoLibrary

pytestmark = pytest.mark.django_db

URL = "/api/onboarding/"
ONBOARDER = {"clients.onboard": "all"}
TWELVE = tuple(key for key in STEP_KEYS if key != "video")


@pytest.fixture
def step_on(settings):
    settings.VIDEO_LIBRARY_ENABLED = True


@pytest.fixture
def reader(clock):
    return sign_in(clock, "reader@example.test", {**ONBOARDER, "video.view": "all"})


def wizard(client, **fields):
    return Onboarding.objects.create(client=client, **fields)


def linked(client, actor, **fields):
    return VideoLibrary.objects.create(
        client=client, version=1, library_uuid=uuid.uuid4(), linked_by=actor.user, **fields
    )


def detail(actor, row):
    return actor.get(f"{URL}{row.pk}/").json()


def step_of(actor, row):
    return next(step for step in detail(actor, row)["steps"] if step["key"] == "video")


def check_of(actor, row):
    results = actor.get(f"{URL}{row.pk}/checks/").json()["results"]
    assert tuple(item["step"] for item in results) == STEP_KEYS
    assert [item["step"] for item in results if item["optional"]] == ["video"]
    return next((item["code"], item["status"]) for item in results if item["step"] == "video")


def keep(actor, row, step="video"):
    row.refresh_from_db()
    return actor.send("put", f"{URL}{row.pk}/step/", {"version": row.version, "step": step})


def today(actor):
    return actor.get("/api/today/").json()["sections"]["onboardings"]["results"][0]


@pytest.mark.parametrize(("billing", "library"), [(False, False), (True, False), (False, True)])
def test_while_a_switch_is_off_the_wizard_has_its_12_steps(settings, reader, billing, library):
    settings.VIDEO_BILLING_ENABLED, settings.VIDEO_LIBRARY_ENABLED = billing, library
    client = make_client("sample-one")
    linked(client, reader)
    row = wizard(client)
    before, before_today = detail(reader, row), today(reader)
    assert tuple(step["key"] for step in before["steps"]) == TWELVE and len(TWELVE) == 12
    assert not any(step["optional"] for step in before["steps"])
    assert (before["steps_done"], before["steps_total"], before["resume_step"]) == (0, 12, "client")
    checks = reader.get(f"{URL}{row.pk}/checks/").json()["results"]
    assert tuple(item["step"] for item in checks) == TWELVE

    refused = keep(reader, row)
    assert (refused.status_code, refused.json()["code"]) == (400, "unknown_step")
    # kept while the switch was on: as if nothing were kept
    Onboarding.objects.filter(pk=row.pk).update(current_step="video")  # guard: unscoped-ok: test
    assert detail(reader, row) == before
    assert today(reader) == before_today
    assert reader.get(URL).json()["results"][0]["resume_step"] == "client"


def test_the_step_stands_after_the_domain_and_says_whether_a_library_is_linked(step_on, clock, reader):
    client = make_client("sample-one")
    row = wizard(client)
    keys = [step["key"] for step in detail(reader, row)["steps"]]
    assert keys == list(STEP_KEYS) and keys[keys.index("domain") + 1] == "video"
    assert [step["key"] for step in detail(reader, row)["steps"] if step["optional"]] == ["video"]
    assert check_of(reader, row) == ("library_missing", "warn")
    assert step_of(reader, row) == {
        "key": "video",
        "title": "Video library",
        "hint": "The client's own library at the video service",
        "live": False,
        "state": "next",
        "checked": True,
        "link": "/clients",
        "number": None,
        "optional": True,
    }

    link = linked(client, reader)
    assert check_of(reader, row) == ("library_linked", "ok")
    assert step_of(reader, row)["state"] == "done"
    assert (detail(reader, row)["steps_done"], detail(reader, row)["steps_total"]) == (0, 12)

    link.unlinked_at, link.unlinked_by = timezone.now(), reader.user
    link.save(update_fields=["unlinked_at", "unlinked_by", "updated_at"])
    assert check_of(reader, row) == ("library_missing", "warn")


@pytest.mark.parametrize("perms", [{}, {"video.manage": "all"}])
def test_it_is_hidden_without_the_right_to_read_video(step_on, clock, reader, perms):
    client = make_client("sample-one")
    linked(client, reader)
    row = wizard(client)
    other = sign_in(clock, "other@example.test", {**ONBOARDER, **perms})
    assert check_of(other, row) == ("hidden", "off")
    assert (step_of(other, row)["state"], step_of(other, row)["checked"]) == ("next", False)


def test_every_answer_gives_the_same_numbers_and_the_optional_step_has_none(settings, reader):
    row = wizard(make_client("sample-one"))
    numbers = {}
    for on in (False, True):
        settings.VIDEO_LIBRARY_ENABLED = on
        body = detail(reader, row)
        steps = {step["key"]: step["number"] for step in body["steps"]}
        checks = reader.get(f"{URL}{row.pk}/checks/").json()["results"]
        assert {check["step"]: check["number"] for check in checks} == steps
        assert steps.pop("video", None) is None
        assert list(steps.values()) == list(range(1, body["steps_total"] + 1))
        numbers[on] = steps
    assert numbers[False] == numbers[True]  # the switch moves nobody's number


def test_a_person_may_stand_on_it_and_leave_it(step_on, reader):
    client = make_client("sample-one")
    row = wizard(client)
    kept = keep(reader, row)
    assert (kept.status_code, kept.json()["resume_step"]) == (200, "video")
    assert step_of(reader, row)["state"] == "current"
    assert today(reader)["current_step"] == "Video library"
    linked(client, reader)  # done meanwhile: the first open step
    assert detail(reader, row)["resume_step"] == "client"


@pytest.mark.parametrize("video", [False, None, True])
def test_a_client_who_skips_it_is_all_done(video):
    row = Onboarding(client=make_client("sample-one"))
    got = services.summary_of(row, {**dict.fromkeys(STEP_KEYS, True), "video": video})
    assert (got["steps_done"], got["steps_total"], got["resume_step"]) == (12, 12, None)


def test_the_many_clients_answer_agrees_and_costs_the_same_for_any_number(step_on, clock, reader):
    rows = [wizard(make_client(f"sample-{n}")) for n in range(5)]
    for row in rows[:2]:
        linked(row.client, reader)

    def answers(some):
        with CaptureQueriesContext(connection) as captured:
            progress = readiness.progress_of(reader.user, some)
        return [progress[row.pk]["video"] for row in some], len(captured)

    many, cost = answers(rows)
    assert many == [True, True, False, False, False]
    assert many == [check_of(reader, row)[1] == "ok" for row in rows]
    assert answers(rows[:1]) == ([True], cost)
    blind = sign_in(clock, "blind@example.test", ONBOARDER)
    assert {done["video"] for done in readiness.progress_of(blind.user, rows).values()} == {None}
