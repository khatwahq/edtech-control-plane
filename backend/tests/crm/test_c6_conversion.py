"""The conversion of a prospect to a client (phase 4 PR C6; docs/design/crm.md §3, §9.3): the endpoint, its
permissions, every refusal, a taken slug writing nothing, the contact copied or not (WhatsApp when there is no
phone), the audit (ids only), the registry sync (faked), the lock order, two requests at once, the database's own
guards, and "Sales history" (the prospect by its client). All data is invented."""

from __future__ import annotations

import re
import threading

import pytest
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from audit.models import AuditEvent
from crm import services
from crm.exceptions import Conflict, StaleVersion
from crm.models import Prospect, ProspectActivity
from fleet import services as fleet
from fleet.models import Client, ClientContact
from tests.accounts.test_review_blockers import _run_named
from tests.rbac.conftest import as_request
from tests.rbac.test_staff_races import RACE, _join, _lock_waiters, _wait_until

from .conftest import LEAD, SALES, error_of, fresh, make_followup, make_prospect, phone, sign_in, staff, version_of

pytestmark = pytest.mark.django_db

CONVERTER = {**LEAD, "clients.manage": "all"}
SALES_CONVERTER = {**SALES, "clients.manage": "all"}


def _convert(actor, prospect, *, version=..., **body):
    data = {"slug": "sample-teacher", "name": "Sample Teacher Brand", "version": version_of(prospect), **body}
    if version is not ...:
        data["version"] = version
    if data["version"] is None:
        data.pop("version")
    return actor.send("post", f"/api/crm/prospects/{prospect.pk}/convert/", data)


def _clients():
    return Client.objects.all()  # guard: unscoped-ok: test


def _contacts():
    return ClientContact.objects.all()  # guard: unscoped-ok: test


def _activities(prospect):
    return list(ProspectActivity.objects.filter(prospect=prospect).order_by("created_at"))  # guard: unscoped-ok: test


def _events(*actions):
    return list(AuditEvent.objects.filter(action__in=actions).order_by("seq"))


def _counts():
    return (
        _clients().count(),
        _contacts().count(),
        ProspectActivity.objects.count(),  # guard: unscoped-ok: test
        AuditEvent.objects.count(),
    )


@pytest.fixture
def sync(monkeypatch):
    """The registry sync fleet asks for at commit, faked: the calls it would have queued."""
    from celery import current_app

    calls: list = []
    monkeypatch.setattr(current_app.tasks[fleet.REGISTRY_SYNC_TASK], "delay", lambda *a, **k: calls.append((a, k)))
    return calls


# --- the conversion ---------------------------------------------------------------------------------------------------


def test_a_lead_converts_an_open_prospect_into_a_customer_client_in_uat(
    clock, sync, django_capture_on_commit_callbacks
):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    prospect = make_prospect(lead.user, phone=phone(1), email="prospect.one@example.test", stage_id="demo_done")
    followup = make_followup(prospect)
    with django_capture_on_commit_callbacks(execute=True):
        response = _convert(lead, prospect, slug="sample-teacher", name="Sample Teacher Brand")
    assert response.status_code == 201, response.content
    body = response.json()
    client = Client.objects.get(slug="sample-teacher")  # guard: unscoped-ok: test
    assert body["client"] == str(client.pk)
    assert body["prospect"]["stage"] == "converted"
    assert body["prospect"]["converted_client"] == str(client.pk)
    assert body["prospect"]["converted_client_name"] == "Sample Teacher Brand"
    assert (client.name, client.kind, client.stage, client.status, client.support_policy) == (
        "Sample Teacher Brand", "customer", "uat", "active", "stop",
    )  # fmt: skip
    row = fresh(prospect)
    assert (row.stage_id, row.converted_client_id, row.converted_by_id) == ("converted", client.pk, lead.user.pk)
    assert row.converted_at is not None and row.version == 2
    # the converted activity, in the same transaction
    converted = _activities(prospect)[-1]
    assert (converted.kind, converted.from_stage, converted.to_stage, converted.author_id) == (
        "converted", "demo_done", "converted", lead.user.pk,
    )  # fmt: skip
    # open follow-ups stay open: the work ("send the contract") is still to be done (§2.4)
    assert followup.__class__.objects.get(pk=followup.pk).is_open  # guard: unscoped-ok: test
    # the registry sync is asked for exactly as for a client made by hand: once, by name, with no argument
    assert sync == [((), {})]


def test_the_registry_sync_is_the_same_as_for_a_client_made_by_hand(clock, sync, django_capture_on_commit_callbacks):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    with django_capture_on_commit_callbacks(execute=True):
        assert lead.send("post", "/api/clients/", {"name": "By Hand", "slug": "by-hand"}).status_code == 201
    by_hand = list(sync)
    sync.clear()
    prospect = make_prospect(lead.user)
    with django_capture_on_commit_callbacks(execute=True):
        assert _convert(lead, prospect).status_code == 201
    assert sync == by_hand == [((), {})]


def test_the_audit_holds_ids_and_a_flag_only(clock):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    prospect = make_prospect(lead.user, name="Sample Person Name", phone=phone(2), email="person.two@example.test")
    assert _convert(lead, prospect, name="Sample Brand Two").status_code == 201
    client = Client.objects.get(slug="sample-teacher")  # guard: unscoped-ok: test
    events = _events("clients.created", "clients.contact_added", "crm.prospect_converted")
    assert [event.action for event in events] == ["clients.created", "clients.contact_added", "crm.prospect_converted"]
    converted = events[-1]
    assert (converted.target_type, converted.target_id, converted.outcome) == ("prospect", str(prospect.pk), "success")
    assert converted.details == {"client_id": str(client.pk), "contact_copied": True, "from_stage": "new"}
    text = " ".join(str(event.details) for event in events)
    for personal in ("Sample Person Name", "Sample Brand Two", "person.two", "100000", "+20"):
        assert personal not in text


# --- the contact --------------------------------------------------------------------------------------------------


def test_copy_contact_copies_the_name_phone_and_email_as_the_teacher(clock):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    prospect = make_prospect(
        lead.user, name="Sample Person", phone=phone(3), whatsapp=phone(4), email="person.three@example.test"
    )
    assert _convert(lead, prospect).status_code == 201
    contact = _contacts().get()
    assert (contact.name, contact.phone, contact.email, contact.role_label) == (
        "Sample Person", phone(3), "person.three@example.test", "Teacher",
    )  # fmt: skip
    client = contact.client
    assert client.version == 2  # add_contact raised the new client's version, as it does by hand


def test_copy_contact_uses_whatsapp_when_there_is_no_phone(clock):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    prospect = make_prospect(lead.user, whatsapp=phone(5))
    assert _convert(lead, prospect).status_code == 201
    contact = _contacts().get()
    assert (contact.phone, contact.email) == (phone(5), "")


def test_copy_contact_off_adds_no_contact_and_says_so_in_the_audit(clock):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    prospect = make_prospect(lead.user, phone=phone(6))
    assert _convert(lead, prospect, copy_contact=False).status_code == 201
    assert not _contacts().exists()
    assert _events("clients.contact_added") == []
    assert _events("crm.prospect_converted")[0].details["contact_copied"] is False


def test_copy_contact_is_on_by_default(clock):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    prospect = make_prospect(lead.user)
    response = lead.send(
        "post",
        f"/api/crm/prospects/{prospect.pk}/convert/",
        {"slug": "sample-teacher", "name": "Sample Teacher Brand", "version": 1},
    )
    assert response.status_code == 201
    assert _contacts().get().name == prospect.name


# --- refusals -----------------------------------------------------------------------------------------------------


def test_a_taken_slug_is_fleets_409_and_writes_nothing(clock):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    Client.objects.create(name="Already There", slug="sample-teacher")
    prospect = make_prospect(lead.user, phone=phone(7))
    before = _counts()
    response = _convert(lead, prospect)
    assert (response.status_code, error_of(response)) == (409, "slug_taken")
    assert _counts() == before  # no client, no contact, no activity, no audit event (not even a refused one)
    row = fresh(prospect)
    assert (row.stage_id, row.converted_client_id, row.version) == ("new", None, 1)


@pytest.mark.parametrize(
    ("slug", "why"),
    [("Sample-Teacher", "upper case"), ("sample--teacher", "double hyphen"), ("-sample", "leading hyphen"),
     ("sample_teacher", "underscore"), ("mirror", "reserved"), ("", "empty"), ("a" * 64, "too long")],
)  # fmt: skip
def test_the_slug_follows_fleets_rules(clock, slug, why):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    prospect = make_prospect(lead.user)
    before = _counts()
    response = _convert(lead, prospect, slug=slug)
    assert response.status_code == 400, why
    assert "slug" in response.json()["fields"], why
    assert _counts() == before


def test_the_body_is_closed_and_needs_a_name(clock):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    prospect = make_prospect(lead.user)
    assert _convert(lead, prospect, stage="live").status_code == 400
    assert _convert(lead, prospect, name="").status_code == 400
    assert _convert(lead, prospect, copy_contact="yes").status_code == 400
    assert fresh(prospect).stage_id == "new"


def test_a_missing_version_is_428_and_a_stale_one_409_with_the_prospect_as_it_is(clock):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    prospect = make_prospect(lead.user)
    missing = _convert(lead, prospect, version=None)
    assert (missing.status_code, error_of(missing)) == (428, "version_required")
    Prospect.objects.filter(pk=prospect.pk).update(version=2)  # guard: unscoped-ok: test (someone edited it)
    stale = _convert(lead, prospect, version=1)
    assert (stale.status_code, error_of(stale)) == (409, "stale_version")
    assert stale.json()["version"] == 2 and stale.json()["current"]["stage"] == "new"
    assert not _clients().exists()
    refused = _events("crm.prospect_converted")
    assert [(event.outcome, event.details) for event in refused] == [("refused", {"refusal": "stale_version"})]


def test_an_already_converted_prospect_is_409_with_its_client(clock):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    prospect = make_prospect(lead.user)
    assert _convert(lead, prospect).status_code == 201
    client = _clients().get()
    again = _convert(lead, prospect, slug="sample-other")  # on the version as it is now: not stale
    assert (again.status_code, error_of(again)) == (409, "already_converted")
    assert again.json()["client_id"] == str(client.pk)
    assert _clients().count() == 1


def test_already_converted_names_the_client_only_to_someone_who_may_see_clients(clock):
    """Every caller that reaches this check holds clients.manage (checked first); the service still gives the id only
    when the permissions it decided on include a client reader."""
    owner = staff("owner-of-it@example.test", CONVERTER)
    prospect = make_prospect(owner)
    request = as_request(owner)
    services.convert(owner, prospect, slug="sample-teacher", name="Sample", version=1, request=request)
    with pytest.raises(Conflict) as caught:
        services._require_convertible(fresh(prospect), {"crm.manage": "all"})
    # guard: not-a-secret: compares an API error code to a fixed literal
    assert caught.value.code == "already_converted"
    assert getattr(caught.value, "extra", None) is None
    with pytest.raises(Conflict) as caught:
        services._require_convertible(fresh(prospect), {"crm.manage": "all", "clients.view": "all"})
    assert caught.value.extra == {"client_id": str(fresh(prospect).converted_client_id)}


def test_a_lost_prospect_is_409_and_recorded_as_refused(clock):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    prospect = make_prospect(lead.user, stage_id="lost", lost_reason_id="price", lost_at=timezone.now())
    response = _convert(lead, prospect)
    assert (response.status_code, error_of(response)) == (409, "prospect_lost")
    assert not _clients().exists()
    assert [e.details for e in _events("crm.prospect_converted")] == [{"refusal": "prospect_lost"}]


def test_an_erased_prospect_is_409(clock):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    prospect = make_prospect(lead.user, name="Erased prospect", erased_at=timezone.now())
    response = _convert(lead, prospect)
    assert (response.status_code, error_of(response)) == (409, "prospect_erased")
    assert not _clients().exists()
    assert fresh(prospect).stage_id == "new"


# --- permissions --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("perms", "status"),
    [
        ({}, 403),
        ({"crm.view": "all"}, 403),
        ({"crm.view": "all", "crm.manage": "all"}, 403),  # no clients.manage
        ({"crm.view": "all", "clients.manage": "all"}, 403),  # no crm.manage
        ({"clients.manage": "all"}, 403),
        ({"crm.view": "all", "crm.manage": "all", "clients.view": "all"}, 403),  # clients.view does not make clients
        ({"crm.view": "all", "crm.manage": "all", "clients.manage": "all"}, 201),
        ({"crm.view": "own", "crm.manage": "own", "clients.manage": "all"}, 201),  # the prospect is assigned to them
        ({"crm.view": "all", "crm.manage": "own", "clients.manage": "all"}, 403),  # sees it, may not manage it
        ({"crm.view": "own", "crm.manage": "own", "clients.manage": "all", "_other": "1"}, 404),  # not theirs to see
    ],
)
def test_the_permission_matrix(clock, perms, status):
    perms = dict(perms)
    other = perms.pop("_other", None)
    actor = sign_in(clock, "actor@example.test", perms)
    someone = staff("someone@example.test", SALES)
    assignee = (
        someone if (other or (perms.get("crm.manage") == "own" and perms.get("crm.view") == "all")) else actor.user
    )
    prospect = make_prospect(someone, assignee=assignee)
    before = _counts()[:3]
    response = _convert(actor, prospect)
    assert response.status_code == status, (perms, response.content)
    if status != 201:
        assert _counts()[:3] == before
        assert fresh(prospect).stage_id == "new"


def test_a_missing_permission_is_refused_before_the_body_is_read(clock):
    actor = sign_in(clock, "actor@example.test", {"crm.view": "all", "crm.manage": "all"})
    prospect = make_prospect(actor.user)
    response = actor.send("post", f"/api/crm/prospects/{prospect.pk}/convert/", {"nonsense": True})
    assert response.status_code == 403


def test_a_permission_lost_meanwhile_is_decided_again_under_the_lock(clock):
    """The view's gate saw both permissions; the service decides again on the locked actor row."""
    from rbac.models import RolePermission

    actor = staff("actor@example.test", SALES_CONVERTER)
    prospect = make_prospect(actor)
    RolePermission.objects.filter(permission="clients.manage").delete()  # guard: unscoped-ok: test
    with pytest.raises(services.Forbidden):
        services.convert(actor, prospect, slug="sample-teacher", name="Sample", version=1, request=as_request(actor))
    assert not _clients().exists()
    assert fresh(prospect).stage_id == "new"


# --- the stage machine after the conversion --------------------------------------------------------------------------


def test_a_converted_prospects_stage_is_final(clock):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    prospect = make_prospect(lead.user)
    assert _convert(lead, prospect).status_code == 201
    v = version_of(prospect)
    moved = lead.send("post", f"/api/crm/prospects/{prospect.pk}/stage/", {"stage": "new", "version": v})
    assert (moved.status_code, error_of(moved)) == (409, "already_converted")
    lost = lead.send("post", f"/api/crm/prospects/{prospect.pk}/lost/", {"reason": "price", "version": v})
    assert (lost.status_code, error_of(lost)) == (409, "already_converted")
    # still worked on: a note is fine (the converted prospect is the start of the client's timeline)
    assert lead.send("post", f"/api/crm/prospects/{prospect.pk}/notes/", {"body": "Contract sent."}).status_code == 201


def test_the_stage_converted_is_reached_only_by_the_conversion(clock):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    prospect = make_prospect(lead.user)
    moved = lead.send("post", f"/api/crm/prospects/{prospect.pk}/stage/", {"stage": "converted", "version": 1})
    assert moved.status_code == 400
    assert fresh(prospect).stage_id == "new"


# --- the database's own guards (§9.3) --------------------------------------------------------------------------------


def test_the_database_refuses_a_converted_stage_without_its_client_or_person():
    owner = staff("owner-of-it@example.test", SALES)
    client = Client.objects.create(name="Sample", slug="sample")
    prospect = make_prospect(owner)
    rows = Prospect.objects.filter(pk=prospect.pk)  # guard: unscoped-ok: test
    for values in (
        {"stage_id": "converted"},
        {"stage_id": "converted", "converted_client": client, "converted_at": timezone.now()},  # no person
        {"converted_client": client, "converted_at": timezone.now(), "converted_by": owner},  # not converted
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            rows.update(**values)


def test_the_database_refuses_two_prospects_for_one_client():
    owner = staff("owner-of-it@example.test", SALES)
    client = Client.objects.create(name="Sample", slug="sample")
    done = {"stage_id": "converted", "converted_client": client, "converted_at": timezone.now(), "converted_by": owner}
    make_prospect(owner, **done)
    with pytest.raises(IntegrityError), transaction.atomic():
        make_prospect(owner, **done)


# --- the lock order --------------------------------------------------------------------------------------------------

_LOCK = re.compile(r'FROM "(\w+)".*\bFOR (?:NO KEY )?UPDATE', re.S)


def test_the_lock_order_is_the_actor_then_the_prospect_then_the_client_then_the_audit_head(clock):
    owner = staff("owner-of-it@example.test", CONVERTER)
    prospect = make_prospect(owner, phone=phone(8))
    request = as_request(owner)
    with CaptureQueriesContext(connection) as captured:
        services.convert(owner, prospect, slug="sample-teacher", name="Sample", version=1, request=request)
    locked = [match.group(1) for query in captured.captured_queries if (match := _LOCK.search(query["sql"]))]
    first = {table: locked.index(table) for table in dict.fromkeys(locked)}
    assert locked[0] == "accounts_staffuser"
    assert first["accounts_staffuser"] < first["crm_prospect"] < first["fleet_client"]
    assert locked[-1] == "audit_auditchainhead" and locked.count("audit_auditchainhead") == 1  # one batch, last
    # nothing is locked after the audit head, and no prospect after a client (never the other way round)
    assert "crm_prospect" not in locked[first["fleet_client"] :]


# --- two requests at once (§9.3) -------------------------------------------------------------------------------------


@RACE
def test_two_conversions_at_once_make_one_client(monkeypatch):
    owner = staff("owner-race@example.test", CONVERTER)
    prospect = make_prospect(owner, phone=phone(9))
    entered, release = threading.Event(), threading.Event()
    original = fleet.create_client

    def held(*args, **kwargs):  # the first request holds the prospect's row lock while it creates the client
        client = original(*args, **kwargs)
        if threading.current_thread().name == "first":
            entered.set()
            release.wait(timeout=15)
        return client

    monkeypatch.setattr(fleet, "create_client", held)
    results: dict = {}

    def work(slug):
        return lambda: services.convert(owner, prospect, slug=slug, name="Sample", version=1, request=as_request(owner))

    first = _run_named("first", work("sample-first"), results)
    assert entered.wait(timeout=10)
    second = _run_named("second", work("sample-second"), results)
    _wait_until(lambda: _lock_waiters() >= 1, "the second request to wait on the prospect's row")
    release.set()
    _join(first, second)
    assert isinstance(results["first"], tuple), results
    assert isinstance(results["second"], StaleVersion), results  # the version refuses the second
    assert list(_clients().values_list("slug", flat=True)) == ["sample-first"]
    assert _contacts().count() == 1
    assert [a.kind for a in _activities(prospect)].count("converted") == 1
    assert fresh(prospect).converted_client.slug == "sample-first"


@RACE
def test_a_double_submit_on_the_api_converts_once(clock):
    lead = sign_in(clock, "lead-race@example.test", CONVERTER)
    prospect = make_prospect(lead.user)
    barrier = threading.Barrier(2, timeout=10)
    results: dict = {}

    def submit():
        barrier.wait()
        return _convert(lead, prospect, version=1).status_code

    threads = [_run_named(f"click-{n}", submit, results) for n in range(2)]
    _join(*threads)
    assert sorted(results.values()) == [201, 409], results
    assert _clients().count() == 1


# --- "Sales history": the prospect by its client (§2.5) ---------------------------------------------------------------


def test_sales_history_finds_the_prospect_of_a_client_for_someone_who_may_see_it(clock):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    prospect = make_prospect(lead.user)
    assert _convert(lead, prospect).status_code == 201
    client = _clients().get()
    found = lead.get(f"/api/crm/prospects/by-client/{client.pk}/")
    assert found.status_code == 200 and found.json()["id"] == str(prospect.pk)
    assert "phone" not in found.json() and found.json()["contacts"]["phone"] is None
    assert lead.get(f"/api/crm/prospects/by-client/{Client.objects.create(name='X', slug='x').pk}/").status_code == 404


def test_sales_history_is_404_under_own_scope_for_someone_elses_prospect(clock):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    seller = sign_in(clock, "seller@example.test", {"crm.view": "own", "clients.view": "all"})
    reader = sign_in(clock, "reader@example.test", {"clients.view": "all"})
    prospect = make_prospect(lead.user)
    assert _convert(lead, prospect).status_code == 201
    client = _clients().get()
    assert seller.get(f"/api/crm/prospects/by-client/{client.pk}/").status_code == 404
    assert reader.get(f"/api/crm/prospects/by-client/{client.pk}/").status_code == 403


def test_the_sheet_names_the_client_only_to_someone_who_may_see_clients(clock):
    lead = sign_in(clock, "lead@example.test", CONVERTER)
    viewer = sign_in(clock, "viewer@example.test", {"crm.view": "all"})
    prospect = make_prospect(lead.user)
    assert _convert(lead, prospect).status_code == 201
    seen = viewer.get(f"/api/crm/prospects/{prospect.pk}/").json()
    assert seen["stage"] == "converted" and seen["converted_at"]
    assert (seen["converted_client"], seen["converted_client_name"]) == (None, None)
    shown = lead.get(f"/api/crm/prospects/{prospect.pk}/").json()
    assert shown["converted_client"] == str(_clients().get().pk)
