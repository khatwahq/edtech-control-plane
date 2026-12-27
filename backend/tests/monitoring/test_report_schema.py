"""The report schema (edtech-report/1 to /4): the shared test vectors parse, and each kind of deviation refuses the
whole report with its one code. No database."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from monitoring import report_schema as schema
from monitoring.models import FLAG_COLUMNS, NUMBER_COLUMNS

SCHEMA_DIR = Path(__file__).parents[2] / "monitoring/schema"
VECTOR = json.loads((SCHEMA_DIR / "report-v1.json").read_text())
VECTOR_V2 = json.loads((SCHEMA_DIR / "report-v2.json").read_text())
VECTOR_V3 = json.loads((SCHEMA_DIR / "report-v3.json").read_text())
VECTOR_V4 = json.loads((SCHEMA_DIR / "report-v4.json").read_text())
BACKUP_KEYS = ("backup_role_dedicated", "backup_session_s", "backup_overdue")


def body(change=None, vector=None) -> bytes:
    data = copy.deepcopy(VECTOR if vector is None else vector)
    if change:
        change(data)
    return json.dumps(data).encode()


def refusal_of(change, vector=None) -> str:
    with pytest.raises(schema.ReportInvalid) as caught:
        schema.parse(body(change, vector))
    return caught.value.code


def test_the_vector_parses_into_every_column():
    report = schema.parse(body())
    values = schema.columns(report)
    assert set(values) == set(NUMBER_COLUMNS) | set(FLAG_COLUMNS)
    assert values["cpu_pct"] == 12.5 and values["db_connected"] is True
    detail = schema.detail(report)
    assert "business" not in detail and "routes" not in json.dumps(detail)


def _set(path, value):
    def change(data):
        node = data
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value

    return change


def _drop(path):
    def change(data):
        node = data
        for key in path[:-1]:
            node = node[key]
        del node[path[-1]]

    return change


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (_set(["schema"], "edtech-report/5"), "schema_version"),
        (_set(["schema"], ["edtech-report/1"]), "schema_version"),
        (_set(["security", "public_ports"], None), "bad_list"),  # /1 has no unknown ports
        (_set(["database", "backup_overdue"], False), "bad_shape"),  # a /2 key in a /1 report
        (_drop(["host"]), "bad_shape"),
        (_set(["host", "extra"], 1), "bad_shape"),
        (_set(["host", "cpu_pct"], "12"), "bad_number"),
        (_set(["host", "cpu_pct"], True), "bad_number"),
        (_set(["host", "cpu_pct"], 101), "out_of_range"),
        (_set(["seq"], 1.5), "bad_number"),
        (_set(["age_s"], 86401), "out_of_range"),
        (_set(["host", "reboot_required"], "no"), "bad_flag"),
        (_set(["backups"], [{**VECTOR["backups"][0], "kind": "weekly"}]), "bad_enum"),
        (_set(["app", "routes"], [{**VECTOR["app"]["routes"][0], "route": "GET /api/user name"}]), "bad_text"),
        (_set(["app", "routes"], [{**VECTOR["app"]["routes"][0], "route": "GET /api/x?token=1"}]), "bad_text"),
        (_set(["stream"], "short"), "bad_text"),
        (_set(["sent_at"], "2027-03-01 10:00:00"), "bad_time"),
        (_set(["sent_at"], "2027-03-01T10:00:00+02:00"), "bad_time"),
        (_set(["containers"], VECTOR["containers"] * 31), "bad_list"),
        (_set(["app", "routes"], {"not": "a list"}), "bad_list"),
    ],
)
def test_each_deviation_refuses_the_whole_report_with_one_code(change, expected):
    assert refusal_of(change) in (expected,)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (b"not json", "not_json"),
        (b"\xff\xfe", "not_json"),
        (b'{"schema": NaN}', "not_json"),
        (b"[]", "schema_version"),
        (b" " * (64 * 1024 + 1), "too_large"),
    ],
)
def test_raw_bodies_that_are_not_a_report(raw, expected):
    with pytest.raises(schema.ReportInvalid) as caught:
        schema.parse(raw)
    assert caught.value.code in (expected,)


def test_business_values_may_be_null():
    report = schema.parse(body(_set(["business"], None)))
    assert report["business"] is None


# --- edtech-report/2 -------------------------------------------------------------------------------------------------


def test_the_v2_vector_parses_and_its_backup_values_reach_the_detail():
    report = schema.parse(body(vector=VECTOR_V2))
    assert report["schema"] == schema.SCHEMA_V2 == "edtech-report/2"
    detail = schema.detail(report)
    assert [detail[key] for key in BACKUP_KEYS] == [True, 1260, False]
    assert set(schema.columns(report)) == set(NUMBER_COLUMNS) | set(FLAG_COLUMNS)


def test_a_v1_report_is_still_accepted_and_reads_the_backup_values_as_null():
    report = schema.parse(body())
    assert report["schema"] == schema.SCHEMA_V1
    detail = schema.detail(report)
    assert [detail[key] for key in BACKUP_KEYS] == [None, None, None]
    assert detail["public_ports"] == [22, 80, 443]


def test_v2_accepts_null_ports_and_null_backup_values():
    def unknown(data):
        data["security"]["public_ports"] = None
        data["database"].update(dict.fromkeys(BACKUP_KEYS))

    detail = schema.detail(schema.parse(body(unknown, VECTOR_V2)))
    assert detail["public_ports"] is None
    assert [detail[key] for key in BACKUP_KEYS] == [None, None, None]


def test_v2_ports_may_be_empty_and_are_still_checked_when_a_list():
    assert schema.detail(schema.parse(body(_set(["security", "public_ports"], []), VECTOR_V2)))["public_ports"] == []
    assert refusal_of(_set(["security", "public_ports"], [0]), VECTOR_V2) in ("out_of_range",)
    assert refusal_of(_set(["security", "public_ports"], [None]), VECTOR_V2) in ("bad_number",)
    assert refusal_of(_set(["security", "public_ports"], list(range(1, 34))), VECTOR_V2) in ("bad_list",)


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (_set(["host", "extra"], 1), "bad_shape"),
        (_set(["database", "extra"], 1), "bad_shape"),
        (_set(["release", "ui"], None), "bad_shape"),  # a /3 key in a /2 report
        (_drop(["database", "backup_session_s"]), "bad_shape"),  # /2 requires its keys
        (_drop(["database", "backup_role_dedicated"]), "bad_shape"),
        (_set(["database", "backup_role_dedicated"], "yes"), "bad_flag"),
        (_set(["database", "backup_role_dedicated"], 1), "bad_flag"),
        (_set(["database", "backup_overdue"], 0), "bad_flag"),
        (_set(["database", "backup_session_s"], -1), "out_of_range"),
        (_set(["database", "backup_session_s"], 12.5), "bad_number"),
        (_set(["database", "backup_session_s"], "60"), "bad_number"),
        (_set(["database", "backup_session_s"], True), "bad_number"),
        (_set(["security", "public_ports"], "22"), "bad_list"),
        (_set(["security", "public_ports"], {}), "bad_list"),
    ],
)
def test_each_v2_deviation_refuses_the_whole_report(change, expected):
    assert refusal_of(change, VECTOR_V2) in (expected,)


@pytest.mark.parametrize("vector", [VECTOR, VECTOR_V2, VECTOR_V3, VECTOR_V4], ids=["v1", "v2", "v3", "v4"])
def test_the_shared_vectors_round_trip(vector):
    """Parsed, written back as JSON and parsed again: the same report (what the platform's agent checks)."""
    first = schema.parse(body(vector=vector))
    assert first == vector
    again = schema.parse(json.dumps(first, separators=(",", ":")).encode())
    assert again == first


def test_the_v2_vector_is_the_v1_vector_plus_its_three_keys():
    """The two shared files differ only in the version and the three database keys."""
    v2 = copy.deepcopy(VECTOR_V2)
    v2["schema"] = schema.SCHEMA_V1
    for key in BACKUP_KEYS:
        del v2["database"][key]
    assert v2 == VECTOR


# --- edtech-report/3 -------------------------------------------------------------------------------------------------


def test_the_v3_vector_parses_and_its_screen_flags_reach_the_detail():
    report = schema.parse(body(vector=VECTOR_V3))
    assert report["schema"] == schema.SCHEMA_V3 == "edtech-report/3"
    assert schema.screens(schema.detail(report)) == {"student_v2": True, "staff_v2": False}
    assert set(schema.columns(report)) == set(NUMBER_COLUMNS) | set(FLAG_COLUMNS)


def test_v3_accepts_null_screen_flags():
    assert schema.screens(schema.detail(schema.parse(body(_set(["release", "ui"], None), VECTOR_V3)))) is None


@pytest.mark.parametrize("vector", [VECTOR, VECTOR_V2], ids=["v1", "v2"])
def test_an_older_report_is_stored_as_before_and_reads_its_screen_flags_as_null(vector):
    detail = schema.detail(schema.parse(body(vector=vector)))
    assert detail["release"] == vector["release"] and "ui" not in detail["release"]
    assert schema.screens(detail) is None


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (_drop(["release", "ui"]), "bad_shape"),  # /3 requires its key
        (_set(["release", "ui"], {}), "bad_shape"),
        (_set(["release", "ui"], True), "bad_shape"),
        (_drop(["release", "ui", "staff_v2"]), "bad_shape"),
        (_set(["release", "ui", "other"], True), "bad_shape"),
        (_set(["release", "ui", "student_v2"], None), "bad_flag"),  # unknown is ``ui: null``, whole
        (_set(["release", "ui", "student_v2"], 1), "bad_flag"),
        (_set(["release", "ui", "staff_v2"], "true"), "bad_flag"),
        (_drop(["database", "backup_overdue"]), "bad_shape"),  # and /2's keys
        (_set(["schema"], "edtech-report/2"), "bad_shape"),
        (_set(["schema"], "edtech-report/1"), "bad_shape"),
    ],
)
def test_each_v3_deviation_refuses_the_whole_report(change, expected):
    assert refusal_of(change, VECTOR_V3) in (expected,)


def test_the_v3_vector_is_the_v2_vector_plus_the_screen_flags():
    v3 = copy.deepcopy(VECTOR_V3)
    v3["schema"] = schema.SCHEMA_V2
    del v3["release"]["ui"]
    assert v3 == VECTOR_V2


# --- edtech-report/4 -------------------------------------------------------------------------------------------------


def _b(*path):
    return ["business", *path]


def test_the_v4_vector_is_the_v3_vector_plus_the_detailed_counts():
    assert schema.parse(body(vector=VECTOR_V4))["schema"] == schema.SCHEMA == "edtech-report/4"
    v4 = copy.deepcopy(VECTOR_V4)
    v4["schema"] = schema.SCHEMA_V3
    for key in schema.BUSINESS_DETAIL:
        del v4["business"][key]
    assert v4 == VECTOR_V3


def test_every_new_value_may_be_null_and_no_detail_reaches_the_sample():
    def unknown(data):
        data["business"].update(dict.fromkeys(schema.BUSINESS_DETAIL))

    report = schema.parse(body(unknown, VECTOR_V4))
    assert "speaking" not in json.dumps(schema.detail(report))
    assert schema.parse(body(_set(_b("speaking", "score_avg_day"), None), VECTOR_V4))
    assert schema.parse(body(_set(["business"], None), VECTOR_V4))["business"] is None


ODD_TITLES = [f"a{odd}b" for odd in "\u061c\u00ad\u180e\ufff9\U000e0041"]


@pytest.mark.parametrize("title", ["Sample 101: A & B (2027)", "\u0643\u0648\u0631\u0633 1", "x" * 120])
def test_a_course_title_is_one_plain_line(title):
    assert schema.parse(body(_set(_b("courses", 0, "title"), title), VECTOR_V4))


@pytest.mark.parametrize(
    "title",
    ["", "x" * 121, "a\nb", "<b>", "a\u202eb", "a\u200bb", "a\x00", "a\ud800", "  \u00a0", "\u3164\u2800", *ODD_TITLES],
)
def test_any_other_title_is_refused(title):
    assert refusal_of(_set(_b("courses", 0, "title"), title), VECTOR_V4) in ("bad_text",)


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (_drop(_b("active_1d")), "bad_shape"),
        (_drop(_b("speaking", "attempts_day")), "bad_shape"),
        (_set(_b("speaking", "names"), []), "bad_shape"),
        (_set(_b("courses", 0, "teacher"), "x"), "bad_shape"),
        (_set(_b("paying_students"), 1.5), "bad_number"),
        (_set(_b("speaking", "score_avg_day"), 101), "out_of_range"),
        (_set(_b("courses", 0, "id"), None), "bad_number"),
        (_set(_b("orders_by", 0, "gateway"), "Pay Mob"), "bad_text"),
        (_set(_b("orders_by", 0, "status"), None), "bad_text"),
        (_set(_b("courses"), [{"id": 1, "title": None, "enrolled": 1}] * 21), "bad_list"),
        (_set(["schema"], "edtech-report/3"), "bad_shape"),  # a newer key in an older version
    ],
)
def test_each_v4_deviation_refuses_the_whole_report(change, expected):
    assert refusal_of(change, VECTOR_V4) in (expected,)


def test_the_largest_v4_report_fits_the_limit():
    """Full lists with the longest Arabic titles, beside full routes and errors, stay under the 64 KB."""
    title = "\u0643" * 120
    order = {"gateway": "g" * 64, "status": "s" * 64, "currency": "EGP", "count": 2**53, "amount": 1e12}

    def full(data):
        data["business"]["courses"] = [{"id": 2**53, "title": title, "enrolled": 2**53}] * 20
        data["business"]["orders_by"] = [order] * 60

    data = copy.deepcopy(VECTOR_V4)
    full(data)
    added = len(json.dumps(data["business"], ensure_ascii=False, separators=(",", ":")).encode())
    assert added < 24 * 1024


def test_orders_may_be_unknown_from_version_4_on():
    assert schema.parse(body(_set(_b("orders"), None), VECTOR_V4))
    assert refusal_of(_set(_b("orders"), None), VECTOR_V3) == "bad_list"
