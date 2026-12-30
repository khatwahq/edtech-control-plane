"""What the Learning report adds up (``learning.figures``). Documents are made here, pass the schema's own rules, and
every number is made up."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import pytest

from finance.models import ReportSigningKey
from learning import document, figures
from learning.models import LearningDocument
from tests.accounts.conftest import make_user
from tests.finance.monthly_kit import Platform

from .test_document import HIDDEN, PAYLOAD, SMALL

pytestmark = pytest.mark.django_db

NOV = date(2026, 11, 1)
END = date(2026, 11, 30)
ACTIVITY = {
    "active_30d": 200,
    "with_paid_access": 150,
    "active_with_paid_access": 120,
    "paid_30d": 100,
    "active_and_paid_30d": 80,
}


@pytest.fixture
def owner():
    return make_user("owner@example.test", owner=True)[0]


@pytest.fixture
def platform():
    platform = Platform()
    platform.trust()
    return platform


def state(**changes) -> dict:
    return {"activity": ACTIVITY, "courses": [], "cohorts": [], "speaking": None, **changes}


def exam(pk=1, attempts=40, passed=20, failed=20, **changes) -> dict:
    row = {"id": pk, "title": None, "attempts": attempts, "retakes": 0, "ungraded": 0}
    return {**row, "with_pass_mark": attempts, "passed": passed, "failed": failed, "score_sum": None, **changes}


def small_exam(pk=1) -> dict:
    return {"id": pk, "title": None, **dict.fromkeys(document.EXAM_KEYS[2:], SMALL)}


def question(pk=1, exam_id=1, earned=3000, possible=4000, answered=40) -> dict:
    row = {"id": pk, "exam_id": exam_id, "answered": answered, "small_side": None}
    return {**row, "marks_earned": earned, "marks_possible": possible}


def small_question(pk=1, exam_id=1) -> dict:
    return question(pk, exam_id, SMALL, SMALL, SMALL)


def keep(platform, day: date, *, revision=1, state=None, exams=(), questions=(), rest=None, hours=None, devices=None):
    """Stores one document of ``day``, checked by the schema first."""
    data = json.loads(PAYLOAD)
    last = day == figures.next_month(figures.month_of(day)) - timedelta(days=1)
    tracked = hours is not None
    data |= {
        "server": str(platform.server.pk),
        "client": platform.client.slug,
        "day": day.isoformat(),
        "generated_at": f"{day + timedelta(days=1)}T03:00:00Z",
        "revision": revision,
        "state": state,
        "measured_by": {"tracker": "on" if tracked else "off", "watch": "none"},
        "counts": {
            "hours": hours,
            "devices": (devices or dict.fromkeys(document.DEVICE_KEYS, 0)) if tracked else None,
            "exams": list(exams),
            "questions": list(questions),
        },
        "rest": (rest or {"exams": [], "questions": [], "withheld": False}) if last else None,
    }
    payload = document.canonical(data)
    document.parse(payload)
    LearningDocument.objects.create(  # guard: unscoped-ok: test
        client=platform.client,
        server=platform.server,
        signer=ReportSigningKey.objects.get(server=platform.server),  # guard: unscoped-ok: test
        day=day,
        revision=revision,
        generated_at=datetime(2026, 12, 1, tzinfo=UTC),
        has_state=state is not None,
        content_sha256="0" * 64,
        payload=payload,
        payload_sha256="0" * 64,
        signature=b"0" * 64,
        received_at=datetime(2026, 12, 1, tzinfo=UTC),
    )


def read(owner, *platforms, first=NOV, last=END) -> dict:
    return figures.figures(owner, [platform.client.pk for platform in platforms], first, last)


def total(value, withheld=0) -> dict:
    return {"value": value, "withheld": withheld}


def share(bp, of, withheld=0) -> dict:
    return {"share_bp": bp, "of": of, "withheld": withheld}


# --- nothing, and who counts -----------------------------------------------------------------------------------------


def test_no_document_is_not_zero(owner, platform):
    found = read(owner, platform)
    assert (found["clients"], found["measured"], found["days"]) == (1, 0, 0)
    assert found["hours"] is None and found["devices"] is None
    assert found["exams"] == {"rows": [], "count": 0, "passed": share(None, 0)}
    assert found["paying"]["paid_30d"] == share(None, 0)
    assert all(week["active_30d"] is None and week["measured"] == 0 for week in found["weeks"])


def test_only_the_clients_asked_for_and_only_for_a_reader(owner, platform):
    other = Platform()
    other.trust()
    keep(platform, NOV, exams=[exam()])
    keep(other, NOV, exams=[exam()])
    assert read(owner, platform)["exams"]["count"] == 1
    assert read(owner, platform, other)["measured"] == 2
    stranger = make_user("nobody@example.test")[0]
    assert read(stranger, platform)["measured"] == 0


def test_the_highest_revision_of_a_day_counts(owner, platform):
    keep(platform, NOV, revision=1, exams=[exam(attempts=40)])
    keep(platform, NOV, revision=7, exams=[exam(attempts=60, passed=30, failed=30)])
    keep(platform, NOV, revision=3, exams=[exam(attempts=50, passed=25, failed=25)])
    (row,) = read(owner, platform)["exams"]["rows"]
    assert row["attempts"] == total(60)


# --- exams -----------------------------------------------------------------------------------------------------------


def test_a_small_day_is_said_and_not_added(owner, platform):
    keep(platform, NOV, exams=[exam()], questions=[question()])
    keep(platform, NOV + timedelta(days=1), exams=[small_exam()], questions=[small_question()])
    found = read(owner, platform)["exams"]
    (row,) = found["rows"]
    assert row["attempts"] == total(40, 1)
    assert row["passed"] == share(5000, 40, 1) == found["passed"]
    assert row["marks"] == share(7500, 4000, 1)


REST = {"exams": [exam(attempts=12, passed=0, failed=12)], "questions": [question(answered=12)], "withheld": False}


def test_the_rest_of_a_whole_month_makes_its_small_days_good(owner, platform):
    keep(platform, NOV, exams=[small_exam()], questions=[small_question()])
    keep(platform, NOV + timedelta(days=1), exams=[small_exam()], questions=[small_question()])
    keep(platform, END, exams=[exam()], questions=[question()], rest=REST)
    (row,) = read(owner, platform)["exams"]["rows"]
    assert row["attempts"] == total(52)
    assert row["passed"] == share(round(20 * 10_000 / 52), 52)
    assert row["marks"] == share(7500, 8000)


def test_the_rest_is_left_out_when_part_of_the_month_is_asked_for(owner, platform):
    keep(platform, NOV, exams=[small_exam()])
    keep(platform, NOV + timedelta(days=5), exams=[small_exam()])
    keep(platform, END, exams=[exam()], rest=REST)
    (row,) = read(owner, platform, first=NOV + timedelta(days=3))["exams"]["rows"]
    assert row["attempts"] == total(40, 1)


def test_a_pass_rate_leaves_out_a_day_that_hides_a_side(owner, platform):
    keep(platform, NOV, exams=[exam(attempts=100, passed=40, failed=60)])
    keep(platform, NOV + timedelta(days=1), exams=[exam(attempts=100, passed=HIDDEN, failed=SMALL)])
    (row,) = read(owner, platform)["exams"]["rows"]
    assert row["attempts"] == total(200)
    assert row["passed"] == share(4000, 100, 1)  # of 100 and not of 200


def test_difficulty_and_order(owner, platform):
    exams = [exam(pk) for pk in (1, 2, 3, 4)]
    questions = [question(1, 1, 8000, 10000), question(1, 2, 7999, 10000), question(1, 3, 5999, 10000)]
    questions.sort(key=lambda row: (row["exam_id"], row["id"]))
    keep(platform, NOV, exams=exams, questions=questions)
    rows = read(owner, platform)["exams"]["rows"]
    assert [(row["exam"], row["difficulty"]) for row in rows] == [
        (3, "hard"),
        (2, "medium"),
        (1, "easy"),
        (4, None),
    ]


def test_the_same_number_at_two_clients_is_two_exams(owner, platform):
    other = Platform()
    other.trust()
    keep(platform, NOV, exams=[exam(1)])
    keep(other, NOV, exams=[exam(1)])
    assert read(owner, platform, other)["exams"]["count"] == 2


# --- states ----------------------------------------------------------------------------------------------------------


def course(pk, *reached) -> dict:
    lectures = [{"id": i, "opened": 200, "completed": None, "reached": n} for i, n in enumerate(reached, start=1)]
    return {"id": pk, "title": None, "lectures": lectures}


def test_the_newest_state_of_each_client_and_never_two_added(owner, platform):
    old = {**ACTIVITY, "active_30d": 180}
    keep(platform, NOV, state=state(activity=old))
    keep(platform, NOV + timedelta(days=2), state=state())
    keep(platform, NOV + timedelta(days=3))  # a day without a state
    found = read(owner, platform)["paying"]
    assert found == {"paid_30d": share(4000, 200), "with_paid_access": share(6000, 200)}


def test_where_students_stop(owner, platform):
    keep(platform, NOV, state=state(courses=[course(1, 200, 100), course(2, 100, 50, 20), course(3, 200, HIDDEN)]))
    assert read(owner, platform)["lectures"] == [
        {"lecture": 1, "courses": 3, **share(10000, 500)},
        {"lecture": 2, "courses": 3, **share(5000, 300, 1)},  # 150 of the 300 of the two courses that give it
        {"lecture": 3, "courses": 1, **share(2000, 100)},
    ]


def test_a_running_month_of_a_cohort_is_not_given(owner, platform):
    rows = [
        {"month": "2026-08", "joined": 100, "active": [60, 50, 40]},
        {"month": "2026-10", "joined": SMALL, "active": [SMALL]},
    ]
    keep(platform, date(2026, 11, 29), state=state(cohorts=rows))
    first, small = read(owner, platform)["cohorts"]
    assert [row["months"] for row in first["after"]] == [1, 2]
    assert first["after"][1] == {"months": 2, **share(5000, 100)}
    assert small == {"month": "2026-10", "joined": total(None, 1), "after": []}
    keep(platform, END, state=state(cohorts=rows))  # the month's last day: November has ended
    first, _small = read(owner, platform)["cohorts"]
    assert first["after"][2] == {"months": 3, **share(4000, 100)}


def test_the_weeks_say_how_many_clients_they_have(owner, platform):
    keep(platform, END, state=state())
    keep(platform, END - timedelta(days=7), state=state(activity=dict.fromkeys(ACTIVITY, SMALL)))
    weeks = read(owner, platform)["weeks"]
    assert len(weeks) == 8 and weeks[-1]["to"] == "2026-11-30"
    assert (weeks[-1]["measured"], weeks[-1]["paid_30d"]) == (1, total(100))
    assert (weeks[-2]["measured"], weeks[-2]["paid_30d"]) == (1, total(None, 1))
    assert (weeks[-3]["measured"], weeks[-3]["paid_30d"]) == (0, None)


# --- hours and devices -----------------------------------------------------------------------------------------------


def hours(**at) -> list:
    row = [0] * 24
    for hour, number in at.items():
        row[int(hour[1:])] = number
    return row


def cell(found, weekday: int, hour: int) -> tuple:
    (row,) = [row for row in found["hours"] if (row["weekday"], row["hour"]) == (weekday, hour)]
    return row["value"], row["withheld"]


def test_an_hour_is_the_average_of_the_same_weekdays(owner, platform):
    other = Platform()
    other.trust()
    keep(platform, NOV, hours=hours(h20=100, h8=SMALL, h9=10))
    keep(platform, NOV + timedelta(days=7), hours=hours(h20=50, h2=None))
    keep(other, NOV, hours=hours(h20=30, h2=40))
    found = read(owner, platform, other)
    sunday = 7
    assert cell(found, sunday, 20) == (105, 0)  # 75 and 30
    assert cell(found, sunday, 3) == (0, 0)
    assert cell(found, sunday, 8) == (None, 1)
    assert cell(found, sunday, 9) == (None, 1)  # 10 on one Sunday of two is 5: under 10, so not given
    assert cell(found, sunday, 2) == (40, 0)  # the hour the clock skipped is no day of that client's
    assert {row["weekday"] for row in found["hours"]} == {sunday}


def test_devices(owner, platform):
    keep(platform, NOV, hours=hours(), devices={"phone": 300, "tablet": SMALL, "computer": 40, "unknown": 0})
    keep(
        platform,
        NOV + timedelta(days=1),
        hours=hours(),
        devices={"phone": 100, "tablet": 20, "computer": 0, "unknown": 0},
    )
    keep(platform, NOV + timedelta(days=2))  # the tracker was off
    assert read(owner, platform)["devices"] == {
        "phone": total(400),
        "tablet": total(20, 1),
        "computer": total(40),
        "unknown": total(0),
    }


def test_reading_takes_the_same_number_of_queries_for_more_days(owner, platform, django_assert_max_num_queries):
    for number in range(6):
        keep(platform, NOV + timedelta(days=number), state=state(), exams=[exam()])
    with django_assert_max_num_queries(24):
        read(owner, platform)
