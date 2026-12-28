"""GET /api/audit/ as the audit page reads it: search, the action list, the actor's name, and the target's name only
for a reader who may see that object."""

from __future__ import annotations

import uuid

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from audit import catalog, targets
from audit import services as audit
from audit.models import AuditEvent
from deployments.models import DeployJob, Deployment
from features.models import Package
from tests.accounts.conftest import make_user
from tests.crm.conftest import make_prospect
from tests.fleet.conftest import make_client, make_release, make_server
from tests.rbac.conftest import make_role, sign_in

pytestmark = pytest.mark.django_db
URL = "/api/audit/"
ACTIONS = "/api/audit/actions/"


def _event(target_type: str, target_id, actor=audit.HOST) -> None:
    audit.record("auth.signed_out", actor=actor, target_type=target_type, target_id=target_id)


def _names(actor, query: str = "action=auth.signed_out") -> dict:
    response = actor.get(f"{URL}?{query}")
    assert response.status_code == 200, response.content
    return {(e["target_type"], e["target_id"]): e["target_name"] for e in response.json()["results"]}


@pytest.fixture
def objects(owner):
    """One object of every named type, each with an event about it: ``{type: (id, name)}``."""
    client = make_client(name="Bluebird Tutors")
    server = make_server(label="bluebird-1", client=client)
    release = make_release("v3.1.4")
    job = DeployJob.objects.create(client=client, release=release, requested_by=owner.user, reason="a test")
    deployment = Deployment.objects.create(
        job=job, client=client, server=server, release=release, stage="uat", kind=Deployment.Kind.FIRST
    )
    role = make_role({"audit.view": "all"}, name="Night auditors")
    package = Package.objects.create(name="Starter")
    prospect = make_prospect(owner.user, name="Orchid Study Hub")
    named = {
        "client": (client.pk, "Bluebird Tutors"),
        "server": (server.pk, "bluebird-1"),
        "deployment": (deployment.pk, "bluebird-1"),
        "release": (release.pk, "v3.1.4"),
        "role": (role.pk, "Night auditors"),
        "package": (package.pk, "Starter"),
        "prospect": (prospect.pk, "Orchid Study Hub"),
        "staff_user": (owner.user.pk, owner.user.name),
    }
    for kind, (pk, _) in named.items():
        _event(kind, pk)
    return named


# --- the target's name -----------------------------------------------------------------------------------------------


def test_every_named_type_is_covered_here(objects):
    assert set(objects) == set(targets.NAMED)


def test_an_owner_reads_every_name(owner, objects):
    assert _names(owner) == {(kind, str(pk)): name for kind, (pk, name) in objects.items()}


def test_audit_view_alone_names_no_target_and_leaks_no_name(clock, objects):
    reader = sign_in(clock, "auditor@example.test", {"audit.view": "all"})
    response = reader.get(f"{URL}?action=auth.signed_out")
    assert {e["target_name"] for e in response.json()["results"]} == {None}
    for name in ("Bluebird", "bluebird-1", "Orchid", "Night auditors", "Starter", "v3.1.4"):
        assert name not in response.content.decode()


@pytest.mark.parametrize(
    ("held", "seen"),
    [
        ({"clients.view": "all"}, {"client"}),
        ({"servers.view": "all"}, {"server"}),
        ({"servers.set_host_key": "all"}, {"server"}),
        ({"releases.view": "all"}, {"release"}),
        ({"users.view": "all"}, {"staff_user", "role"}),
        ({"features.manage": "all"}, {"package"}),
        ({"crm.view": "all"}, {"prospect"}),
        ({"deploy.uat": "all"}, set()),  # a deployment needs its client too
        ({"deploy.uat": "all", "clients.view": "all"}, {"deployment", "client"}),
        ({"servers.costs": "all"}, set()),
    ],
)
def test_each_permission_names_only_its_own_objects(clock, objects, held, seen):
    reader = sign_in(clock, "some@example.test", {"audit.view": "all", **held})
    assert {kind for (kind, _), name in _names(reader).items() if name is not None} == seen


def test_a_prospect_is_named_at_the_readers_scope(clock, owner):
    reader = sign_in(clock, "sales@example.test", {"audit.view": "all", "crm.view": "own"})
    mine = make_prospect(owner.user, assignee=reader.user, name="Mine")
    other = make_prospect(owner.user, assignee=owner.user, name="Not mine")
    for prospect in (mine, other):
        _event("prospect", prospect.pk)
    assert _names(reader) == {("prospect", str(mine.pk)): "Mine", ("prospect", str(other.pk)): None}


def test_readers_always_see_their_own_name_as_a_target(clock, owner):
    reader = sign_in(clock, "self@example.test", {"audit.view": "all"})
    _event("staff_user", reader.user.pk)
    _event("staff_user", owner.user.pk)
    names = _names(reader)
    assert names["staff_user", str(reader.user.pk)] == reader.user.name
    assert names["staff_user", str(owner.user.pk)] is None


def test_a_missing_row_an_odd_id_and_another_type_have_no_name(owner):
    gone = uuid.uuid4()
    _event("client", gone)
    _event("client", "not-an-id")
    _event("client", None)
    _event("invoice", gone)
    assert _names(owner) == {
        ("client", str(gone)): None, ("client", "not-an-id"): None, ("client", ""): None, ("invoice", str(gone)): None,
    }  # fmt: skip


def test_the_names_cost_no_query_per_event(owner):
    def queries() -> int:
        with CaptureQueriesContext(connection) as seen:
            assert None not in _names(owner).values()
        return len(seen)

    def add(count: int) -> None:
        for _ in range(count):
            client = make_client()
            person, _secret = make_user(f"{client.slug}@example.test", with_totp=False)
            _event("client", client.pk, actor=owner.user)
            _event("server", make_server(client=client).pk, actor=person)

    add(1)
    one = queries()
    add(6)
    assert queries() == one


# --- the actor's name ------------------------------------------------------------------------------------------------


def test_the_actors_name_is_todays_and_the_stored_event_does_not_change(clock, owner):
    reader = sign_in(clock, "reader@example.test", {"audit.view": "all"})
    _event("", None, actor=owner.user)
    _event("", None)  # the host
    stored = list(AuditEvent.objects.order_by("seq").values())
    owner.user.name = "A New Name"
    owner.user.save(update_fields=["name"])
    rows = reader.get(f"{URL}?action=auth.signed_out").json()["results"]
    assert [(e["actor_label"], e["actor_name"]) for e in rows] == [
        ("host", None),
        (owner.user.email, "A New Name"),
    ]
    assert list(AuditEvent.objects.order_by("seq").values()) == stored
    assert audit.verify_chain().ok


# --- search ----------------------------------------------------------------------------------------------------------


def _found(actor, text: str) -> set[str]:
    response = actor.client.get(URL, {"search": text})
    assert response.status_code == 200, response.content
    return {e["action"] for e in response.json()["results"]}


def test_search_finds_the_label_the_action_the_actor_and_the_target_id(clock, owner):
    reader = sign_in(clock, "reader@example.test", {"audit.view": "all"})
    target = uuid.uuid4()
    audit.record("roles.deleted", actor=audit.HOST, target_type="role", target_id=target)
    audit.record("users.reinvited", actor=owner.user, target_type="staff_user", target_id=uuid.uuid4())
    assert _found(reader, "ROLE del") == {"roles.deleted"}  # the label, in any case
    assert _found(reader, "deactivated staff user invited") == {"users.reinvited"}
    assert _found(reader, "users.rei") == {"users.reinvited"}  # the key
    assert _found(reader, f" {str(target)[:13]} ") == {"roles.deleted"}  # a part of the id
    assert "users.reinvited" in _found(reader, owner.user.email)
    assert _found(reader, "%") == set() and _found(reader, "no such thing") == set()
    # it narrows the other filters, and an empty search is no filter
    both = reader.client.get(URL, {"search": "users.rei", "outcome": "refused"}).json()["results"]
    assert both == []
    assert len(reader.client.get(URL, {"search": " "}).json()["results"]) == AuditEvent.objects.count()
    for bad in ("x" * 101, "a\x00b"):
        assert reader.client.get(URL, {"search": bad}).status_code == 400


def test_search_is_widened_by_the_actions_whose_words_match_in_the_readers_language(clock, owner):
    reader = sign_in(clock, "reader@example.test", {"audit.view": "all"})
    audit.record("roles.deleted", actor=audit.HOST, target_type="role", target_id=uuid.uuid4())
    audit.record("users.reinvited", actor=audit.HOST, target_type="staff_user", target_id=uuid.uuid4())

    def found(**params) -> set[str]:
        response = reader.client.get(URL, params)
        assert response.status_code == 200, response.content
        return {e["action"] for e in response.json()["results"]}

    assert found(search="دور") == set()
    assert found(search="دور", search_action="roles.deleted,roles.created") == {"roles.deleted"}
    # beside the search, never without it, and always inside the other filters
    assert {"roles.deleted", "users.reinvited"} <= found(search_action="roles.deleted")
    assert found(search="دور", search_action="roles.deleted", outcome="refused") == set()
    every = ",".join(action.key for action in catalog.actions())
    for bad in ("no.such", "roles.deleted,no.such", every):
        assert reader.client.get(URL, {"search": "دور", "search_action": bad}).status_code == 400


def test_the_area_filter_covers_every_action_once(clock, owner):
    reader = sign_in(clock, "reader@example.test", {"audit.view": "all"})
    recorded = {
        "people": "roles.deleted", "clients": "clients.archived", "leads": "crm.prospect_updated",
        "money": "finance.settings_changed", "servers": "servers.archived", "releases": "release.withdraw",
        "features": "features.key_retired", "ai": "aireviewer.provider_tested", "other": "alert.acknowledged",
    }  # fmt: skip
    assert set(recorded) == {*catalog.AREAS, catalog.OTHER}
    for action in recorded.values():
        audit.record(action, actor=audit.HOST)
    for area, action in recorded.items():
        rows = reader.client.get(URL, {"area": area}).json()["results"]
        assert action in {e["action"] for e in rows}
        assert {catalog.area_of(e["action"]) for e in rows} == {area}
    words = [word for area in catalog.AREAS.values() for word in area]
    assert len(words) == len(set(words)) and set(words) <= {a.key.partition(".")[0] for a in catalog.actions()}
    # with one action too: both hold
    assert reader.client.get(URL, {"area": "money", "action": "roles.deleted"}).json()["results"] == []
    assert reader.client.get(URL, {"area": "everything"}).status_code == 400


def test_search_stays_in_the_readers_scope_and_never_confirms_a_hidden_name(clock, owner):
    client = make_client(name="Bluebird Tutors")
    _event("client", client.pk, actor=owner.user)
    everyone = sign_in(clock, "all@example.test", {"audit.view": "all"})
    assert _found(everyone, "Bluebird") == set()
    assert _found(everyone, str(client.pk)) == {"auth.signed_out"}
    mine = sign_in(clock, "mine@example.test", {"audit.view": "own"})
    assert _found(mine, str(client.pk)) == set()


def test_search_finds_a_name_only_for_a_reader_who_is_shown_it(clock, owner, objects):
    everyone = sign_in(clock, "all@example.test", {"audit.view": "all"})

    def targets_of(actor, text: str) -> set[str]:
        return {e["target_type"] for e in actor.client.get(URL, {"search": text}).json()["results"]}

    for kind, (_, name) in objects.items():
        assert kind in targets_of(owner, name[1:].upper()), kind  # a part of it, in any case
        if kind != "staff_user":
            assert targets_of(everyone, name) == set(), kind
    clients = sign_in(clock, "clients@example.test", {"audit.view": "all", "clients.view": "all"})
    assert targets_of(clients, "bluebird") == {"client"}  # not the server or the deployment of that name
    own_leads = sign_in(clock, "sales@example.test", {"audit.view": "all", "crm.view": "own"})
    assert targets_of(own_leads, "Orchid") == set()  # a lead of someone else


def test_search_finds_the_persons_name_an_invoice_number_and_a_release_tag(clock, owner):
    reader = sign_in(clock, "reader@example.test", {"audit.view": "all"})
    owner.user.name = "Salma Nabil"
    owner.user.save(update_fields=["name"])
    audit.record("roles.deleted", actor=owner.user, target_type="role", target_id=uuid.uuid4())
    audit.record("finance.invoice_voided", actor=audit.HOST, details={"number": "KH-2026-0042"})
    assert "roles.deleted" in _found(reader, "salma")
    assert _found(reader, "2026-0042") == {"finance.invoice_voided"}
    mine = sign_in(clock, "mine@example.test", {"audit.view": "own"})
    assert _found(mine, "salma") == set()


# --- the action list -------------------------------------------------------------------------------------------------


def test_the_action_list_is_the_catalog(clock):
    reader = sign_in(clock, "reader@example.test", {"audit.view": "own"})
    rows = reader.get(ACTIONS).json()["results"]
    assert rows == [{"key": a.key, "label": a.label, "legacy": a.legacy} for a in catalog.actions()]
    assert all(row["label"] and row["label"] != row["key"] for row in rows)
    assert reader.get(f"{URL}?action={rows[0]['key']}").status_code == 200


def test_the_action_list_needs_audit_view_and_only_reads(clock, client):
    assert client.get(ACTIONS).status_code in (401, 403)
    other = sign_in(clock, "other@example.test", {"users.view": "all"})
    assert other.get(ACTIONS).status_code == 403
    reader = sign_in(clock, "reader@example.test", {"audit.view": "all"})
    assert reader.send("post", ACTIONS, {}).status_code == 405
