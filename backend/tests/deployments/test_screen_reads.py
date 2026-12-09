"""The read-only fields the deploy screen (PR 3g) needs: the releases a client may receive, and the client and job of
each deployment (its name, the slug the requester types, who asked and why). Nothing here writes."""

from __future__ import annotations

from deployments import prechecks
from fleet.models import Client

from .conftest import ask, make_client, mirrored, sign_in
from .conftest import make_release as new_release


def _tags(response) -> list[str]:
    assert response.status_code == 200, response.content
    return [row["tag"] for row in response.json()["eligible_releases"]]


def test_the_client_deployments_answer_lists_the_releases_it_may_receive(deployer, world):
    newer = new_release("v1.2.0", mirror_state="mirrored")
    mirrored(newer, world.client)
    for tag, fields in (
        ("v1.3.0", {"mirror_state": ""}),  # not in the panel's registry
        ("v1.4.0", {"mirror_state": "mirrored", "withdrawn": True}),
        ("v1.5.0", {"mirror_state": "mirrored", "integrity_alert": True}),
        ("v1.6.0-rc.1", {"mirror_state": "mirrored", "prerelease": True}),
    ):
        mirrored(new_release(tag, **fields), world.client)
    new_release("v1.7.0", mirror_state="mirrored")  # mirrored, but no image built for this client
    response = deployer.get(f"/api/clients/{world.client.pk}/deployments/")
    assert _tags(response) == ["v1.2.0", "v1.1.0"]  # v1.0.0 has no image built for this client either
    assert set(response.json()["eligible_releases"][0]) == {"id", "tag", "published_at"}


def test_the_pin_and_the_client_checks_narrow_the_list(deployer, world):
    newer = new_release("v1.2.0", mirror_state="mirrored")
    mirrored(newer, world.client)
    Client.objects.filter(pk=world.client.pk).update(pinned_release=world.release)
    assert _tags(deployer.get(f"/api/clients/{world.client.pk}/deployments/")) == ["v1.1.0"]
    Client.objects.filter(pk=world.client.pk).update(status=Client.Status.SUSPENDED)
    assert _tags(deployer.get(f"/api/clients/{world.client.pk}/deployments/")) == []


def test_a_customer_client_lists_every_release_that_passes_the_other_checks(deployer, world):
    """No staging gate (decision 39): a customer lists a release no internal client has verified."""
    customer = make_client(kind=Client.Kind.CUSTOMER, slug="client-b", domain="client-b.example.com")
    mirrored(world.release, customer)
    newer = new_release("v1.2.0", mirror_state="mirrored")
    mirrored(newer, customer)
    new_release("v1.3.0", mirror_state="mirrored")  # no image built for this customer: still not listed
    mirrored(new_release("v1.4.0", mirror_state="mirrored", withdrawn=True), customer)  # withdrawn: not listed
    assert _tags(deployer.get(f"/api/clients/{customer.pk}/deployments/")) == ["v1.2.0", "v1.1.0"]
    assert [r.tag for r in prechecks.eligible_releases(customer)] == ["v1.2.0", "v1.1.0"]
    Client.objects.filter(pk=customer.pk).update(pinned_release=world.release)
    assert _tags(deployer.get(f"/api/clients/{customer.pk}/deployments/")) == ["v1.1.0"]


def test_the_list_needs_a_deploy_reader(world, clock):
    reader = sign_in(clock, "reader@example.test", {"clients.view": "all", "servers.view": "all"})
    assert reader.get(f"/api/clients/{world.client.pk}/deployments/").status_code == 403


def test_a_deployment_names_its_client_and_job(deployer, clock, world, fake):
    response = ask(deployer, clock, world)
    assert response.status_code == 202, response.content
    row = response.json()["deployments"][0]
    assert (row["client_name"], row["client_slug"]) == (world.client.name, "client-a")
    assert (row["requested_by"], row["reason"]) == ("deployer@example.test", "monthly update")
    detail = deployer.get(f"/api/deployments/{row['id']}/").json()
    assert detail["client_slug"] == "client-a" and detail["requested_by"] == "deployer@example.test"
    listed = deployer.get("/api/deployments/").json()["results"]
    assert [(r["id"], r["client_name"], r["reason"]) for r in listed] == [
        (row["id"], world.client.name, "monthly update")
    ]
