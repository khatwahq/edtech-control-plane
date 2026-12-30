"""Settings, Catalogs (CA1 to CA3): providers, regions and server plans added, edited, ordered, hidden and made
default by ``servers.manage`` holders. Nothing is deleted, no server is changed, and a plan's price is shown to and set
by ``servers.costs`` holders only."""

from __future__ import annotations

import uuid

import pytest
from django.db import IntegrityError, transaction

from audit.models import AuditEvent
from catalogs import services
from catalogs.models import Plan, Provider
from fleet.models import Server

from .conftest import SPECS, URL, add, edit, listed, make_server, refused, sign_in

pytestmark = pytest.mark.django_db

LISTS = ("providers", "regions", "plans", "os_images", "currencies")


def events(outcome: str = "success"):
    return list(AuditEvent.objects.filter(action="catalogs.entry_saved", outcome=outcome).order_by("seq"))


# --- permissions ------------------------------------------------------------------------------------------------------


def test_only_the_currencies_are_seeded(manager):
    body = manager.get(URL).json()
    assert len(body.pop("currencies")) == 6
    assert body == {"providers": [], "regions": [], "plans": [], "os_images": []}


@pytest.mark.parametrize(
    ("held", "status"),
    [("servers.view", 200), ("servers.manage", 200), ("servers.costs", 403), ("clients.manage", 403), (None, 403)],
)
def test_a_server_reader_reads_the_catalogs(clock, held, status):
    actor = sign_in(clock, "reader@example.test", {held: "all"} if held else {})
    assert actor.get(URL).status_code == status


@pytest.mark.parametrize("held", [None, "servers.view", "servers.costs", "clients.manage"])
def test_every_write_is_refused_and_audited_without_servers_manage_before_any_400_or_404(clock, held):
    actor = sign_in(clock, "other@example.test", {held: "all"} if held else {})
    for name in LISTS:
        for method, path in [("post", ""), ("patch", f"{uuid.uuid4()}/"), ("post", "order/")]:
            refused(actor.send(method, f"{URL}{name}/{path}", {"nonsense": 1}), 403, "permission_denied")
    assert len(events("refused")) == 15
    assert events("refused")[0].details == {"refusal": "permission_denied"}


def test_signed_out_gets_nothing(client, db):
    assert client.get(URL).status_code in (401, 403)


def test_the_service_checks_the_permission_again(clock):
    from tests.rbac.conftest import as_request

    actor = sign_in(clock, "plain@example.test", {"servers.view": "all"})
    with pytest.raises(services.Forbidden):
        services.create(actor.user, services.PROVIDERS, values={"name": "A"}, request=as_request(actor.user))
    assert not Provider.objects.exists()  # guard: unscoped-ok: test


# --- the price is a server cost ---------------------------------------------------------------------------------------


def test_the_price_is_absent_without_servers_costs_in_every_answer(clock, manager, buyer):
    provider = add(buyer, "providers", name="Host One")
    plan = add(buyer, "plans", provider=provider["id"], name="VPS 1", **SPECS, monthly_price_minor=500, currency="EUR")
    assert (plan["monthly_price_minor"], plan["currency"]) == (500, "EUR")
    viewer = sign_in(clock, "viewer@example.test", {"servers.view": "all"})
    order = {"items": [{"id": plan["id"], "version": 1}]}
    answers = [
        listed(viewer, "plans")[0],
        listed(manager, "plans")[0],
        edit(manager, "plans", plan, name="VPS 1").json(),
        manager.send("post", f"{URL}plans/order/", order).json()["results"][0],
        refused(edit(manager, "plans", {**plan, "version": 9}, name="X"), 409, "stale_version")["current"],
        add(manager, "plans", provider=provider["id"], name="VPS 2", **SPECS),
    ]
    for answer in answers:
        assert "vcpu" in answer
        assert "monthly_price_minor" not in answer and "currency" not in answer


@pytest.mark.parametrize("price", [{"monthly_price_minor": 500, "currency": "EUR"}, {"monthly_price_minor": None}])
def test_a_price_is_set_only_with_servers_costs(manager, buyer, price):
    provider = add(buyer, "providers", name="Host One")
    body = {"provider": provider["id"], "name": "VPS 1", **SPECS}
    refused(manager.send("post", f"{URL}plans/", {**body, **price}), 403, "permission_denied")
    plan = add(manager, "plans", **body)
    refused(edit(manager, "plans", plan, **price), 403, "permission_denied")
    assert len(events("refused")) == 2
    saved = edit(buyer, "plans", plan, monthly_price_minor=0, currency="USD").json()
    assert (saved["monthly_price_minor"], saved["currency"]) == (0, "USD")
    # a manager without costs edits the rest and the price stays
    assert edit(manager, "plans", saved, vcpu=6).status_code == 200
    (kept,) = listed(buyer, "plans")
    assert (kept["vcpu"], kept["monthly_price_minor"], kept["currency"]) == (6, 0, "USD")
    cleared = edit(buyer, "plans", kept, monthly_price_minor=None, currency=None).json()
    assert (cleared["monthly_price_minor"], cleared["currency"]) == (None, None)


def test_a_price_and_its_currency_come_together(buyer):
    provider = add(buyer, "providers", name="Host One")
    body = {"provider": provider["id"], "name": "VPS 1", **SPECS}
    for price in ({"monthly_price_minor": 500}, {"currency": "EUR"}):
        refused(buyer.send("post", f"{URL}plans/", {**body, **price}), 400, "price_incomplete")
    for price in (
        {"monthly_price_minor": -1, "currency": "EUR"},
        {"monthly_price_minor": 5.5, "currency": "EUR"},
        {"monthly_price_minor": 5, "currency": "eur"},
    ):
        assert buyer.send("post", f"{URL}plans/", {**body, **price}).status_code == 400, price


# --- add and edit -----------------------------------------------------------------------------------------------------


def test_add_edit_and_audit_never_name_or_price(buyer):
    provider = add(buyer, "providers", name="  Host   One ")
    assert provider == {
        "id": provider["id"],
        "name": "Host One",
        "order": 10,
        "is_active": True,
        "is_default": False,
        "version": 1,
        "servers": 0,
    }
    region = add(buyer, "regions", provider=provider["id"], name="North")
    assert region["provider"] == provider["id"]
    plan = add(buyer, "plans", provider=provider["id"], name="VPS 1", **SPECS, monthly_price_minor=777, currency="EUR")
    changed = edit(buyer, "plans", plan, name="VPS One", ram_mb=16384, monthly_price_minor=888).json()
    assert (changed["version"], changed["name"], changed["ram_mb"]) == (2, "VPS One", 16384)
    assert edit(buyer, "plans", changed, name="VPS One").json()["version"] == 2  # nothing changed: no event

    found = events()
    assert [event.details["list"] for event in found] == ["providers", "regions", "plans", "plans"]
    assert found[-1].details == {
        "list": "plans",
        "fields": ["monthly_price_minor", "name", "ram_mb"],
        "created": False,
    }
    assert found[-1].target_type == "catalog_entry" and found[-1].target_id == plan["id"]
    text = str([event.details for event in found])
    assert not any(word in text for word in ("Host", "North", "VPS", "777", "888", "EUR"))


def test_versions_are_checked(manager):
    row = add(manager, "providers", name="Host One")
    refused(manager.send("patch", f"{URL}providers/{row['id']}/", {"name": "B"}), 428, "version_required")
    assert edit(manager, "providers", row, name="Host Two").status_code == 200
    body = refused(edit(manager, "providers", row, name="Host Three"), 409, "stale_version")
    assert body["version"] == 2 and body["current"]["name"] == "Host Two"


def test_names_are_unique_in_their_list_only(manager):
    one, two = (add(manager, "providers", name=name) for name in ("Host One", "Host Two"))
    refused(manager.send("post", f"{URL}providers/", {"name": " host  ONE"}), 409, "name_taken")
    refused(edit(manager, "providers", two, name="HOST ONE"), 409, "name_taken")
    assert edit(manager, "providers", one, name="HOST One").status_code == 200  # its own name, another case
    for provider in (one, two):
        add(manager, "regions", provider=provider["id"], name="North")
    taken = manager.send("post", f"{URL}regions/", {"provider": one["id"], "name": "north"})
    refused(taken, 409, "name_taken")


def test_a_name_only_the_database_finds_taken_is_the_same_refusal(manager, monkeypatch):
    """The database folds a few letters unlike Python: a name the service lets through is still a 409, never a 500."""
    one, two = add(manager, "providers", name="Host One"), add(manager, "providers", name="Host Two")
    region = add(manager, "regions", name="North", provider=one["id"])
    plan = add(manager, "plans", name="Small", provider=one["id"], **SPECS)
    before = [listed(manager, name) for name in ("providers", "regions", "plans")]
    monkeypatch.setattr(services, "_same", lambda value: object())  # Python never finds a clash
    refused(manager.send("post", f"{URL}providers/", {"name": "HOST ONE"}), 409, "name_taken")
    refused(edit(manager, "providers", two, name="host one"), 409, "name_taken")
    for name, row, specs in (("regions", region, {}), ("plans", plan, SPECS)):
        body = {"name": row["name"].upper(), "provider": one["id"], **specs}
        refused(manager.send("post", f"{URL}{name}/", body), 409, "name_taken")
    monkeypatch.undo()
    assert [listed(manager, name) for name in ("providers", "regions", "plans")] == before


def test_bad_input_is_refused(manager):
    one, two = (add(manager, "providers", name=name) for name in ("Host One", "Host Two"))
    region = add(manager, "regions", provider=one["id"], name="North")
    post = f"{URL}regions/"
    refused(manager.send("post", post, {"provider": str(uuid.uuid4()), "name": "X"}), 400, "unknown_provider")
    refused(manager.send("post", f"{URL}providers/", {"name": "x" * 101}), 400, "invalid_name")
    for method, path, body in [
        ("post", post, {"name": "X"}),
        ("post", f"{URL}providers/", {"name": ""}),
        ("post", f"{URL}providers/", {"name": "X", "order": 5}),
        ("post", f"{URL}providers/", {"name": "X", "is_active": "yes"}),
        ("patch", f"{post}{region['id']}/", {"version": 1, "provider": two["id"]}),  # never moved
        ("post", f"{URL}plans/", {"provider": one["id"], "name": "P", **SPECS, "vcpu": 0}),
        ("post", f"{URL}plans/", {"provider": one["id"], "name": "P"}),
        ("post", f"{post}order/", {"items": []}),
    ]:
        assert manager.send(method, path, body).status_code == 400, (path, body)
    assert manager.send("patch", f"{post}{uuid.uuid4()}/", {"version": 1}).status_code == 404


def test_a_list_has_a_limit(manager, monkeypatch):
    monkeypatch.setattr(services, "LIST_MAX", 1)
    add(manager, "providers", name="Host One")
    refused(manager.send("post", f"{URL}providers/", {"name": "Host Two"}), 409, "list_full")


# --- hidden, default, order, no delete --------------------------------------------------------------------------------


def test_an_entry_is_hidden_and_never_deleted(manager):
    row = add(manager, "providers", name="Host One")
    hidden = edit(manager, "providers", row, is_active=False).json()
    assert hidden["is_active"] is False and listed(manager, "providers") == [hidden]
    assert edit(manager, "providers", hidden, is_active=True).json()["is_active"] is True
    for name in LISTS:
        assert manager.send("delete", f"{URL}{name}/{row['id']}/").status_code == 405
        assert manager.send("delete", f"{URL}{name}/").status_code == 405


def test_one_default_per_provider_and_never_a_hidden_one(manager):
    one, two = (add(manager, "providers", name=name) for name in ("Host One", "Host Two"))
    small = add(manager, "plans", provider=one["id"], name="Small", **SPECS, is_default=True)
    large = add(manager, "plans", provider=one["id"], name="Large", **SPECS)
    other = add(manager, "plans", provider=two["id"], name="Small", **SPECS, is_default=True)
    before = len(events())
    assert edit(manager, "plans", large, is_default=True).json()["is_default"] is True
    rows = {row["id"]: row for row in listed(manager, "plans")}
    assert [rows[row["id"]]["is_default"] for row in (small, large, other)] == [False, True, True]
    assert rows[small["id"]]["version"] == 2  # the old default changed too
    assert [event.target_id for event in events()[before:]] == [small["id"], large["id"]]

    large = rows[large["id"]]
    refused(edit(manager, "plans", large, is_active=False), 409, "default_hidden")
    hidden = edit(manager, "plans", large, is_active=False, is_default=False).json()
    refused(edit(manager, "plans", hidden, is_default=True), 409, "default_hidden")
    third = add(manager, "plans", provider=two["id"], name="Third", **SPECS, is_default=True)
    assert [row["id"] for row in listed(manager, "plans") if row["is_default"]] == [third["id"]]


def test_a_reorder_names_one_whole_list(manager):
    one, two = (add(manager, "providers", name=name) for name in ("Host One", "Host Two"))
    a, b, c = (add(manager, "regions", provider=one["id"], name=name) for name in "ABC")
    d = add(manager, "regions", provider=two["id"], name="D")

    def order(*rows):
        items = [{"id": row["id"], "version": row["version"]} for row in rows]
        return manager.send("post", f"{URL}regions/order/", {"items": items})

    for wrong in ((a, b), (a, b, c, d), (a, b, b), ({"id": str(uuid.uuid4()), "version": 1},)):
        refused(order(*wrong), 400, "order_mismatch")
    refused(order(c, b, {**a, "version": 7}), 409, "stale_version")
    before = len(events())
    done = order(c, b, a)
    assert done.status_code == 200
    mine = [row for row in done.json()["results"] if row["provider"] == one["id"]]
    assert [(row["name"], row["version"]) for row in mine] == [("C", 2), ("B", 1), ("A", 2)]
    assert [event.details["fields"] for event in events()[before:]] == [["order"], ["order"]]


def test_regions_and_plans_come_grouped_in_their_providers_order(manager):
    one, two = (add(manager, "providers", name=name) for name in ("Host One", "Host Two"))
    for name in "AB":
        for provider in (one, two):
            add(manager, "regions", provider=provider["id"], name=name)
            add(manager, "plans", provider=provider["id"], name=name, **SPECS)
    items = [{"id": row["id"], "version": row["version"]} for row in (two, one)]
    assert manager.send("post", f"{URL}providers/order/", {"items": items}).status_code == 200
    for name in ("regions", "plans"):
        rows = [(row["provider"], row["name"]) for row in listed(manager, name)]
        assert rows == [(two["id"], "A"), (two["id"], "B"), (one["id"], "A"), (one["id"], "B")]


# --- the use count, and servers untouched -----------------------------------------------------------------------------


def test_the_use_count_matches_the_servers_text(manager):
    one, two = (add(manager, "providers", name=name) for name in ("Host One", "Host Two"))
    for provider in (one, two):
        add(manager, "regions", provider=provider["id"], name="North")
        add(manager, "plans", provider=provider["id"], name="VPS 1", **SPECS)
    make_server(provider="Host One", region="North", plan="VPS 1")
    make_server(provider=" host  one", region="NORTH", plan="Something else")
    make_server(provider="Host Two", region="", plan="vps 1")
    make_server(provider="", region="North", plan="VPS 1")
    make_server(provider="Host One", region="North", plan="VPS 1", archived_at="2026-01-01T00:00:00Z")
    body = manager.get(URL).json()
    assert {name: [row["servers"] for row in body[name]] for name in LISTS} == {
        "providers": [2, 1],
        "regions": [2, 0],
        "plans": [1, 1],
        "os_images": [],
        "currencies": [None] * 6,  # not counted, never 0
    }


def test_no_catalog_write_changes_a_server(manager):
    server = make_server(provider="Host One", region="North", plan="VPS 1", vcpu=2, ram_mb=4096, disk_gb=50)
    before = Server.objects.filter(pk=server.pk).values().get()  # guard: unscoped-ok: test
    answer = manager.get(f"/api/servers/{server.pk}/").json()
    provider = add(manager, "providers", name="Host One")
    plan = add(manager, "plans", provider=provider["id"], name="VPS 1", **SPECS)
    assert edit(manager, "plans", plan, vcpu=16, is_active=False).json()["servers"] == 1
    renamed = edit(manager, "providers", provider, name="Host Uno").json()
    assert renamed["servers"] == 0  # the server keeps the old name
    assert Server.objects.filter(pk=server.pk).values().get() == before  # guard: unscoped-ok: test
    assert manager.get(f"/api/servers/{server.pk}/").json() == answer


# --- the database keeps the rules too ---------------------------------------------------------------------------------


def test_the_database_refuses_a_broken_entry(db):
    provider = Provider.objects.create(name="Host One", order=10, is_default=True)
    plan = {"provider": provider, "order": 10, **SPECS}
    for model, fields in [
        (Provider, {"name": "host one", "order": 20}),
        (Provider, {"name": "Host Two", "order": 20, "is_default": True}),
        (Provider, {"name": "Host Two", "order": 20, "is_default": True, "is_active": False}),
        (Plan, {**plan, "name": "P", "monthly_price_minor": 5}),
        (Plan, {**plan, "name": "P", "currency": "EUR"}),
        (Plan, {**plan, "name": "P", "vcpu": 0}),
    ]:
        with pytest.raises(IntegrityError), transaction.atomic():
            model.objects.create(**fields)


def test_os_images_are_one_list_of_no_provider_and_count_the_servers_that_name_them(manager):
    first = add(manager, "os_images", name="  Ubuntu   24.04 ", is_default=True)
    second = add(manager, "os_images", name="Ubuntu 22.04")
    assert first["name"] == "Ubuntu 24.04" and "provider" not in first
    refused(manager.send("post", f"{URL}os_images/", {"name": "ubuntu 24.04"}), 409, "name_taken")
    refused(edit(manager, "os_images", first, is_active=False), 409, "default_hidden")
    assert edit(manager, "os_images", second, is_default=True).json()["is_default"]
    make_server(os="ubuntu 24.04")
    now = {row["name"]: row for row in listed(manager, "os_images")}
    assert (now["Ubuntu 24.04"]["servers"], now["Ubuntu 22.04"]["servers"]) == (1, 0)
    assert not now["Ubuntu 24.04"]["is_default"]  # the new default cleared the old one
    order = [{"id": row["id"], "version": row["version"]} for row in reversed(listed(manager, "os_images"))]
    answer = manager.send("post", f"{URL}os_images/order/", {"items": order})
    assert [row["name"] for row in answer.json()["results"]] == ["Ubuntu 22.04", "Ubuntu 24.04"]
