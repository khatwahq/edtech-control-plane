"""``ready``, its reason, its filter and ``clients_count`` on the releases API. The rule is the deploy pre-checks' own
(``releases.readiness``): the last tests here hold the list and a deploy request against each other."""

from __future__ import annotations

import itertools

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from deployments import exitmap, prechecks
from deployments.exceptions import CheckRefused
from fleet.models import Client
from releases import readiness
from releases.models import Release, ReleaseImage
from tests.fleet.conftest import make_client, make_release, make_server

from .conftest import sign_in

pytestmark = pytest.mark.django_db
URL = "/api/releases/"


@pytest.fixture
def reader(clock):
    return sign_in(clock, "releases.reader@example.test", {"releases.view": "all"})


@pytest.fixture
def bluebird(db):
    return make_client(name="Bluebird Tutors", slug="bluebird", domain="bluebird.example.test")


def signed(release, state="verified") -> Release:
    """The stored pair a mirrored release has (made-up bytes: nothing here verifies them)."""
    fields = {"release_json": b"{}", "release_json_sha256": "0" * 64, "release_signature": state}
    if state != "unsigned":
        fields["release_json_sig"] = b"sig"
    Release.objects.filter(pk=release.pk).update(**fields)
    release.refresh_from_db()
    return release


def built(release, client=None, apps=("frontend", "dashboard")) -> Release:
    digest = f"sha256:{0:064x}"
    ReleaseImage.objects.get_or_create(release=release, app="backend", repository="edtech/edtech-backend",
                                       defaults={"digest": digest})  # fmt: skip
    for app in apps if client else ():
        ReleaseImage.objects.create(release=release, app=app, client=client, digest=digest,
                                    repository=f"edtech/edtech-{app}-{client.slug}")  # fmt: skip
    return release


def ready_release(tag, client, **fields) -> Release:
    return built(signed(make_release(tag, mirror_state="mirrored", **fields)), client)


def listed(actor, query="") -> dict:
    response = actor.get(URL + query)
    assert response.status_code == 200, response.content
    return {row["tag"]: row for row in response.json()["results"]}


def test_a_release_is_ready_or_says_why_not(reader, bluebird):
    ready_release("v1.0.0", bluebird)
    ready_release("v1.1.0", bluebird, withdrawn=True)
    ready_release("v1.2.0", bluebird, integrity_alert=True)
    ready_release("v1.3.0-rc.1", bluebird, prerelease=True)
    ready_release("v1.3.0-rc.2", bluebird)  # not marked a pre-release on GitHub, but its tag is one
    built(signed(make_release("v1.4.0", mirror_state="mirrored"), "unsigned"), bluebird)
    built(signed(make_release("v1.5.0", mirror_state="mirrored"), "signature_unverified"), bluebird)
    built(signed(make_release("v1.6.0", mirror_state="failed")), bluebird)
    built(signed(make_release("v1.7.0", mirror_state="mirrored")))  # the backend only
    built(signed(make_release("v1.8.0", mirror_state="mirrored")), bluebird, apps=("frontend",))
    make_release("v1.9.0")
    expected = {
        "v1.0.0": None,
        "v1.1.0": "release_not_available",
        "v1.2.0": "release_not_available",
        "v1.3.0-rc.1": "release_not_available",
        "v1.3.0-rc.2": "release_not_available",
        "v1.4.0": "release_not_signed",
        "v1.5.0": "release_not_signed",
        "v1.6.0": "release_not_mirrored",
        "v1.7.0": "release_not_built_for_client",
        "v1.8.0": "release_not_built_for_client",
        "v1.9.0": "release_not_signed",
    }
    rows = listed(reader)
    assert {tag: row["not_ready_reason"] for tag, row in rows.items()} == expected
    assert all(row["ready"] is (row["not_ready_reason"] is None) for row in rows.values())
    assert set(listed(reader, "?ready=true")) == {"v1.0.0"}
    assert set(listed(reader, "?ready=false")) == set(expected) - {"v1.0.0"}
    assert set(listed(reader, "?ready=false&withdrawn=true")) == {"v1.1.0"}
    assert reader.get(f"{URL}?ready=maybe").status_code == 400
    one = reader.get(f"{URL}{rows['v1.6.0']['id']}/").json()
    assert (one["ready"], one["not_ready_reason"]) == (False, "release_not_mirrored")


def test_a_release_built_only_for_an_archived_client_is_not_ready(reader, bluebird):
    """The pre-check refuses that client (``client_archived``), so nobody could take the release."""
    gone = make_client(slug="gone", domain="gone.example.test", status=Client.Status.ARCHIVED)
    ready_release("v1.0.0", gone)
    built(ready_release("v1.1.0", gone), bluebird)
    rows = listed(reader)
    assert rows["v1.0.0"]["not_ready_reason"] == "release_not_built_for_client"
    assert rows["v1.1.0"]["ready"] is True


def test_a_withdrawal_answers_with_the_new_readiness(clock, bluebird):
    manager = sign_in(clock, "releases.manager@example.test", {"releases.manage": "all", "servers.view": "all"})
    row = ready_release("v1.0.0", bluebird)
    answer = manager.send("post", f"{URL}{row.pk}/withdraw/", {"version": 1}).json()
    assert (answer["ready"], answer["not_ready_reason"]) == (False, "release_not_available")
    assert "clients_count" not in answer  # the GET answers only


def test_clients_count_counts_clients_in_service_once(clock, bluebird):
    both = sign_in(clock, "both@example.test", {"releases.view": "all", "servers.view": "all"})
    from django.utils import timezone

    release, other = make_release("v1.0.0"), make_release("v1.1.0")
    on = {"installed_release": release, "installed_recorded_at": timezone.now()}
    second = make_client(slug="second", domain="second.example.test")
    gone = make_client(slug="gone", domain="gone.example.test", status=Client.Status.ARCHIVED)
    make_server(client=bluebird, status="ready", **on)
    make_server(client=bluebird, status="maintenance", **on)  # the same client: counted once
    make_server(client=second, status="ready", **on)
    make_server(client=gone, status="ready", **on)
    make_server(client=make_client(slug="third", domain="third.example.test"), status="decommissioned", **on)
    make_server(client=make_client(slug="fourth", domain="fourth.example.test"), status="ready",
                archived_at=timezone.now(), **on)  # fmt: skip
    make_server(status="ready", **on)  # no client
    rows = listed(both)
    assert (rows["v1.0.0"]["clients_count"], rows["v1.1.0"]["clients_count"]) == (2, 0)
    assert both.get(f"{URL}{release.pk}/").json()["clients_count"] == 2
    assert both.get(f"{URL}{other.pk}/").json()["clients_count"] == 0


def test_clients_count_is_left_out_without_a_server_permission(reader):
    row = make_release("v1.0.0")
    assert "clients_count" not in listed(reader)["v1.0.0"]
    assert "clients_count" not in reader.get(f"{URL}{row.pk}/").json()


def test_the_list_costs_the_same_queries_for_one_release_or_many(clock, bluebird):
    both = sign_in(clock, "both@example.test", {"releases.view": "all", "servers.view": "all"})
    ready_release("v1.0.0", bluebird)
    listed(both)

    def queries() -> int:
        with CaptureQueriesContext(
            connection,
        ) as seen:
            listed(both, "?ready=true")
        return len(seen)

    one = queries()
    for n in range(1, 8):
        ready_release(f"v1.{n}.0", bluebird)
    assert queries() == one


# --- the same rule as a deploy request -------------------------------------------------------------------------------


def test_ready_is_never_refused_for_a_reason_of_the_release(bluebird):
    """Every combination of what the list knows, against the pre-check a deploy request runs, for a UAT and a live
    client: ready means neither is refused; not ready means the live one is refused with exactly that reason."""
    live = Client(pk=bluebird.pk, stage=Client.Stage.LIVE)
    uat = Client(pk=bluebird.pk, stage=Client.Stage.UAT)

    def refused(client, release) -> str:
        try:
            prechecks._check_release(client, release)
        except CheckRefused as exc:
            return exc.code
        return ""

    flags = itertools.product((False, True), (False, True), (False, True), ("verified", "unsigned"),
                              ("mirrored", "failed"), (False, True))  # fmt: skip
    seen = set()
    for n, (withdrawn, alert, prerelease, signature, mirror, images) in enumerate(flags):
        release = signed(make_release(f"v2.{n}.0", withdrawn=withdrawn, integrity_alert=alert, prerelease=prerelease,
                                      mirror_state=mirror), signature)  # fmt: skip
        built(release, bluebird if images else None)
        reason = readiness.not_ready_reasons([release])[release.pk]
        assert refused(live, release) == reason
        if not reason:
            assert refused(uat, release) == ""
        seen.add(reason)
    assert seen == {"", *readiness.REASONS}


def test_both_sides_read_the_same_version_tags():
    assert readiness.STABLE_TAG.pattern == exitmap.VERSION.pattern
