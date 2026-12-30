"""``GET /api/deployments/``: its pages, its filters, the failed count of its summary and the requester's name. Reads
only."""

from __future__ import annotations

from datetime import timedelta
from urllib.parse import urlencode

import pytest
from django.utils import timezone

from accounts.models import StaffUser
from deployments.models import DeployJob, Deployment
from tests.fleet.conftest import make_server

from .conftest import make_client, sign_in

URL = "/api/deployments/"
S = Deployment.State


@pytest.fixture
def asker(deployer):
    return StaffUser.objects.get(email="deployer@example.test")


def row(world, asker, state=S.VERIFIED, *, client=None, server=None, age=timedelta(0)) -> Deployment:
    client, server = client or world.client, server or world.server
    job = DeployJob.objects.create(client=client, release=world.release, requested_by=asker, reason="monthly update",
                                   state="done")  # fmt: skip
    made = Deployment.objects.create(job=job, client=client, server=server, release=world.release, kind="update",
                                     stage=client.stage, state=state)  # fmt: skip
    Deployment.objects.filter(pk=made.pk).update(created_at=timezone.now() - age)
    return made


def listed(actor, **params) -> dict:
    response = actor.get(f"{URL}?{urlencode(params)}")
    assert response.status_code == 200, response.content
    return response.json()


def ids(body) -> list[str]:
    return [r["id"] for r in body["results"]]


def test_without_parameters_it_answers_the_newest_100_as_before(deployer, world, asker):
    rows = [row(world, asker, age=timedelta(minutes=n)) for n in range(102)]
    body = listed(deployer)
    assert set(body) == {"count", "next", "previous", "results", "summary"}
    assert ids(body) == [str(r.pk) for r in rows[:100]]  # newest first
    assert body["count"] == 102 and body["previous"] is None and "page=2" in body["next"]
    assert ids(listed(deployer, page=2)) == [str(r.pk) for r in rows[100:]]
    assert ids(listed(deployer, page=2, page_size=3)) == [str(r.pk) for r in rows[3:6]]
    assert len(listed(deployer, page_size=5000)["results"]) == 102  # capped at 200, not refused
    assert deployer.get(f"{URL}?page=3").status_code == 404


def test_the_filters_narrow_the_list_and_combine(deployer, world, asker):
    other = make_client(slug="client-b", domain="client-b.example.test")
    theirs = make_server(client=other, label="other-1")
    a = row(world, asker, S.VERIFIED, age=timedelta(days=1))
    b = row(world, asker, S.DEGRADED, age=timedelta(days=2))
    c = row(world, asker, S.CANCELLED, client=other, server=theirs, age=timedelta(days=3))
    d = row(world, asker, S.NEEDS_HUMAN, client=other, server=theirs, age=timedelta(days=50))
    a, b, c, d = (str(r.pk) for r in (a, b, c, d))
    assert ids(listed(deployer, client=str(other.pk))) == [c, d]
    assert ids(listed(deployer, server=str(world.server.pk))) == [a, b]
    assert ids(listed(deployer, state="verified")) == [a]
    assert ids(listed(deployer, state="verified,cancelled")) == [a, c]
    assert ids(listed(deployer, state="failed")) == [b]
    assert ids(listed(deployer, state="active")) == [d]
    assert ids(listed(deployer, state="active,verified", client=str(other.pk))) == [d]
    day = timezone.localdate() - timedelta(days=2)
    assert ids(listed(deployer, since=day.isoformat())) == [a, b]
    assert ids(listed(deployer, client="", server="", state="", since="")) == [a, b, c, d]


def test_since_starts_at_midnight_in_the_panels_time_zone(deployer, world, asker):
    made = row(world, asker)
    midnight = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    Deployment.objects.filter(pk=made.pk).update(created_at=midnight)
    day = midnight.date().isoformat()
    assert ids(listed(deployer, since=day)) == [str(made.pk)]
    Deployment.objects.filter(pk=made.pk).update(created_at=midnight - timedelta(seconds=1))
    assert ids(listed(deployer, since=day)) == []


@pytest.mark.parametrize(
    "params",
    [{"client": "client-a"}, {"server": "1"}, {"state": "broken"}, {"state": "verified,broken"},
     {"since": "yesterday"}, {"since": "2026-02-30"}, {"since": "0001-01-01"}],
)  # fmt: skip
def test_a_bad_filter_is_refused_by_name(deployer, world, params):
    response = deployer.get(f"{URL}?{urlencode(params)}")
    assert response.status_code == 400 and next(iter(params)) in str(response.json())


def test_the_summary_counts_what_failed_in_the_last_30_days(deployer, world, asker):
    failed = (S.DRY_RUN_FAILED, S.FAILED_NOTHING_CHANGED, S.BLOCKED_BY_MIGRATION_GATE, S.FAILED_AFTER_MIGRATE,
              S.VERIFIED_ROLLED_BACK, S.DEGRADED)  # fmt: skip
    for state in failed:
        row(world, asker, state, age=timedelta(days=29))
    for state in (S.VERIFIED, S.CANCELLED, S.EXPIRED, S.RECONCILED, S.CLOSED, S.NEEDS_HUMAN):
        row(world, asker, state)
    row(world, asker, S.DEGRADED, age=timedelta(days=31))
    assert listed(deployer)["summary"] == {"failed_30_days": 6}
    # the state, the day and the page do not move it; the client and the server do
    today = timezone.localdate().isoformat()
    assert listed(deployer, state="verified", since=today, page_size=1)["summary"] == {"failed_30_days": 6}
    other = make_client(slug="client-b", domain="client-b.example.test")
    theirs = make_server(client=other, label="other-1")
    row(world, asker, S.DEGRADED, client=other, server=theirs)
    assert listed(deployer)["summary"] == {"failed_30_days": 7}
    assert listed(deployer, client=str(other.pk))["summary"] == {"failed_30_days": 1}
    assert listed(deployer, server=str(world.server.pk))["summary"] == {"failed_30_days": 6}


def test_every_state_is_active_failed_or_neither_on_purpose():
    neither = {S.VERIFIED, S.CANCELLED, S.EXPIRED, S.RECONCILED, S.CLOSED}
    assert set(Deployment.ACTIVE) | set(Deployment.FAILED) | neither == set(S)
    assert not set(Deployment.ACTIVE) & set(Deployment.FAILED)


def test_it_names_the_requester_and_needs_a_deploy_reader(deployer, clock, world, asker):
    made = row(world, asker)
    StaffUser.objects.filter(pk=asker.pk).update(name="Demo Deployer")
    (found,) = listed(deployer)["results"]
    assert (found["requested_by"], found["requested_by_name"]) == ("deployer@example.test", "Demo Deployer")
    assert deployer.get(f"{URL}{made.pk}/").json()["requested_by_name"] == "Demo Deployer"
    reader = sign_in(clock, "reader@example.test", {"clients.view": "all", "servers.view": "all"})
    assert reader.get(URL).status_code == 403
