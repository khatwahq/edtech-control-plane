"""The Server page's deploys table: the deploy pages' permissions plus a server reader, started runs only."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from deployments.models import DeployJob, Deployment
from tests.accounts.conftest import make_user

from .conftest import PERMS, make_client, make_release, sign_in

pytestmark = pytest.mark.django_db


def deployment(server, who, **fields):
    release = make_release()
    job = DeployJob.objects.create(
        client=server.client, release=release, requested_by=who.user, reason="secret reason", state="done"
    )
    return Deployment.objects.create(
        job=job, client=server.client, server=server, release=release, kind="update", stage="uat", **fields
    )


def url(server):
    return f"/api/servers/{server.pk}/page/deploys/"


@pytest.fixture
def server():
    from tests.fleet.conftest import make_server

    return make_server(client=make_client())


def test_started_runs_newest_first_with_outcome_and_duration(clock, server):
    who = sign_in(clock, "deployer@example.test", PERMS)
    now = timezone.now()
    deployment(server, who, state="cancelled")  # never ran
    done = deployment(
        server, who, state="verified", started_at=now - timedelta(days=1),
        finished_at=now - timedelta(days=1) + timedelta(seconds=252),
    )  # fmt: skip
    running = deployment(server, who, state="running", started_at=now)
    response = who.get(url(server))
    assert response.status_code == 200, response.content
    data = response.json()
    assert [r["id"] for r in data["results"]] == [str(running.pk), str(done.pk)]
    assert [r["outcome"] for r in data["results"]] == ["running", "done"]
    assert [r["duration_s"] for r in data["results"]] == [None, 252]
    assert data["results"][1]["requested_by"] == who.user.name != ""  # the person's name, never the address
    assert "secret reason" not in response.content.decode() and "deployer@example.test" not in response.content.decode()


@pytest.mark.parametrize("missing", ["deploy.uat", "clients.view", "servers.view"])
def test_each_permission_is_needed(clock, server, missing):
    who = sign_in(clock, "partial@example.test", {k: v for k, v in PERMS.items() if k != missing})
    assert who.get(url(server)).status_code == 403


def test_the_query_count_does_not_grow_with_the_rows(clock, server):
    who = sign_in(clock, "deployer@example.test", PERMS)

    def add(n):  # each row has its own requester, job and release
        requester = SimpleNamespace(user=make_user(f"requester{n}@example.test")[0])
        deployment(server, requester, state="verified", started_at=timezone.now() - timedelta(hours=n))

    add(0)
    who.get(url(server))  # warm: session and permission caches
    with CaptureQueriesContext(connection) as small:
        first = who.get(url(server))
    for n in range(1, 6):
        add(n)
    with CaptureQueriesContext(connection) as large:
        second = who.get(url(server))
    assert (first.json()["count"], second.json()["count"]) == (1, 6)
    assert len(large) == len(small)


def test_anonymous_and_unknown_server(clock, server, client):
    assert client.get(url(server)).status_code in (401, 403)
    who = sign_in(clock, "deployer@example.test", PERMS)
    assert who.get("/api/servers/00000000-0000-4000-8000-000000000009/page/deploys/").status_code == 404
