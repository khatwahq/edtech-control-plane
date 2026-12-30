"""The wizard's 12 steps: progress from the checks, and the place a person left (PUT /api/onboarding/<id>/step/)."""

import json
from importlib import import_module
from types import SimpleNamespace

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from audit.models import AuditEvent
from cloudflare import dns
from cloudflare.models import DomainSetup
from deployments.models import ServerPrepare
from fleet.models import AccessKey, ClientContact, Server
from monitoring.models import ProviderInstance, ProviderSync, ServerHealth
from onboarding import readiness, services
from onboarding.models import OPTIONAL_STEPS, STEP_KEYS, STEPS, Onboarding
from releases.models import Release

from .conftest import (
    ONBOARDER,
    URL,
    detail_url,
    finish_brand,
    good_values,
    make_client,
    save_brand,
    sign_in,
    start,
    upload_required_assets,
)
from .test_readiness import FINGERPRINT, add_contract, add_payment, owner_of

pytestmark = pytest.mark.django_db

ALL_READS = {**ONBOARDER, "finance.view": "all", "clients.view": "all", "servers.provider": "all", "deploy.uat": "all"}


def leave_at(actor, draft, step, version=None):
    version = draft["version"] if version is None else version
    return actor.send("put", f"{detail_url(draft)}step/", {"version": version, "step": step})


def states(draft):
    return {step["key"]: (step["state"], step["checked"]) for step in draft["steps"]}


def test_the_steps_are_the_checks():
    assert tuple(step for step, _ in readiness.CHECKS) == STEP_KEYS
    assert len(STEPS) == 13 and OPTIONAL_STEPS == ("video",)
    assert readiness.step_keys() == tuple(key for key in STEP_KEYS if key != "video")  # off by default: 12
    batched = set(readiness._DONE) | set(readiness._REGISTERED) | {"brand"}
    assert set(STEP_KEYS) == batched
    assert all(len(key) <= Onboarding._meta.get_field("current_step").max_length for key in STEP_KEYS)


def test_a_wizard_is_left_and_resumed(clock):
    actor = sign_in(clock, "one@example.test", ONBOARDER)
    draft = start(actor)
    assert draft["resume_step"] == "client"

    kept = leave_at(actor, draft, "domain")
    assert kept.status_code == 200, kept.content
    kept = kept.json()
    assert (kept["resume_step"], kept["version"]) == ("domain", draft["version"] + 1)
    assert states(kept)["domain"] == ("current", True)
    assert [state for state, _ in states(kept).values()].count("current") == 1
    assert kept["steps_done"] == 0  # being on a step does nothing for it
    assert kept["brand"] == draft["brand"]
    # a colleague, another day
    other = sign_in(clock, "two@example.test", ONBOARDER)
    assert other.get(detail_url(draft)).json()["resume_step"] == "domain"
    assert other.get(URL).json()["results"][0]["resume_step"] == "domain"

    event = AuditEvent.objects.filter(action="onboarding.step_kept").get()
    assert (event.target_id, event.details) == (draft["id"], {"step": "domain"})
    # the same place again writes nothing
    again = leave_at(actor, kept, "domain")
    assert (again.status_code, again.json()["version"]) == (200, kept["version"])
    assert AuditEvent.objects.filter(action="onboarding.step_kept").count() == 1


def test_a_place_that_is_done_meanwhile_gives_way_to_the_first_open_step(clock):
    actor = sign_in(clock, "one@example.test", ONBOARDER)
    client = make_client()
    draft = start(actor, client)
    leave_at(actor, draft, "server")
    Server.objects.create(label="srv-one", client=client, address="192.0.2.10")
    got = actor.get(detail_url(draft)).json()
    assert states(got)["server"] == ("done", True)
    assert got["resume_step"] == "client" and states(got)["client"][0] == "current"


def test_a_step_not_known_to_the_reader_can_be_the_place_and_is_never_done(clock):
    actor = sign_in(clock, "one@example.test", ONBOARDER)  # no Owner: Prepare's state is hidden
    got = leave_at(actor, start(actor), "prepare").json()
    assert got["resume_step"] == "prepare"
    assert states(got)["prepare"] == ("current", False)


def test_the_company_wide_steps_are_done_for_every_client_at_once(clock, settings):
    actor = sign_in(clock, "one@example.test", ONBOARDER)
    draft = start(actor)
    assert not {states(draft)[step][0] for step in ("team_access", "recovery_key")} & {"done"}
    settings.ENV_BACKUP_RECIPIENT = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" + "A" * 43
    AccessKey.objects.create(  # guard: unscoped-ok: test
        name="Sara", public_line="ssh-ed25519 AAAA", fingerprint="SHA256:" + "A" * 43, added_by=actor.user
    )
    got = states(actor.get(detail_url(draft)).json())
    assert got["team_access"] == ("done", True) and got["recovery_key"] == ("done", True)


@pytest.mark.parametrize("step", ["package", "support", "live", "video", "", None, 3, ["brand"], {"a": 1}])
def test_only_the_12_steps_can_be_kept(clock, step):
    actor = sign_in(clock, "one@example.test", ONBOARDER)
    draft = start(actor)
    refused = leave_at(actor, draft, step)
    assert (refused.status_code, refused.json()["code"]) == (400, "unknown_step")
    assert actor.get(detail_url(draft)).json() == draft


def test_keeping_a_step_needs_the_current_version(clock):
    actor = sign_in(clock, "one@example.test", ONBOARDER)
    draft = start(actor)
    missing = actor.send("put", f"{detail_url(draft)}step/", {"step": "brand"})
    assert (missing.status_code, missing.json()["code"]) == (428, "version_required")
    saved = save_brand(actor, draft, {"name_primary": "Sample Draft"}).json()
    stale = leave_at(actor, draft, "server")
    assert (stale.status_code, stale.json()["code"]) == (409, "stale_version")
    assert stale.json()["current"] == saved
    assert not AuditEvent.objects.filter(action="onboarding.step_kept").exists()


def test_brand_work_is_the_place_and_finishing_it_moves_on(clock):
    actor = sign_in(clock, "one@example.test", ONBOARDER)
    saved = save_brand(actor, start(actor), good_values()).json()
    assert saved["resume_step"] == "brand"
    finished = finish_brand(actor, upload_required_assets(actor, saved)).json()
    assert states(finished)["brand"] == ("done", True)
    assert (finished["steps_done"], finished["resume_step"]) == (1, "client")


def test_what_a_person_may_not_know_is_neither_done_nor_open(clock):
    teller = sign_in(clock, "teller@example.test", {**ONBOARDER, "finance.view": "all"})
    plain = sign_in(clock, "plain@example.test", ONBOARDER)
    client = make_client()
    draft = start(teller, client)
    ClientContact.objects.create(client=client, name="Sample Person", phone="+20 100 000 0001")
    add_contract(client, owner_of(draft))
    seen = teller.get(detail_url(draft)).json()
    assert states(seen)["contract"] == ("done", True)
    assert (seen["steps_done"], seen["resume_step"]) == (2, "payment")
    hidden = plain.get(detail_url(draft)).json()
    assert states(hidden)["contract"] == states(hidden)["payment"] == ("next", False)
    assert (hidden["steps_done"], hidden["resume_step"]) == (1, "server")


def _world(draft_owner, clients):
    """Eight clients, each further on (or wrong in another way) than the one before."""
    now = timezone.now()
    ProviderSync.objects.create(pk=1, outcome="ok", succeeded_at=now)
    _, _, money, server, prepared, left, running, wrong = clients
    for client in clients[1:]:
        ClientContact.objects.create(client=client, name="Sample Person", email="person@example.test")
    for client in clients[2:]:
        add_contract(client, draft_owner, number=f"C-{client.slug}")
        add_payment(client, draft_owner)
    add_payment(money, draft_owner, "refund")
    made = {}
    for n, client in enumerate(clients[3:], start=1):
        address = f"93.184.216.{n}"
        made[client.slug] = Server.objects.create(
            label=f"srv-{n}", client=client, address=address, ssh_host_key_fingerprint="SHA256:" + str(n) * 43
        )
        ProviderInstance.objects.create(
            instance_id=n, name=f"vmi-{n}", status="running", ipv4=address, fetched_at=now
        )  # fmt: skip
        client.domain = f"{client.slug}.example.test"
        client.save(update_fields=["domain"])
        record = [{"type": "A", "content": address, "proxied": False}]
        DomainSetup.objects.create(  # guard: unscoped-ok: test
            client=client, domain=client.domain, zone_id=str(n) * 32, zone_status="active",
            records_checked_at=now, observed=dict.fromkeys(dns.NAMES, record),
        )  # fmt: skip
    release = Release.objects.create(tag="v1.2.3", commit_sha="a" * 40, published_at=now)

    def prepare(client, state):
        ServerPrepare.objects.create(  # guard: unscoped-ok: test
            server=made[client.slug], client=client, release=release, requested_by=draft_owner, state=state
        )

    for client, state in ((prepared, "ok"), (left, "key_left"), (running, "ok")):
        prepare(client, "failed")
        prepare(client, state)
    prepare(server, "ok")
    prepare(server, "failed")  # the newest one decides
    ServerHealth.objects.create(server=made[running.slug], current={"detail": {"release": {"version": "v1.2.3"}}})
    ServerHealth.objects.create(server=made[left.slug], current={"detail": {"release": {"version": "nonsense"}}})
    # the last one: a second server on the first one's address and key, records that point elsewhere
    Server.objects.filter(pk=made[wrong.slug].pk).update(
        address="93.184.216.1", ssh_host_key_fingerprint=FINGERPRINT, status="ready"
    )
    Onboarding.objects.filter(client=running).update(brand_done_at=now)  # guard: unscoped-ok: test


NAMES = ("empty", "contact", "money", "server", "prepared", "left", "running", "wrong")


@pytest.mark.parametrize("who", ["owner", "reads", "plain"])
def test_progress_says_exactly_what_the_checks_say(clock, who):
    boss = sign_in(clock, "boss@example.test", owner=True)
    clients = [make_client(f"{name}-co", name) for name in NAMES]
    rows = [Onboarding.objects.create(client=client, created_by=boss.user) for client in clients]
    _world(boss.user, clients)
    actor = {
        "owner": lambda: boss,
        "reads": lambda: sign_in(clock, "reads@example.test", ALL_READS),
        "plain": lambda: sign_in(clock, "plain@example.test", ONBOARDER),
    }[who]()

    expected = {}
    for row in rows:
        checks = actor.get(f"{URL}{row.pk}/checks/").json()["results"]
        meaning = {item["step"]: {"ok": True, "off": None}.get(item["status"], False) for item in checks}
        expected[str(row.pk)] = meaning
    listed = {item["id"]: item for item in actor.get(URL).json()["results"]}
    for row in rows:
        want = expected[str(row.pk)]
        steps = actor.get(detail_url({"id": row.pk})).json()["steps"]
        assert {s["key"]: s["state"] == "done" for s in steps} == {k: v is True for k, v in want.items()}, (
            row.client.name
        )
        assert {s["key"]: s["checked"] for s in steps} == {k: v is not None for k, v in want.items()}
        assert listed[str(row.pk)]["steps_done"] == sum(v is True for v in want.values())
    if who == "owner":  # the scenarios are not all the same
        done = [sum(v is True for v in expected[str(row.pk)].values()) for row in rows]
        assert done[0] == 0 and done[1] == 1 and max(done) == done[NAMES.index("running")] == 10, done
        assert expected[str(rows[NAMES.index("left")].pk)]["prepare"] is False
        assert expected[str(rows[NAMES.index("server")].pk)]["prepare"] is False
        assert expected[str(rows[NAMES.index("prepared")].pk)]["prepare"] is True


def test_the_list_costs_the_same_for_any_number_of_rows(clock):
    boss = sign_in(clock, "boss@example.test", owner=True)
    clients = [make_client(f"{name}-co", name) for name in NAMES]
    for client in clients:
        Onboarding.objects.create(client=client, created_by=boss.user)
    _world(boss.user, clients)

    def queries():
        with CaptureQueriesContext(connection) as captured:
            assert boss.get(URL).status_code == 200
        return len(captured)

    many = queries()
    Onboarding.objects.exclude(client__slug="running-co").delete()  # guard: unscoped-ok: test
    assert queries() == many


def test_an_unknown_kept_step_counts_as_none():
    progress = dict.fromkeys(STEP_KEYS, False)
    assert services.resume_step(SimpleNamespace(current_step="a_later_release"), progress) == "client"
    done = dict.fromkeys(STEP_KEYS, True)
    assert services.resume_step(SimpleNamespace(current_step="brand"), done) is None


# --- the migration from the old 10 steps ----------------------------------------------------------------------------

BEFORE = [("onboarding", "0002_brand_edit")]
AFTER = [("onboarding", "0003_onboarding_current_step")]
TYPED = {"name_primary": "Sample Draft", "legal_name": "Sample Draft LLC"}


def _migrate(targets):
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(targets)
    executor.loader.build_graph()
    return executor.loader.project_state(targets).apps


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_wizards_in_progress_keep_everything_and_the_old_release_still_works():
    latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
    others = [node for node in latest if node[0] != "onboarding"]
    old = _migrate([*others, *BEFORE])
    try:
        OldClient, OldRow = old.get_model("fleet", "Client"), old.get_model("onboarding", "Onboarding")
        made = {
            slug: OldRow.objects.create(
                client=OldClient.objects.create(slug=slug, name=slug, kind="customer"), brand=TYPED, version=7, **done
            )
            for slug, done in (("open-co", {}), ("done-co", {"brand_done_at": timezone.now()}))
        }
        OldAsset = old.get_model("onboarding", "OnboardingAsset")
        OldAsset.objects.create(onboarding=made["open-co"], role="logo", suffix=".png", content=b"x", size=1)
        fields = [field.attname for field in OldRow._meta.concrete_fields]
        before = {row["id"]: row for row in OldRow.objects.values(*fields)}

        new = _migrate([*others, *AFTER])
        NewRow = new.get_model("onboarding", "Onboarding")
        assert {row["id"]: row for row in NewRow.objects.values(*fields)} == before  # updated_at and version too
        places = dict(NewRow.objects.values_list("client__slug", "current_step"))
        assert places == {"open-co": "brand", "done-co": ""}
        assert new.get_model("onboarding", "OnboardingAsset").objects.count() == 1
        # safe to run again: a place chosen since is kept
        NewRow.objects.filter(client__slug="open-co").update(current_step="domain")
        with connection.schema_editor() as editor:
            import_module("onboarding.migrations.0003_onboarding_current_step").keep_place(new, editor)
        assert NewRow.objects.get(client__slug="open-co").current_step == "domain"

        # a rollback of the code only: the old release's model reads, changes and starts wizards on the new table
        row = OldRow.objects.get(pk=made["open-co"].pk)
        row.brand = {**TYPED, "team_name": "Sample team"}
        row.save()
        OldRow.objects.create(client=OldClient.objects.create(slug="later-co", name="later", kind="customer"))
        after = dict(NewRow.objects.values_list("client__slug", "current_step"))
        assert after == {"open-co": "domain", "done-co": "", "later-co": ""}

        # and the migration can be taken back without losing what was typed
        older = _migrate([*others, *BEFORE]).get_model("onboarding", "Onboarding")
        assert json.loads(json.dumps(older.objects.get(client__slug="open-co").brand))["team_name"] == "Sample team"
        assert older.objects.count() == 3
    finally:
        _migrate(latest)
