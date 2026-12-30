"""The daily learning document, schema ``edtech-learning/1`` (docs/design/DATA_LAYER.md §13): one for each closed Cairo
day of a client's platform. Counts only: no name, no student id, no free text.

The envelope, the key and the signature are those of the monthly report (``finance.monthly_schema``,
``finance.report_signature``); the signed bytes are ``edtech-learning/1\\n`` + payload, so no other signed document can
pass as this one. :func:`parse` runs only on a payload whose signature was checked. It refuses the whole document with
one fixed code, never an echo.

**A number is one of five things** (§13.9): a count of 0, a count of 10 or more, ``null`` (not measured), ``"<10"``
(withheld: fewer than 10 students) or ``"hidden"`` (withheld too, as it would give one away: of any size). A count of 1
to 9 is refused (``small_count``), whatever it counts: fewer than 10 attempts are fewer than 10 students too. What the
panel cannot see is a count of 10 attempts made by 3 students: the server withholds that.

**The bytes are canonical** (§13.10): UTF-8, keys sorted, no spaces, whole numbers. So two documents say the same
exactly when their :func:`content_sha256` is the same.

The shared test vector is ``learning/schema/learning-v1.json``; the platform's sender tests against the same file."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from typing import Any
from zoneinfo import ZoneInfo

from finance.services import signed_channel

base = signed_channel.schema
Invalid = signed_channel.Invalid
SCHEMA = "edtech-learning/1"
TZ = "Africa/Cairo"
MAX_BYTES = 512 * 1024  # the payload
MAX_REVISION = 10**6
MAX_ID = 2**53 - 1  # the platform's own row numbers; exact in every JSON reader
MAX_COUNT = 10**9
MAX_SUM = 10**15
MAX_COURSES, MAX_LECTURES, MAX_EXAMS, MAX_QUESTIONS, MAX_COHORTS = 50, 100, 200, 500, 24
FULL = 10_000  # 100%, in hundredths of a percent
MINIMUM = 10  # students: below this no number about them is given
TINY = 2 * (MINIMUM - 1)  # up to here two groups under 10 can make up the whole
SMALL, HIDDEN = "<10", "hidden"
FIRST_DAY = date(2024, 1, 1)  # no platform is older, and a document that was kept is never deleted

KEYS = (
    "schema", "server", "client", "day", "revision", "generated_at", "tz", "measured_by", "truncated", "state",
    "counts", "rest",
)  # fmt: skip
TRUNCATED = ("courses", "exams", "lectures", "questions")
STATE_KEYS = ("activity", "courses", "cohorts", "speaking")
ACTIVITY_KEYS = ("active_30d", "with_paid_access", "active_with_paid_access", "paid_30d", "active_and_paid_30d")
COUNTS_KEYS = ("hours", "devices", "exams", "questions")
DEVICE_KEYS = ("phone", "tablet", "computer", "unknown")
EXAM_KEYS = ("id", "title", "attempts", "retakes", "ungraded", "with_pass_mark", "passed", "failed", "score_sum")
EXAM_COUNTS = ("attempts", "retakes", "ungraded", "with_pass_mark", "passed", "failed")
QUESTION_KEYS = ("id", "exam_id", "answered", "marks_earned", "marks_possible", "small_side")
BY_EXAM = ("exam_id", "id")  # one question of the library may be in several exams
REST_KEYS = ("exams", "questions", "withheld")
GROUP_KEYS = ("students", "exam_attempts", "score_sum")
SPEAKING_KEYS = ("with_recording", "without_recording", "by_score", "by_recordings")
SCORE_BANDS = ("0_20", "21_40", "41_60", "61_80", "81_100", "not_scored")
RECORDING_BANDS = ("1", "2_5", "6_20", "over_20")
_MONTH = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")


# --- the canonical form ----------------------------------------------------------------------------------------------


def canonical(data: Any) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def content_sha256(data: dict) -> str:
    """What a document says, whichever revision says it and whenever it was made."""
    said = {key: value for key, value in data.items() if key not in ("revision", "generated_at")}
    return hashlib.sha256(canonical(said)).hexdigest()


# --- numbers ---------------------------------------------------------------------------------------------------------


def _count(value: Any) -> int | str | None:
    """A count by the five rules of the module's note."""
    if value is None or (isinstance(value, str) and value in (SMALL, HIDDEN)):
        return value
    number = base._int(value, 0, MAX_COUNT)
    if 0 < number < MINIMUM:
        raise Invalid("small_count")
    return number


def _sum(value: Any) -> int | str | None:
    """A sum of marks or percentages: it may be any size, since the group it belongs to is checked by its count."""
    if value is None or (isinstance(value, str) and value in (SMALL, HIDDEN)):
        return value
    return base._int(value, 0, MAX_SUM)


def _known(*values) -> bool:
    return all(type(value) is int for value in values)


def _parts(total, parts: list) -> None:
    """Parts that add up to ``total``. What is withheld must stay unknown: two numbers at least, 10 students at least
    together, and the word for them may not tell more than the size of what is left (18 as two parts under 10 is 9 and
    9), so up to 9 for each withheld part all of them are ``hidden``."""
    if total is None and any(part is not None for part in parts):
        raise Invalid("not_measured")
    _group(total, parts)
    known = [part for part in parts if _known(part)]
    withheld = [part for part in parts if part is not None and not _known(part)]
    if total in (HIDDEN,) and len(known) == len(parts):
        raise Invalid("can_be_worked_out")
    if not _known(total):
        return
    left = total - sum(known)
    if left < 0 or (left and len(known) == len(parts)):
        raise Invalid("does_not_add_up")
    if None in parts or not withheld:
        return
    if len(withheld) == 1 or left < MINIMUM or (SMALL in withheld and left <= (MINIMUM - 1) * len(withheld)):
        raise Invalid("can_be_worked_out")
    if HIDDEN not in withheld and left > (MINIMUM - 1) * len(withheld):  # that many are not all under 10
        raise Invalid("does_not_add_up")


def _at_most(part, whole) -> None:
    if _known(part, whole) and part > whole:
        raise Invalid("does_not_add_up")


def _part(part, whole) -> None:
    """A part beside its whole: 138 of 140 says that 2 did not, so such a part is withheld (``hidden``). In a whole of
    up to 18 every part is under 10 or that near, and there only ``hidden`` is said: ``"<10"`` for some of them would
    give the others away (10 of 11)."""
    _at_most(part, whole)
    if _known(part, whole) and 0 < whole - part < MINIMUM:
        raise Invalid("can_be_worked_out")
    if part in (SMALL,) and _known(whole) and whole <= TINY:
        raise Invalid("can_be_worked_out")


def _group(count, others: list) -> None:
    """When the group itself is withheld, nothing else about it is given."""
    if count in (SMALL,) and any(_known(value) or value in (HIDDEN,) for value in others):
        raise Invalid("small_group")


# --- rows ------------------------------------------------------------------------------------------------------------


def _id(value: Any) -> int:
    return base._int(value, 1, MAX_ID)


def _title(value: Any) -> None:
    """Always null for now: whether a title may leave the client's server is not decided (§13.6, P1)."""
    if value is not None:
        raise Invalid("title_not_allowed")


def _rows(value: Any, cap: int, read, by: tuple[str, ...] = ("id",)) -> list[dict]:
    rows = [read(row) for row in base._list(value, cap)]
    ids = [tuple(row[key] for key in by) for row in rows]
    if ids != sorted(set(ids)):  # in order, each once: one content has one canonical form
        raise Invalid("bad_list")
    return rows


def _exam(raw: Any) -> dict:
    row = base._object(raw, EXAM_KEYS)
    _id(row["id"])
    _title(row["title"])
    for key in EXAM_COUNTS:
        _count(row[key])
    _sum(row["score_sum"])
    attempts = row["attempts"]
    if attempts in (0, None, HIDDEN):  # an exam nobody handed in is not listed
        raise Invalid("bad_list")
    _group(attempts, [row[key] for key in EXAM_KEYS if key not in ("id", "title", "attempts")])
    for key in ("retakes", "ungraded", "with_pass_mark"):
        _part(row[key], attempts)
    _parts(row["with_pass_mark"], [row["passed"], row["failed"]])
    if _known(attempts) and row["with_pass_mark"] in (HIDDEN,):
        # Passed, failed and "had no pass mark" add up to the attempts, and the third is what is withheld.
        _parts(attempts, [row["passed"], row["failed"], HIDDEN])
        if attempts <= TINY and _known(row["passed"]) | _known(row["failed"]):  # it may itself be fewer than 10
            raise Invalid("small_group")
    if _known(attempts, row["score_sum"]):
        ungraded = row["ungraded"]
        if ungraded in (HIDDEN,):  # so near all of them that 1 to 9 are graded
            graded = MINIMUM - 1
        elif ungraded in (SMALL,):
            graded = attempts - 1
        else:
            graded = attempts - (ungraded or 0)
        if 0 < graded < MINIMUM:
            raise Invalid("small_group")
        _at_most(row["score_sum"], graded * FULL)
    return row


def _question(raw: Any) -> dict:
    row = base._object(raw, QUESTION_KEYS)
    _id(row["id"])
    _id(row["exam_id"])
    answered = _count(row["answered"])
    earned, possible, side = _sum(row["marks_earned"]), _sum(row["marks_possible"]), row["small_side"]
    if answered in (0, None, HIDDEN):
        raise Invalid("bad_list")
    if side is not None and (not isinstance(side, str) or side not in ("earned", "lost")):
        raise Invalid("unknown_value")
    _group(answered, [earned, possible])
    if side is not None and _known(earned):  # nearly everybody earned something, or nearly nobody: §13.9
        raise Invalid("can_be_worked_out")
    _at_most(earned, possible)
    return row


def _lecture(raw: Any) -> dict:
    row = base._object(raw, ("id", "opened", "completed", "reached"))
    _id(row["id"])
    for key in ("opened", "completed", "reached"):
        _count(row[key])
    _part(row["completed"], row["opened"])
    _part(row["reached"], row["opened"])
    return row


def _course(raw: Any) -> dict:
    row = base._object(raw, ("id", "title", "lectures"))
    _id(row["id"])
    _title(row["title"])
    lectures = [_lecture(lecture) for lecture in base._list(row["lectures"], MAX_LECTURES)]
    for lecture in lectures:  # ``reached`` is a part of those who opened lecture 1, not only of its own ``opened``
        _part(lecture["reached"], lectures[0]["opened"])
    ids = [lecture["id"] for lecture in lectures]
    if len(ids) != len(set(ids)):  # in the course's own order, so not sorted
        raise Invalid("bad_list")
    return row


# --- the state at the end of the day ---------------------------------------------------------------------------------


def _month(value: Any) -> int:
    if not isinstance(value, str) or not _MONTH.fullmatch(value) or value.startswith("0000"):
        raise Invalid("bad_time")
    return int(value[:4]) * 12 + int(value[5:]) - 1


def _cohorts(value: Any, day: date) -> None:
    """``active``: one number for each calendar month after the month of joining, the running one last."""
    now = day.year * 12 + day.month - 1
    months = []
    for raw in base._list(value, MAX_COHORTS):
        row = base._object(raw, ("month", "joined", "active"))
        month, joined = _month(row["month"]), _count(row["joined"])
        if month > now:
            raise Invalid("bad_time")
        active = [_count(number) for number in base._list(row["active"], now - month)]
        if len(active) != now - month:
            raise Invalid("bad_list")
        _group(joined, active)
        for number in active:
            _part(number, joined)
        months.append(month)
    if months != sorted(set(months)):
        raise Invalid("bad_list")


def _speaking(value: Any) -> None:
    if value is None:  # the module is off
        return
    data = base._object(value, SPEAKING_KEYS)
    for name in ("with_recording", "without_recording"):
        group = base._object(data[name], GROUP_KEYS)
        students, attempts, score = _count(group["students"]), _count(group["exam_attempts"]), _sum(group["score_sum"])
        _group(students, [attempts, score])
        _group(attempts, [score])
        if _known(attempts, score):
            _at_most(score, attempts * FULL)
    total = data["with_recording"]["students"]
    for name, bands in (("by_score", SCORE_BANDS), ("by_recordings", RECORDING_BANDS)):
        row = base._object(data[name], bands)
        parts = [_count(row[band]) for band in bands]
        _parts(total, parts)


def _state(value: Any, day: date) -> None:
    if value is None:  # a later revision, or a day filled in from the past (§13.2)
        return
    data = base._object(value, STATE_KEYS)
    activity = base._object(data["activity"], ACTIVITY_KEYS)
    for key in ACTIVITY_KEYS:
        _count(activity[key])
    for part, wholes in (
        ("active_with_paid_access", ("active_30d", "with_paid_access")),
        ("active_and_paid_30d", ("active_30d", "paid_30d")),
    ):
        for whole in wholes:
            _part(activity[part], activity[whole])
    _rows(data["courses"], MAX_COURSES, _course)
    _cohorts(data["cohorts"], day)
    _speaking(data["speaking"])


# --- the counts of the day, and the month's rest ---------------------------------------------------------------------


def _counts(value: Any, tracker: str) -> None:
    data = base._object(value, COUNTS_KEYS)
    hours, devices = data["hours"], data["devices"]
    if (hours is None) != (tracker == "off") or (devices is None) != (tracker == "off"):
        raise Invalid("not_measured")
    if hours is not None:
        if len(base._list(hours, 24)) != 24:
            raise Invalid("bad_list")
        for number in hours:
            _count(number)
        for number in base._object(devices, DEVICE_KEYS).values():
            _count(number)
    _rows(data["exams"], MAX_EXAMS, _exam)
    _rows(data["questions"], MAX_QUESTIONS, _question, BY_EXAM)


def _rest(value: Any, day: date) -> None:
    """The month's withheld days added up, with its last day only: any other day would show each small day as the
    difference of two totals (§13.9)."""
    last = day == base.period_last_day(day.replace(day=1))
    if (value is None) == last:
        raise Invalid("bad_rest")
    if value is None:
        return
    data = base._object(value, REST_KEYS)
    if type(data["withheld"]) is not bool:
        raise Invalid("bad_shape")
    exams = _rows(data["exams"], MAX_EXAMS, _exam)
    questions = _rows(data["questions"], MAX_QUESTIONS, _question, BY_EXAM)
    if any(row["attempts"] in (SMALL,) for row in exams) or any(row["answered"] in (SMALL,) for row in questions):
        raise Invalid("bad_rest")  # still under 10 students: left out, and ``withheld`` says so


# --- the document ----------------------------------------------------------------------------------------------------


def parse(payload: bytes) -> dict:
    """The verified payload as it came, with ``day`` as a date and ``generated_at`` as a time, plus ``content_sha256``;
    or ``Invalid`` with a fixed code."""
    if len(payload) > MAX_BYTES:
        raise Invalid("too_large")
    data = base._object(base._load(payload), KEYS)
    if data["schema"] != SCHEMA:
        raise Invalid("bad_schema")
    base._text(data["server"], base._UUID)
    if len(base._text(data["client"], base._SLUG)) > 64:
        raise Invalid("bad_text")
    if data["tz"] != TZ:
        raise Invalid("bad_text")
    base._int(data["revision"], 1, MAX_REVISION)
    generated_at, day = base.stamp(data["generated_at"]), _day(data["day"])
    if generated_at.astimezone(ZoneInfo(TZ)).date() <= day:
        raise Invalid("day_not_closed")
    if day < FIRST_DAY:
        raise Invalid("day_too_old")
    measured = base._object(data["measured_by"], ("tracker", "watch"))
    if measured["tracker"] not in ("on", "off") or measured["watch"] not in ("beats", "events", "none"):
        raise Invalid("unknown_value")
    truncated = base._list(data["truncated"], len(TRUNCATED))
    if any(not isinstance(name, str) or name not in TRUNCATED for name in truncated):
        raise Invalid("unknown_value")
    if truncated != sorted(set(truncated)):
        raise Invalid("bad_list")
    _state(data["state"], day)
    _counts(data["counts"], measured["tracker"])
    _rest(data["rest"], day)
    if canonical(data) != payload:
        raise Invalid("not_canonical")
    return {**data, "day": day, "generated_at": generated_at, "content_sha256": content_sha256(data)}


def _day(value: Any) -> date:
    if not isinstance(value, str) or not base._DAY.fullmatch(value):
        raise Invalid("bad_time")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise Invalid("bad_time") from None
