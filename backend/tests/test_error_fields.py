"""``fields`` of a 400: a nested error has its own key, and no Python text ever reaches the browser."""

import pytest
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from core.exceptions import api_exception_handler


def fields(detail) -> dict:
    body = api_exception_handler(ValidationError(detail), {}).data
    assert (body["status"], body["code"], body["message"]) == (400, "invalid", "Some fields are invalid.")
    texts = [text for texts in body["fields"].values() for text in texts]
    assert all(type(text) is str and "{" not in text and "ErrorDetail" not in text for text in texts)
    return body["fields"]


def test_a_flat_error_is_as_before():
    given = {"name": ["Too long.", "Not allowed."], "plan": "Unknown."}
    assert fields(given) == {"name": ["Too long.", "Not allowed."], "plan": ["Unknown."]}


def test_a_nested_field_has_its_path_and_the_parent_all_messages():
    given = {"first_version": {"plan": ["Required."], "terms": {"rate": ["Too high."]}, "day": ["Required."]}}
    assert fields(given) == {
        "first_version": ["Required.", "Too high."],
        "first_version.plan": ["Required."],
        "first_version.terms": ["Too high."],
        "first_version.terms.rate": ["Too high."],
        "first_version.day": ["Required."],
    }


def test_a_nested_error_of_the_whole_object_is_the_parents():
    assert fields({"terms": {"non_field_errors": ["These do not fit."]}}) == {"terms": ["These do not fit."]}


class Row(serializers.Serializer):
    version = serializers.IntegerField()


class Form(serializers.Serializer):
    items = Row(many=True, allow_empty=False)
    people = serializers.ListField(child=serializers.UUIDField())


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (
            {"items": [{"version": 1}, {"version": "x"}, {}], "people": []},
            {
                "items": ["A valid integer is required.", "This field is required."],
                "items.1": ["A valid integer is required."],
                "items.1.version": ["A valid integer is required."],
                "items.2": ["This field is required."],
                "items.2.version": ["This field is required."],
            },
        ),
        ({"items": [], "people": []}, {"items": ["This list may not be empty."]}),
        (
            {"items": [{"version": 1}], "people": ["no"]},
            {"people": ["Must be a valid UUID."], "people.0": ["Must be a valid UUID."]},
        ),
    ],
)
def test_the_rows_of_a_list_are_counted_from_zero(data, expected):
    form = Form(data=data)
    assert not form.is_valid()
    assert fields(form.errors) == expected
