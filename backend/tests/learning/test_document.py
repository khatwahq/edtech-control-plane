"""The daily learning document ``edtech-learning/1`` (docs/design/DATA_LAYER.md §13): the shared signed vector, the
small-number rules, and that anything else is refused whole. Every number is made up."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from finance import monthly_schema, report_signature
from learning import document

VECTOR = json.loads((Path(__file__).parents[2] / "learning/schema/learning-v1.json").read_text())
PAYLOAD = VECTOR["payload"].encode()
PUBLIC = bytes.fromhex(VECTOR["public_hex"])
SIG = report_signature.b64url_decode(VECTOR["sig"])
SMALL, HIDDEN = document.SMALL, document.HIDDEN
DROP = object()


def changed(path: str, value) -> bytes:
    """The vector's payload with one value replaced (or dropped), in the canonical form."""
    data = json.loads(PAYLOAD)
    *parents, last = path.split(".")
    place = data
    for part in parents:
        place = place[int(part) if isinstance(place, list) else part]
    last = int(last) if isinstance(place, list) else last
    if value is DROP:
        del place[last]
    else:
        place[last] = value
    return document.canonical(data)


def refused(payload: bytes) -> str:
    with pytest.raises(document.Invalid) as caught:
        document.parse(payload)
    return caught.value.code


# --- the vector ------------------------------------------------------------------------------------------------------


def test_the_vector_verifies_and_parses():
    assert report_signature.fingerprint(PUBLIC) in report_signature.TEST_FINGERPRINTS  # refused from any server
    assert VECTOR["signed_prefix"].encode() in (report_signature.LEARNING_PREFIX,)
    assert report_signature.verify(PUBLIC, SIG, PAYLOAD, report_signature.LEARNING_PREFIX)
    assert hashlib.sha256(PAYLOAD).hexdigest() in (VECTOR["payload_sha256"],)
    envelope = monthly_schema.parse_envelope(json.dumps(VECTOR["envelope"]).encode())
    assert envelope["payload"] in (PAYLOAD,)
    got = document.parse(PAYLOAD)
    assert (str(got["day"]), got["revision"]) == ("2026-11-30", 1)
    assert got["content_sha256"] in (VECTOR["content_sha256"],)


@pytest.mark.parametrize(
    "prefix", [report_signature.PREFIX, report_signature.SALES_PREFIX, report_signature.SALES_TOTALS_PREFIX]
)
def test_its_signature_is_valid_for_nothing_else(prefix):
    assert not report_signature.verify(PUBLIC, SIG, PAYLOAD, prefix)


def test_the_content_is_the_same_in_another_revision_and_not_with_another_number():
    same = document.parse(changed("revision", 2))["content_sha256"]
    later = document.parse(changed("generated_at", "2026-12-02T00:20:00Z"))["content_sha256"]
    other = document.parse(changed("counts.devices.phone", 311))["content_sha256"]
    assert {same, later} == {VECTOR["content_sha256"]} and other != VECTOR["content_sha256"]


def test_one_question_may_be_in_two_exams():
    rows = [(row["exam_id"], row["id"]) for row in document.parse(PAYLOAD)["counts"]["questions"]]
    assert (7, 70) in rows and (8, 70) in rows


# --- small numbers ---------------------------------------------------------------------------------------------------

COUNT_PATHS = [
    "state.activity.active_30d", "state.courses.0.lectures.0.opened", "state.cohorts.0.joined",
    "state.cohorts.0.active.0", "state.speaking.with_recording.students", "state.speaking.by_score.0_20",
    "counts.hours.7", "counts.devices.phone", "counts.exams.0.attempts", "counts.exams.0.retakes",
    "counts.exams.0.passed", "counts.questions.0.answered", "rest.exams.0.attempts",
]  # fmt: skip


@pytest.mark.parametrize("path", COUNT_PATHS)
@pytest.mark.parametrize("number", [1, 9])
def test_a_count_under_ten_is_never_taken(path, number):
    assert refused(changed(path, number)) == "small_count"


@pytest.mark.parametrize("path", COUNT_PATHS)
@pytest.mark.parametrize("value", [True, 12.0, "12", "<11", [], {}])
def test_a_number_is_a_whole_number_or_one_of_the_words(path, value):
    assert refused(changed(path, value)) == "bad_number"


@pytest.mark.parametrize(
    ("path", "value", "code"),
    [
        # one withheld part, and the others give it away
        ("counts.exams.1.passed", 20, "can_be_worked_out"),
        ("state.speaking.by_score.41_60", 12, "can_be_worked_out"),
        ("state.speaking.by_recordings.1", SMALL, "can_be_worked_out"),
        ("counts.questions.1.marks_earned", 23_900, "can_be_worked_out"),
        # a part so near its whole that the rest is under ten
        ("state.activity.active_30d", 151, "can_be_worked_out"),
        ("state.activity.active_and_paid_30d", 55, "can_be_worked_out"),
        ("state.courses.0.lectures.0.completed", 191, "can_be_worked_out"),
        ("state.courses.0.lectures.1.reached", 138, "can_be_worked_out"),
        ("state.cohorts.0.active.0", 79, "can_be_worked_out"),
        ("counts.exams.0.retakes", 111, "can_be_worked_out"),
        ("counts.exams.0.ungraded", 119, "can_be_worked_out"),
        ("rest.exams.0.with_pass_mark", 30, "can_be_worked_out"),
        # the group is withheld, so nothing about it is given
        ("counts.exams.2.score_sum", 50_000, "small_group"),
        ("counts.exams.2.retakes", HIDDEN, "small_group"),
        ("counts.questions.3.marks_possible", 100, "small_group"),
        ("state.cohorts.1.active.0", 12, "small_group"),
        ("state.speaking.without_recording.students", SMALL, "small_group"),
        # the month's rest is only what became big enough
        ("rest.exams.0.attempts", SMALL, "small_group"),
    ],
)
def test_a_withheld_number_cannot_be_worked_out(path, value, code):
    assert refused(changed(path, value)) in (code,)


def test_a_rest_still_under_ten_is_left_out_and_not_listed():
    withheld = json.loads(PAYLOAD)["counts"]["exams"][2]
    assert refused(changed("rest.exams", [withheld])) == "bad_rest"
    assert document.parse(changed("rest.exams", []))["rest"]["withheld"] is True


# --- numbers that contradict each other ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("state.activity.active_with_paid_access", 200),
        ("state.activity.active_and_paid_30d", 70),
        ("state.courses.0.lectures.0.completed", 201),
        ("state.courses.0.lectures.1.reached", 141),
        ("state.cohorts.0.active.0", 81),
        ("state.speaking.by_recordings.over_20", 11),
        ("state.speaking.with_recording.score_sum", 900_001),
        ("counts.exams.0.passed", 97),
        ("counts.exams.0.with_pass_mark", 121),
        ("counts.exams.0.score_sum", 1_200_001),
        ("counts.exams.1.score_sum", 280_001),  # 12 of the 40 wait for a teacher
        ("counts.questions.0.marks_earned", 11_801),
    ],
)
def test_numbers_that_do_not_add_up(path, value):
    assert refused(changed(path, value)) == "does_not_add_up"


# --- shape -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "value", "code"),
    [
        ("schema", "edtech-learning/2", "bad_schema"),
        ("server", "example", "bad_text"),
        ("client", "Not a slug", "bad_text"),
        ("tz", "UTC", "bad_text"),
        ("revision", 0, "out_of_range"),
        ("day", "2026-11-31", "bad_time"),
        ("day", None, "bad_time"),
        ("generated_at", "2026-11-30T21:59:59Z", "day_not_closed"),  # 23:59:59 in Cairo
        ("measured_by.tracker", "off", "not_measured"),
        ("measured_by.watch", ["beats"], "unknown_value"),
        ("counts.hours", None, "not_measured"),
        ("counts.devices", None, "not_measured"),
        ("counts.hours", [0] * 23, "bad_list"),
        ("truncated", ["lectures", "courses"], "bad_list"),
        ("truncated", ["students"], "unknown_value"),
        ("counts.exams.0.title", "Unit 1", "title_not_allowed"),
        ("state.courses.0.title", "Course", "title_not_allowed"),
        ("counts.exams.0.id", 8, "bad_list"),
        ("counts.questions.2.exam_id", 7, "bad_list"),  # the same question twice in one exam
        ("counts.exams.0.id", 0, "out_of_range"),
        ("counts.exams.0.attempts", 0, "bad_list"),
        ("counts.questions.0.answered", None, "bad_list"),
        ("counts.questions.1.small_side", "both", "unknown_value"),
        ("state.courses.0.lectures.0.id", 30, "bad_list"),
        ("state.cohorts.0.month", "2026-13", "bad_time"),
        ("state.cohorts.2.month", "2026-12", "bad_time"),
        ("state.cohorts.0.active", [61], "bad_list"),
        ("state.cohorts.0.month", "2026-10", "bad_list"),
        ("rest", None, "bad_rest"),
        ("rest.withheld", 1, "bad_shape"),
        ("day", "2026-11-29", "bad_rest"),
    ],
)
def test_one_wrong_value_refuses_the_whole_document(path, value, code):
    assert refused(changed(path, value)) in (code,)


def paths(data, prefix="") -> list[str]:
    items = data.items() if isinstance(data, dict) else enumerate(data) if isinstance(data, list) else ()
    out = []
    for key, value in items:
        out.append(f"{prefix}{key}")
        out += paths(value, f"{prefix}{key}.")
    return out


def test_every_field_is_required_and_no_other_is_taken():
    data = json.loads(PAYLOAD)
    for path in paths(data):
        if not path.rsplit(".", 1)[-1].isdigit() or ".by_recordings." in path:  # a field, not a place in a list
            assert refused(changed(path, DROP)) == "missing_field", path
    for path in ["", *[path + "." for path in paths(data)]]:
        place = data
        for part in path.split(".")[:-1]:
            place = place[int(part) if isinstance(place, list) else part]
        if isinstance(place, dict):
            assert refused(changed(path + "student_name", "x")) == "unknown_field", path


@pytest.mark.parametrize("junk", [None, True, -1, 1.5, "x", [], {}, [[]], {"a": 1}])
def test_nothing_but_a_fixed_code_comes_out_of_junk(junk):
    """Whatever stands in any place, the answer is a document or a fixed code: never another error."""
    for path in paths(json.loads(PAYLOAD)):
        try:
            document.parse(changed(path, copy.deepcopy(junk)))
        except document.Invalid as exc:
            assert exc.code.replace("_", "").isalpha()


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        (b"", "not_json"),
        (b"[]", "bad_shape"),
        (PAYLOAD + b"\n", "not_canonical"),
        (json.dumps(json.loads(PAYLOAD)).encode(), "not_canonical"),
        (PAYLOAD.replace(b'"revision":1', b'"revision":1,"revision":1'), "duplicate_key"),
        (b" " * (document.MAX_BYTES + 1), "too_large"),
    ],
)
def test_the_bytes_have_one_form(payload, code):
    assert refused(payload) in (code,)


def test_a_later_revision_and_an_old_day_have_no_state():
    assert document.parse(changed("state", None))["state"] is None


def test_a_client_without_the_tracker_and_without_speaking():
    data = json.loads(PAYLOAD)
    data["measured_by"] = {"tracker": "off", "watch": "none"}
    data["counts"]["hours"] = data["counts"]["devices"] = data["state"]["speaking"] = None
    got = document.parse(document.canonical(data))
    assert got["counts"]["hours"] is None and got["state"]["speaking"] is None


def test_every_cap_reached_still_fits():
    """§13.7: the biggest document the schema allows stays under the limit."""
    big = 10**6
    of_lecture = {"opened": big, "completed": big, "reached": big}
    data = json.loads(PAYLOAD)
    lectures = [{"id": 10**7 + n, **of_lecture} for n in range(document.MAX_LECTURES)]
    data["state"]["courses"] = [
        {"id": 10**7 + n, "title": None, "lectures": lectures} for n in range(document.MAX_COURSES)
    ]
    exam, question = data["counts"]["exams"][0], data["counts"]["questions"][0]
    data["counts"]["exams"] = [{**exam, "id": 10**7 + n} for n in range(document.MAX_EXAMS)]
    data["counts"]["questions"] = [{**question, "id": 10**7 + n} for n in range(document.MAX_QUESTIONS)]
    data["rest"] = {"exams": data["counts"]["exams"], "questions": data["counts"]["questions"], "withheld": True}
    payload = document.canonical(data)
    assert len(payload) < document.MAX_BYTES
    assert document.parse(payload)["revision"] == 1


def exam(**changes) -> bytes:
    """The vector's first exam with several values replaced."""
    data = json.loads(PAYLOAD)
    data["counts"]["exams"][0].update(changes)
    return document.canonical(data)


WITHHELD = {"with_pass_mark": HIDDEN, "passed": HIDDEN, "failed": HIDDEN, "ungraded": 0, "retakes": 0}


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        # a withheld total whose parts add up to it (QA on #432)
        ({"passed": 100, "failed": 38}, "can_be_worked_out"),
        ({"passed": 138, "failed": 0}, "can_be_worked_out"),
        # 135 of 140 passed: 5 did not, whatever the total is
        ({"passed": 135}, "can_be_worked_out"),
        ({"failed": 131}, "can_be_worked_out"),
        # a total too small to say anything beside parts that do
        ({"with_pass_mark": SMALL, "passed": 20, "failed": SMALL}, "small_group"),
        ({"with_pass_mark": SMALL, "passed": SMALL, "failed": 0}, "small_group"),
        ({"with_pass_mark": None, "passed": 20, "failed": None}, "not_measured"),
        # the scores of the one to nine that are graded
        ({"ungraded": HIDDEN, "score_sum": 15000}, "small_group"),
        ({"attempts": 11, "ungraded": HIDDEN, "score_sum": 15000}, "small_group"),
        # the word tells the number (QA on #432): 11 as "<10" and "at least 10" is 1 and 10, 18 as two "<10" is 9 and 9
        ({"with_pass_mark": 11, "passed": SMALL, "failed": HIDDEN}, "can_be_worked_out"),
        ({"with_pass_mark": 18, "passed": SMALL, "failed": SMALL}, "can_be_worked_out"),
        ({"attempts": 11, "with_pass_mark": SMALL, "passed": SMALL, "failed": SMALL}, "can_be_worked_out"),
        ({"attempts": 18, "retakes": SMALL}, "can_be_worked_out"),
        # 122 passed and 18 are left: "<10" failed and up to 9 without a pass mark is 9 and 9
        ({"passed": 122, "failed": SMALL}, "can_be_worked_out"),
        # 19 attempts are not two groups under 10 (QA on #435)
        ({"with_pass_mark": 19, "passed": SMALL, "failed": SMALL}, "does_not_add_up"),
        # nobody passed, said of what may be fewer than 10
        ({"attempts": 15, "passed": 0}, "small_group"),
        ({"ungraded": 140, "score_sum": 15000}, "does_not_add_up"),
    ],
)
def test_a_withheld_total_is_not_given_away(changes, why):
    assert refused(exam(**{"attempts": 140, "score_sum": 900000, **WITHHELD, **changes})) == why


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"passed": 100},  # 40 did not pass or had no pass mark: neither number follows
        {"ungraded": HIDDEN, "score_sum": HIDDEN},
        {"ungraded": SMALL},
        {"passed": 122},
        {"with_pass_mark": 18},
        {"with_pass_mark": 19, "passed": SMALL},
        {"attempts": 11, "ungraded": HIDDEN, "score_sum": HIDDEN, "retakes": HIDDEN},
        {"with_pass_mark": SMALL, "passed": SMALL, "failed": SMALL},
        {"with_pass_mark": None, "passed": None, "failed": None},
    ],
)
def test_what_a_server_sends_instead(changes):
    document.parse(exam(**{"attempts": 140, "score_sum": 900000, **WITHHELD, **changes}))


@pytest.mark.parametrize("bands", ["by_score", "by_recordings"])
def test_a_withheld_number_of_students_and_its_bands(bands):
    data = json.loads(PAYLOAD)
    speaking = data["state"]["speaking"]
    speaking["with_recording"]["students"] = HIDDEN
    other = "by_recordings" if bands == "by_score" else "by_score"
    speaking[other] = dict.fromkeys(speaking[other], HIDDEN)
    speaking[bands] = dict.fromkeys(speaking[bands], 20)
    assert refused(document.canonical(data)) == "can_be_worked_out"
    speaking[bands][next(iter(speaking[bands]))] = HIDDEN
    document.parse(document.canonical(data))


def said(total: int, passed: int) -> tuple:
    """What a server says of ``total`` attempts with a pass mark, by the rules of §13.9."""
    failed = total - passed
    if 0 in (passed, failed) or min(passed, failed) >= document.MINIMUM:
        return passed, failed
    if total <= document.TINY:
        return HIDDEN, HIDDEN
    return tuple(SMALL if side < document.MINIMUM else HIDDEN for side in (passed, failed))


@pytest.mark.parametrize("total", range(10, 41))
def test_nobody_can_work_out_a_small_side(total):
    """Every split of a total: the panel takes what the server says, and at least two splits stand behind each answer
    that withholds something."""
    answers: dict[tuple, int] = {}
    for passed in range(total + 1):
        answer = said(total, passed)
        answers[answer] = answers.get(answer, 0) + 1
        sides = {"with_pass_mark": total, "passed": answer[0], "failed": answer[1]}
        document.parse(exam(**{**WITHHELD, "attempts": 140, "score_sum": 900000, **sides}))
    assert all(count > 1 for answer, count in answers.items() if HIDDEN in answer)


def course(*lectures) -> bytes:
    """The vector with one course of ``(opened, reached)`` lectures."""
    data = json.loads(PAYLOAD)
    rows = [{"id": i, "opened": o, "completed": None, "reached": r} for i, (o, r) in enumerate(lectures, start=1)]
    data["state"]["courses"] = [{"id": 1, "title": None, "lectures": rows}]
    return document.canonical(data)


def test_reached_is_a_part_of_those_who_opened_lecture_one():
    """138 of the 140 who started is 2 who stopped, however many opened the later lecture itself (QA on #439)."""
    assert refused(course((140, 140), (300, 138))) == "can_be_worked_out"
    assert refused(course((140, 140), (300, 141))) == "does_not_add_up"
    assert refused(course((18, 18), (300, SMALL))) == "can_be_worked_out"
    document.parse(course((140, 140), (300, HIDDEN), (300, 130), (300, 140)))


@pytest.mark.parametrize("day", ["0001-01-31", "1999-01-31", "2023-12-31"])
def test_a_day_before_any_platform(day):
    assert refused(changed("day", day)) == "day_too_old"
