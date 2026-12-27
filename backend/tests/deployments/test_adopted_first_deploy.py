"""The first deploy of a server the panel took over on a release below v1.3.0 (prepare-server.md §9): an Owner states
that its Mac-signed features file is installed, because that release cannot confirm one to the panel."""

from __future__ import annotations

import pytest

from deployments import prechecks
from deployments.models import Deployment, ServerPrepare
from fleet.models import Server
from tests.rbac.conftest import sign_in

from .conftest import events
from .test_first_gated import (  # noqa: F401  (fixtures and helpers)
    SLUG,
    _refused,
    ask_plain,
    boss,
    confirm,
    dry,
    fresh,
    gated,
    line,
    only_row,
    result,
    ssh,
)

pytestmark = pytest.mark.django_db
P = ServerPrepare.State
DRY_RUN = [line("preflight"), line("images", "planned"), result("dry-run", 0, previous="v1.2.0", fresh=False)]


def adoption(w, person, **fields) -> ServerPrepare:
    values = {"adopt_app_dir": "/opt/client-a", "adopt_backup_dir": "/root/backups", "adopted_version": "v1.2.0",
              "result_floor": "failed", "state": P.OK, **fields}  # fmt: skip
    return ServerPrepare.objects.create(  # guard: unscoped-ok: test setup
        server=w.server, client=w.client, release=w.release, requested_by=person, **values
    )


@pytest.fixture
def adopted(fresh, boss):  # noqa: F811
    adoption(fresh, boss.user)
    return fresh


def ask(actor, clock, w, *, slug=SLUG, step_up="deploy.mac_features_file", **extra):
    if step_up:
        actor.step_up(clock, step_up)
    body = {"release": str(w.release.pk), "servers": [str(w.server.pk)], "reason": "take over",
            "mac_features_file": True, "confirm": slug, **extra}  # fmt: skip
    return actor.send("post", f"/api/clients/{w.client.pk}/deployments/", body)


def test_a_plain_request_is_refused_and_offers_the_statement_to_an_owner(boss, clock, adopted):  # noqa: F811
    answer = ask_plain(boss, clock, adopted)
    assert answer.status_code == 409 and answer.json()["mac_features_file_available"] is True
    assert answer.json()["first_gated_available"] is False  # it has data: never the fresh server's way
    _refused(answer, "features_file_not_confirmed")


def test_the_owner_states_it_and_it_is_kept_and_audited(boss, clock, adopted, ssh):  # noqa: F811
    _refused(ask(boss, clock, adopted, slug="client-b"), "confirmation_mismatch", 400)
    _refused(ask(boss, clock, adopted, step_up="deploy.request"), "step_up_required", 403)
    answer = ask(boss, clock, adopted)
    assert answer.status_code == 202, answer.content
    row = only_row()
    # guard: not-a-secret: a yes or no kept on the deployment
    assert (row.kind, row.mac_features_file, row.first_gated_file_id) == ("first", True, None)
    assert events("deployment.requested")[-1].details["adopt"] is True
    assert answer.json()["deployments"][0]["mac_features_file"] is True
    row = dry(ssh, row, DRY_RUN)
    assert row.state == Deployment.State.AWAITING_CONFIRMATION, row.refusal  # not asked to be fresh
    assert confirm(boss, clock, row).status_code == 200


def test_the_confirmation_checks_the_adoption_again(boss, clock, adopted, ssh):  # noqa: F811
    assert ask(boss, clock, adopted).status_code == 202
    row = dry(ssh, only_row(), DRY_RUN)
    adoption(adopted, boss.user, result_floor="created", adopted_version="v1.3.1")  # it can verify a file by now
    answer = confirm(boss, clock, row)
    assert answer.status_code == 409 and answer.json()["code"] in ("not_adopted",)


@pytest.mark.parametrize(
    "fields",
    [
        {"result_floor": "created", "adopted_version": "v1.3.1"},
        {"state": P.FAILED},
        {"adopt_app_dir": "", "adopt_backup_dir": "", "adopted_version": ""},
        None,
    ],
)
def test_only_for_a_server_adopted_on_a_release_that_cannot_verify(boss, clock, fresh, fields):  # noqa: F811
    if fields is not None:
        adoption(fresh, boss.user, **fields)
    _refused(ask(boss, clock, fresh), "not_adopted")
    assert ask_plain(boss, clock, fresh).json()["mac_features_file_available"] is False
    assert not Deployment.objects.exists()  # guard: unscoped-ok: test


def test_never_for_an_update(boss, clock, adopted, monkeypatch):  # noqa: F811
    monkeypatch.setattr(prechecks, "known_version", lambda server, reported=None: "v1.2.0")
    _refused(ask(boss, clock, adopted), "not_adopted")


def test_only_an_owner_and_never_together_with_a_file(boss, clock, adopted):  # noqa: F811
    staff = sign_in(clock, "staff@example.test", {"deploy.uat": "all", "clients.view": "all", "servers.view": "all"})
    _refused(ask(staff, clock, adopted), "owner_required", 403)
    _refused(ask(boss, clock, adopted, first_gated_file=str(adopted.file.pk)), "invalid_servers", 400)
    assert Server.objects.get(pk=adopted.server.pk).status == Server.Status.PROVISIONED


def test_refused_once_it_is_not_needed(boss, clock, adopted, monkeypatch):  # noqa: F811
    monkeypatch.setattr(prechecks.features, "confirmed_file_ok", lambda client_id, *, min_days: True)
    _refused(ask(boss, clock, adopted), "mac_file_not_needed")
