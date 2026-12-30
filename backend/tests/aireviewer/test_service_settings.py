"""The AI service's own runtime settings: read, changed and their history."""

from __future__ import annotations

import copy
import json

import pytest

from aireviewer import client as service
from audit.models import AuditEvent
from tests.rbac.conftest import sign_in

from .conftest import API, NOW

pytestmark = pytest.mark.django_db
PATH = f"{API}service-settings/"
HISTORY = f"{PATH}history/"
REMOTE = ("PATCH", "/admin/settings")
ACTION = "aireviewer.service_settings_changed"
PRICE, MODEL = "azure.price_per_hour", "feedback.anthropic.model"


def setting(value, kind: str = "integer", **fields) -> dict:
    return {
        "value": value,
        "default": value,
        "source": "env",
        "problem": None,
        "owner_only": False,
        "type": kind,
        "unit": None,
        "min": None,
        "max": None,
        "choices": None,
        **fields,
    }


SAMPLE = {
    "service.state": setting("on", "choice", choices=["on", "paused"]),
    "service.message": setting("", "text", unit="characters", max=200),
    "service.concurrency": setting(20, unit="recordings", min=1, max=20),
    "azure.tier": setting("S0", "choice", owner_only=True, choices=["F0", "S0", "auto"]),
    PRICE: setting(777_001, owner_only=True, unit="micro_usd_per_hour", min=1, max=20_000_000),
    "feedback.chain": setting(["anthropic"], "list", min=0, max=2, choices=["anthropic", "deepseek"]),
    MODEL: setting("sample-model", "text", owner_only=True, max=100),
}


@pytest.fixture
def held(fake) -> dict:
    fake.settings = {"version": 0, "changed_at": None, "changed_by": None, "settings": copy.deepcopy(SAMPLE)}
    return fake.settings


def rows(response) -> dict:
    assert response.status_code == 200, response.content
    return {row["name"]: row for row in response.json()["settings"]}


def send(actor, clock, changes, version: int | None = 0, *, step_up: bool = True):
    if step_up:
        actor.step_up(clock, "aireviewer.tenant")
    return actor.send("patch", PATH, {"changes": changes, **({} if version is None else {"version": version})})


def events() -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action=ACTION).order_by("seq"))  # guard: unscoped-ok: test


def refusals() -> list[tuple]:
    return [(e.details.get("phase"), e.details.get("refusal")) for e in events()]


# --- reading --------------------------------------------------------------------------------------------------------


def test_off_and_an_older_service_are_not_errors(fake, operator, clock, monkeypatch):
    for path, empty in ((PATH, "settings"), (HISTORY, "results")):
        body = operator.get(path).json()
        assert (body["enabled"], body["supported"], body[empty]) == (True, False, [])
    answer = send(operator, clock, {"service.state": "paused"})
    assert (answer.status_code, answer.json()["code"]) == (409, "service_settings_not_supported")
    assert fake.writes() == []
    monkeypatch.setenv(service.URL_ENV, "")
    for path in (PATH, HISTORY):
        body = operator.get(path).json()
        assert (body["enabled"], body["supported"]) == (False, False)
    assert send(operator, clock, {"service.state": "paused"}).json()["code"] == "ai_reviewer_off"


def test_the_settings_as_the_service_has_them(fake, operator, held):
    held.update(version=3, changed_at=NOW, changed_by=str(operator.user.pk))
    held["settings"]["feedback.chain"].update(value=[], source="panel", problem="not_a_choice")
    held["settings"]["service.concurrency"]["problem"] = "words_nobody_knows"
    response = operator.get(PATH)
    found = rows(response)
    assert found["feedback.chain"] == {
        **held["settings"]["feedback.chain"],
        "name": "feedback.chain",
        "hidden": False,
    }
    assert found["service.concurrency"]["problem"] == "error"
    assert found[PRICE]["value"] == 777_001
    body = response.json()
    assert (body["version"], body["changed_by_name"], body["incomplete"]) == (3, operator.user.name, False)
    assert "changed_by" not in body


def test_a_price_is_hidden_without_costs_or_manage(fake, viewer, operator, clock, held):
    fake.settings_history = [
        {
            "version": 1,
            "changed_at": NOW,
            "changed_by": "someone else",
            "changes": [
                {"name": PRICE, "before": None, "after": 777_001},
                {"name": "service.concurrency", "before": None, "after": 4},
            ],
        }
    ]
    price = rows(viewer.get(PATH))[PRICE]
    assert (price["value"], price["default"], price["hidden"]) == (None, None, True)
    history = viewer.get(HISTORY)
    assert history.json()["results"][0]["changes"] == [
        {"name": PRICE, "before": None, "after": None, "hidden": True},
        {"name": "service.concurrency", "before": None, "after": 4, "hidden": False},
    ]
    assert b"777001" not in history.content + viewer.get(PATH).content
    for extra in ("costs", "manage"):
        actor = sign_in(clock, f"{extra}@example.test", {"aireviewer.view": "all", f"aireviewer.{extra}": "all"})
        assert rows(actor.get(PATH))[PRICE]["value"] == 777_001
        assert actor.get(HISTORY).json()["results"][0]["changes"][0]["after"] == 777_001


def test_every_price_the_service_can_name_is_known_as_one():
    assert {name for name in service.SETTING_NAMES if "price" in name or "prosody_extra" in name} == set(
        service.PRICE_SETTINGS
    )


@pytest.mark.parametrize(
    "broken",
    [{"value": 1.5}, {"value": True}, {"owner_only": "yes"}, {"type": "other"}, {"source": "?"}, {"unit": "Free text"}],
)
def test_an_unknown_or_unreadable_setting_is_left_out_and_said(fake, operator, held, broken):
    held["settings"]["service.concurrency"].update(broken)
    held["settings"]["new.price"] = setting(5)
    body = operator.get(PATH).json()
    names = {row["name"] for row in body["settings"]}
    assert names == set(SAMPLE) - {"service.concurrency"} and body["incomplete"] is True


@pytest.mark.parametrize("answer", [b"[]", b"{}", b'{"version":1.0}', b"not json"])
def test_an_answer_that_cannot_be_read(fake, operator, held, answer):
    fake.fail[("GET", "/admin/settings")] = (200, answer)
    fake.fail[("GET", "/admin/settings/history")] = (200, answer)
    for path in (PATH, HISTORY):
        response = operator.get(path)
        assert (response.status_code, response.json()["code"]) == (502, "ai_reviewer_bad_response")


def test_needs_the_view_permission(fake, held, db, clock):
    nobody = sign_in(clock, "nobody@example.test", {"users.view": "all"})
    assert [nobody.get(path).status_code for path in (PATH, HISTORY)] == [403, 403]
    assert fake.calls == []


# --- the history ----------------------------------------------------------------------------------------------------


def test_history_names_the_people_the_panel_knows_and_pages(fake, viewer, operator, held):
    people = [str(operator.user.pk), "00000000-0000-4000-8000-000000000000", "not an id"]
    fake.settings_history = [
        {
            "version": 3 - i,
            "changed_at": NOW,
            "changed_by": who,
            "changes": [
                {"name": "feedback.chain", "before": ["anthropic"], "after": []},
                {"name": "new.setting", "before": 1, "after": 2},
            ],
        }
        for i, who in enumerate(people)
    ]
    first = viewer.get(f"{HISTORY}?limit=2").json()
    assert [(r["version"], r["changed_by_name"]) for r in first["results"]] == [(3, operator.user.name), (2, None)]
    assert first["results"][0]["changes"] == [
        {"name": "feedback.chain", "before": ["anthropic"], "after": [], "hidden": False}
    ]
    assert first["results"][0]["incomplete"] is True
    assert "changed_by" not in first["results"][0] and first["next_before"] == 2
    last = viewer.get(f"{HISTORY}?limit=2&before=2").json()
    assert ([r["version"] for r in last["results"]], last["next_before"]) == ([1], None)


@pytest.mark.parametrize("query", ["limit=0", "limit=201", "before=0", "before=x", "page=2"])
def test_history_refuses_a_bad_query(fake, viewer, held, query):
    assert viewer.get(f"{HISTORY}?{query}").status_code == 400
    assert fake.calls == []


def test_history_out_of_order_is_not_believed(fake, viewer, held):
    row = {"changed_at": NOW, "changed_by": "x", "changes": []}
    fake.settings_history = [{"version": 1, **row}, {"version": 2, **row}]
    assert viewer.get(HISTORY).json()["code"] == "ai_reviewer_bad_response"


# --- changing -------------------------------------------------------------------------------------------------------


def test_a_change_is_saved_with_the_opaque_id_and_audited_without_values(fake, operator, clock, held):
    changes = {"service.concurrency": 7, "feedback.chain": []}
    response = send(operator, clock, changes)
    found = rows(response)
    assert (found["service.concurrency"]["value"], found["feedback.chain"]["value"]) == (7, [])
    assert (response.json()["version"], response.json()["changed_by_name"]) == (1, operator.user.name)
    body = {"version": 0, "changed_by": str(operator.user.pk), "changes": changes}
    assert fake.writes() == [("PATCH", "/admin/settings", body)]
    assert fake.timeouts[-2:] == [service.TIMEOUT_SECONDS, service.SETTINGS_TIMEOUT_SECONDS]
    assert sum(fake.timeouts[-2:]) < 30  # gunicorn's own
    details = {"from_version": 0, "changed": sorted(changes)}
    assert [e.details for e in events()] == [
        {**details, "phase": "started"},
        {**details, "phase": "done", "settings_version": 1},
    ]
    assert operator.get(HISTORY).json()["results"][0]["changed_by_name"] == operator.user.name
    back = send(operator, clock, {"service.concurrency": None}, 1)
    assert rows(back)["service.concurrency"]["source"] == "env"


@pytest.mark.parametrize("others", [{}, {"service.concurrency": 3}])  # alone, and with one the operator may change
def test_an_owner_only_setting_needs_an_owner(fake, operator, owner, clock, held, others):
    refused = send(operator, clock, {**others, "azure.tier": "auto"})
    assert (refused.status_code, refused.json()["code"], refused.json()["settings"]) == (
        403,
        "owner_only",
        ["azure.tier"],
    )
    assert fake.writes() == [] and refusals() == [(None, "owner_only")]
    assert held["settings"]["service.concurrency"]["value"] == 20
    assert rows(send(owner, clock, {**others, "azure.tier": "auto"}))["azure.tier"]["value"] == "auto"


def test_the_mark_is_the_services_current_one(fake, operator, clock, held):
    held["settings"]["azure.tier"]["owner_only"] = False
    assert send(operator, clock, {"azure.tier": "auto"}).status_code == 200
    held["settings"]["service.concurrency"]["owner_only"] = True
    assert send(operator, clock, {"service.concurrency": 3}, 1).json()["code"] == "owner_only"


@pytest.mark.parametrize("mark", ["no setting", "no mark", None, 0, 1, "true", "false", [], {}])
def test_refused_when_nobody_can_tell_whose_it_is(fake, operator, owner, clock, held, mark):
    if mark == "no setting":
        del held["settings"]["azure.tier"]
    elif mark == "no mark":
        del held["settings"]["azure.tier"]["owner_only"]
    else:
        held["settings"]["azure.tier"]["owner_only"] = mark
    for actor in (operator, owner):
        response = send(actor, clock, {"azure.tier": "auto", "service.concurrency": 3})
        assert (response.status_code, response.json()["code"]) == (409, "setting_not_available")
        assert response.json()["settings"] == ["azure.tier"]
    fake.fail[("GET", "/admin/settings")] = OSError()
    assert send(owner, clock, {"azure.tier": "auto"}).json()["code"] == "ai_reviewer_network"
    assert fake.writes() == []


def test_needs_manage_a_step_up_and_the_current_version(fake, operator, viewer, clock, held):
    changes = {"service.concurrency": 3}
    refused = viewer.send("patch", PATH, {"nonsense": 1})  # before the input is read
    assert (refused.status_code, refused.json()["code"]) == (403, "permission_denied")
    no_proof = send(operator, clock, changes, step_up=False)
    assert (no_proof.json()["code"], no_proof.json()["purpose"]) == ("step_up_required", "aireviewer.tenant")
    assert send(operator, clock, changes, None).status_code == 428
    held["version"] = 5
    stale = send(operator, clock, changes, 4)
    assert (stale.status_code, stale.json()["code"], stale.json()["version"]) == (409, "stale_version", 5)
    assert fake.writes() == []
    assert refusals() == [(None, "permission_denied"), (None, "step_up_required"), (None, "stale_version")]


@pytest.mark.parametrize(
    "body",
    [
        {"changes": {}},
        {"changes": []},
        {},
        {"changes": {"new.setting": 1}},
        {"changes": {"service.concurrency": 1.0}},
        {"changes": {"service.concurrency": True}},
        {"changes": {"feedback.chain": [1]}},
        {"changes": {"service.message": {"a": 1}}},
        {"changes": {"service.message": "x" * 501}},
        {"changes": {"service.concurrency": 1}, "changed_by": "me"},
        {"changes": {"service.concurrency": 1}, "version": "0"},
    ],
)
def test_the_input_is_closed(fake, operator, held, body):
    assert operator.send("patch", PATH, {"version": 0, **body}).status_code == 400
    assert fake.calls == []


SECRET_WORDS = "words the service must not pass on"


@pytest.mark.parametrize(
    ("status", "answer", "expected", "code", "names"),
    [
        (409, {"code": "stale_version", "settings": []}, 409, "stale_version", None),
        (409, {"code": "provider_not_configured", "settings": [MODEL, SECRET_WORDS]}, 409, None, [MODEL]),
        (409, {"code": "model_not_working", "settings": [MODEL], "x": SECRET_WORDS}, 409, None, [MODEL]),
        (429, {"code": "too_many_checks", "settings": [MODEL]}, 409, None, [MODEL]),
        (429, {"code": "too_many_checks", "settings": SECRET_WORDS}, 409, None, []),
        # a code that is not known, or comes with another status, is the usual fixed error
        (409, {"code": "too_many_checks"}, 409, "remote_conflict", None),
        (409, {"code": [SECRET_WORDS]}, 409, "remote_conflict", None),
        (429, {"detail": SECRET_WORDS}, 502, "ai_reviewer_too_soon", None),
        (422, {"detail": [{"msg": SECRET_WORDS}]}, 400, "remote_rejected", None),
        (422, {"errors": {SECRET_WORDS: "required"}}, 400, "remote_rejected", None),
        (404, {}, 409, "service_settings_not_supported", None),
        (401, {}, 502, "ai_reviewer_unauthorized", None),
    ],
)
def test_a_refusal_passes_known_codes_and_names_only(fake, owner, clock, held, status, answer, expected, code, names):
    fake.fail[REMOTE] = (status, json.dumps(answer).encode())
    response = send(owner, clock, {MODEL: "sample-model-2"})
    code = code or answer["code"]
    # guard: not-a-secret: compares an API error code to the expected one
    assert (response.status_code, response.json()["code"]) == (expected, code)
    assert response.json().get("settings") == names
    assert SECRET_WORDS.encode() not in response.content
    # guard: not-a-secret: compares the audited refusal code to the expected one
    assert refusals() == [("started", None), ("failed", code)]


def test_a_refused_value_names_its_setting(fake, owner, clock, held):
    errors = {MODEL: "too_long", "feedback.anthropic.price_input": "required", "azure.tier": SECRET_WORDS, "x": "y"}
    fake.fail[REMOTE] = (422, json.dumps({"errors": errors}).encode())
    response = send(owner, clock, {MODEL: "sample-model-2"})
    assert response.status_code == 400
    assert response.json()["fields"] == {
        MODEL: ["too_long"],
        "feedback.anthropic.price_input": ["required"],
        "azure.tier": ["error"],
    }
    assert SECRET_WORDS.encode() not in response.content
    assert refusals()[-1] == ("failed", "invalid_settings")


@pytest.mark.parametrize("lost", [OSError(), (500, b"{}"), (200, b"not json")])
def test_a_lost_answer_has_an_unknown_outcome(fake, operator, clock, held, lost):
    fake.fail[REMOTE] = lost
    response = send(operator, clock, {"service.concurrency": 3})
    assert (response.status_code, response.json()["code"]) == (502, "outcome_unknown")
    assert refusals() == [("started", None), ("failed", "outcome_unknown")]


def test_an_answer_that_does_not_show_the_change_is_not_done(fake, operator, clock, held):
    fake.fail[REMOTE] = (200, json.dumps({**held, "version": 1}).encode())
    assert send(operator, clock, {"service.concurrency": 3}).json()["code"] == "outcome_unknown"
