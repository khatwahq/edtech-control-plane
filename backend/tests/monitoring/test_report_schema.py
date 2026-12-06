"""The report schema (edtech-report/1): the shared test vector parses, and each kind of deviation refuses the whole
report with its one code. No database."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from monitoring import report_schema as schema
from monitoring.models import FLAG_COLUMNS, NUMBER_COLUMNS

VECTOR = json.loads((Path(__file__).parents[2] / "monitoring/schema/report-v1.json").read_text())


def body(change=None) -> bytes:
    data = copy.deepcopy(VECTOR)
    if change:
        change(data)
    return json.dumps(data).encode()


def refusal_of(change) -> str:
    with pytest.raises(schema.ReportInvalid) as caught:
        schema.parse(body(change))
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
        (_set(["schema"], "edtech-report/2"), "schema_version"),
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
