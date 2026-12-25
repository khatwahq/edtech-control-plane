"""A client's chosen package (design/phase-3.md §3.3, §3.4): what the client is MEANT to have, record only. Choosing
needs features.manage, a client reader, a written reason and a fresh step-up; it is audited; the package page lists
the clients on an older version, and re-applying is per client. Nothing creates a features file or calls a signer."""

from __future__ import annotations

import ast
import builtins
from datetime import timedelta
from pathlib import Path

import pytest
from django.conf import settings
from django.utils import timezone

from features.models import ChosenPackage, FeatureFile, SigningRequest

from .conftest import PURPOSE, client_path, create, events, make_client, package_path, sign_in

pytestmark = pytest.mark.django_db
FEATURES_APP = Path(__file__).resolve().parents[2] / "features"


@pytest.fixture
def package(manager, clock):
    return create(manager, clock, name="Courses only", features=["interactive_questions", "lecture_chapters"])


def choose(actor, clock, client, version=0, **body):
    actor.step_up(clock, PURPOSE)
    return actor.send("post", client_path(client), {"reason": "Signed the small plan", "version": version, **body})


def edit(actor, clock, package_id, version, features):
    actor.step_up(clock, PURPOSE)
    response = actor.send("patch", package_path(package_id), {"version": version, "features": features})
    assert response.status_code == 200, response.content
    return response.json()


def choice_of(client) -> ChosenPackage | None:
    return ChosenPackage.objects.filter(client=client).first()  # guard: unscoped-ok: test


def test_a_client_starts_with_no_chosen_package_and_the_answer_says_nothing_is_delivered(manager):
    client = make_client()
    body = manager.get(client_path(client)).json()
    assert body["chosen_package"] is None and body["version"] == 0
    assert body["delivered"] is False and body["confirmed_file"] is None
    assert body["delivery"] == "nothing" and "No features file is confirmed" in body["note"]


@pytest.mark.parametrize(
    "perms",
    [
        {"features.manage": "all"},  # no client reader
        {"clients.view": "all"},  # no features.manage
        {"clients.manage": "all"},
    ],
)
def test_choosing_needs_features_manage_and_a_client_reader(clock, package, perms):
    client = make_client()
    actor = sign_in(clock, "partial@example.test", perms)
    assert actor.get(client_path(client)).status_code == 403
    response = choose(actor, clock, client, package=package["id"])
    assert response.status_code == 403
    assert choice_of(client) is None


def test_choosing_a_package_needs_a_step_up_and_a_reason_and_is_audited(manager, clock, package):
    client = make_client()
    path = client_path(client)
    no_step = manager.send("post", path, {"package": package["id"], "reason": "Signed", "version": 0})
    assert no_step.status_code == 403 and no_step.json()["code"] == "step_up_required"
    assert choice_of(client) is None
    manager.step_up(clock, PURPOSE)
    no_reason = manager.send("post", path, {"package": package["id"], "version": 0})
    assert no_reason.status_code == 400 and choice_of(client) is None
    blank = manager.send("post", path, {"package": package["id"], "reason": "   ", "version": 0})
    assert blank.status_code == 400 and choice_of(client) is None

    response = manager.send("post", path, {"package": package["id"], "reason": "Signed the small plan", "version": 0})
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["delivered"] is False and body["version"] == 1
    chosen = body["chosen_package"]
    assert chosen["package"]["id"] == package["id"] and chosen["package_version"] == 1
    assert chosen["custom"] is False and chosen["outdated"] is False
    assert chosen["features"] == ["interactive_questions", "lecture_chapters"]
    assert chosen["reason"] == "Signed the small plan"
    (event,) = [e for e in events("features.client_package_set") if e.outcome == "success"]
    assert str(event.target_id) == str(client.pk) and event.target_type == "client"
    assert event.details == {
        "package_id": package["id"],
        "package_version": 1,
        "custom": False,
        "features": ["interactive_questions", "lecture_chapters"],
        "previous_package_id": None,
        "previous_package_version": None,
        "previous_features": [],
        "reapplied": False,
        "reason_given": True,
        "delivered": False,
    }
    assert "Signed the small plan" not in str(event.details)


def test_the_answer_compares_the_chosen_set_with_the_confirmed_file(manager, clock, package):
    client = make_client()

    def file(version, state, enabled):
        now = timezone.now()
        request = SigningRequest.objects.create(client=client, kind="sign", state="signed")  # guard: unscoped-ok: test
        return FeatureFile.objects.create(  # guard: unscoped-ok: test
            client=client, version=version, issued_at=now, expires_at=now + timedelta(days=30), enabled=enabled,
            request=request, content=b"{}", sha256="0" * 64, state=state, signer_fingerprint="x",
        )  # fmt: skip

    def said():
        body = manager.get(client_path(client)).json()
        return body["delivered"], body["delivery"], (body["confirmed_file"] or {}).get("version")

    assert choose(manager, clock, client, package=package["id"]).status_code == 200
    file(1, "signed", ["interactive_questions", "lecture_chapters"])
    assert said() == (False, "nothing", None)  # signed, and on no server yet
    file(2, "confirmed", ["lecture_chapters", "interactive_questions", "suspended_mode"])
    assert said() == (True, "current", 2)  # a suspension's own switch is no choice of a person
    edit(manager, clock, package["id"], 1, ["interactive_questions"])
    assert said() == (True, "current", 2)  # the client's choice is still the older version
    assert choose(manager, clock, client, version=1, package=package["id"]).status_code == 200
    file(3, "failed", ["interactive_questions"])
    assert said() == (False, "other_set", 2)


def test_a_custom_set_follows_the_package_rules(manager, clock):
    client = make_client()
    refused = choose(manager, clock, client, features=["exams", "suspended_mode"])
    assert refused.status_code == 400 and refused.json()["code"] == "control_feature"
    both = manager.send(
        "post", client_path(client), {"features": ["exams"], "package": None, "reason": "x", "version": 0}
    )
    assert both.status_code == 400
    neither = manager.send("post", client_path(client), {"reason": "x", "version": 0})
    assert neither.status_code == 400 and neither.json()["code"] == "package_or_features"
    custom = manager.send("post", client_path(client), {"features": ["reports", "exams"], "reason": "x", "version": 0})
    assert custom.status_code == 200, custom.content
    chosen = custom.json()["chosen_package"]
    assert chosen["custom"] is True and chosen["package"] is None and chosen["features"] == ["exams", "reports"]


def test_stale_choices_are_refused(manager, clock, package):
    client = make_client()
    assert choose(manager, clock, client, package=package["id"]).status_code == 200
    stale = choose(manager, clock, client, version=0, features=["exams"])
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"
    assert stale.json()["version"] == 1 and stale.json()["current"]["chosen_package"]["custom"] is False
    missing = manager.send("post", client_path(client), {"features": ["exams"], "reason": "x"})
    assert missing.status_code == 428 and missing.json()["code"] == "version_required"
    same = manager.send("post", client_path(client), {"package": package["id"], "reason": "x", "version": 1})
    assert same.status_code == 400  # nothing to change
    changed = manager.send("post", client_path(client), {"features": ["exams"], "reason": "x", "version": 1})
    assert changed.status_code == 200 and changed.json()["version"] == 2
    _first, second = [e for e in events("features.client_package_set") if e.outcome == "success"]
    assert second.details["previous_package_id"] == package["id"] and second.details["custom"] is True


def test_archived_packages_and_archived_clients_cannot_be_chosen(manager, clock, package):
    manager.step_up(clock, PURPOSE)
    assert manager.send("post", package_path(package["id"], "archive"), {"version": 1}).status_code == 200
    client = make_client()
    refused = choose(manager, clock, client, package=package["id"])
    assert refused.status_code == 409 and refused.json()["code"] == "package_archived"
    gone = make_client(status="archived")
    refused = manager.send("post", client_path(gone), {"features": ["exams"], "reason": "x", "version": 0})
    assert refused.status_code == 409 and refused.json()["code"] == "archived"
    assert choice_of(client) is None and choice_of(gone) is None


def test_a_package_in_use_cannot_be_archived(manager, clock, package):
    assert choose(manager, clock, make_client(), package=package["id"]).status_code == 200
    manager.step_up(clock, PURPOSE)
    response = manager.send("post", package_path(package["id"], "archive"), {"version": 1})
    assert response.status_code == 409 and response.json()["code"] == "package_in_use"


def test_editing_a_package_lists_the_clients_on_the_older_version_and_reapplying_is_per_client(manager, clock, package):
    first, second, other = make_client(name="Client A"), make_client(name="Client B"), make_client(name="Client C")
    for client in (first, second):
        assert choose(manager, clock, client, package=package["id"]).status_code == 200
    assert choose(manager, clock, other, features=["exams"]).status_code == 200
    assert manager.get(package_path(package["id"])).json()["outdated_clients"] == []

    edited = edit(manager, clock, package["id"], 1, ["interactive_questions", "lecture_chapters", "lecture_studio"])
    assert edited["version"] == 2 and edited["clients"] == 2 and edited["outdated"] == 2
    names = [row["name"] for row in edited["outdated_clients"]]
    assert names == ["Client A", "Client B"]
    assert {row["package_version"] for row in edited["outdated_clients"]} == {1}
    # editing re-signed nobody and changed no client's chosen set
    assert choice_of(first).features == ["interactive_questions", "lecture_chapters"]
    assert manager.get(client_path(first)).json()["chosen_package"]["outdated"] is True

    path = client_path(first, "reapply")
    no_step = manager.send("post", path, {"reason": "Moved to v2", "version": 1})
    assert no_step.status_code == 403 and no_step.json()["code"] == "step_up_required"
    manager.step_up(clock, PURPOSE)
    response = manager.send("post", path, {"reason": "Moved to v2", "version": 1})
    assert response.status_code == 200, response.content
    chosen = response.json()["chosen_package"]
    assert chosen["package_version"] == 2 and chosen["outdated"] is False
    assert chosen["features"] == ["interactive_questions", "lecture_chapters", "lecture_studio"]
    assert [row["name"] for row in manager.get(package_path(package["id"])).json()["outdated_clients"]] == ["Client B"]
    event = [e for e in events("features.client_package_set") if e.outcome == "success"][-1]
    assert event.details["reapplied"] is True and event.details["previous_package_version"] == 1
    assert event.details["package_version"] == 2

    manager.step_up(clock, PURPOSE)
    again = manager.send("post", path, {"reason": "again", "version": 2})
    assert again.status_code == 409 and again.json()["code"] == "not_outdated"
    custom = manager.send("post", client_path(other, "reapply"), {"reason": "x", "version": 1})
    assert custom.status_code == 409 and custom.json()["code"] == "no_package"
    stale = manager.send("post", client_path(second, "reapply"), {"reason": "x", "version": 7})
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"


def test_the_older_version_list_shows_no_client_to_a_holder_without_a_client_reader(manager, clock, package, owner):
    assert choose(manager, clock, make_client(name="Client A"), package=package["id"]).status_code == 200
    edit(manager, clock, package["id"], 1, ["exams"])
    holder = sign_in(clock, "features.only@example.test", {"features.manage": "all"})
    body = holder.get(package_path(package["id"])).json()
    assert body["outdated"] == 1 and body["clients_visible"] is False and body["outdated_clients"] == []


def test_choosing_signs_nothing_and_writes_no_file(manager, clock, package, monkeypatch):
    """Choosing a package is a record (decision 36: signing is a separate action, features.sign): no file is opened
    for writing during the whole flow, no signing request or file row is made, and the app imports no file, process or
    network module; only features.signer (the signer) imports cryptography, vault and os."""
    from features.models import FeatureFile, SigningRequest

    writes = []
    real_open = builtins.open

    def watched(file, mode="r", *args, **kwargs):
        if any(flag in str(mode) for flag in "wax+"):
            writes.append(str(file))
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", watched)
    client = make_client()
    assert choose(manager, clock, client, package=package["id"]).status_code == 200
    edit(manager, clock, package["id"], 1, ["exams"])
    manager.step_up(clock, PURPOSE)
    assert manager.send("post", client_path(client, "reapply"), {"reason": "x", "version": 1}).status_code == 200
    assert writes == []
    assert not SigningRequest.objects.exists() and not FeatureFile.objects.exists()  # guard: unscoped-ok: test

    banned_modules = {"io", "pathlib", "shutil", "tempfile", "subprocess", "socket", "nacl"}
    signer_only = {"os", "cryptography"}
    for path in FEATURES_APP.rglob("*.py"):
        banned = banned_modules if path.name in ("signer.py",) else banned_modules | signer_only
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert not {alias.name.split(".")[0] for alias in node.names} & banned, path
            if isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in banned | {"remote"}, path
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id != "open", path
    assert settings.SIGN_KEK in ("",)  # the test process is not the signer
