"""PR C-A (docs/design/crm.md §12): the lead lists, archive, delete, restore, purge, duplicates and the rotation.

Every action is its own permission, none a default of any role; the lists a caller may not open say 403; a deleted,
archived or duplicate lead is read-only; nothing is deleted except by a person's Purge (typed confirmation)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import DatabaseError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from audit.models import AuditEvent
from core.security import constant_time_equals
from crm import rotation
from crm.models import CrmSettings, DuplicateCase, FollowUp, Prospect, ProspectActivity, RotationEntry
from rbac import catalog
from rbac.models import RolePermission

from .conftest import LEAD, SALES, error_of, fresh, make_followup, make_prospect, phone, sign_in, staff, version_of

pytestmark = pytest.mark.django_db

KEYS = (
    "crm.archive",
    "crm.delete",
    "crm.restore",
    "crm.view_deleted",
    "crm.view_rotated",
    "crm.purge",
    "crm.duplicates",
    "crm.rotation_settings",
)
ALL_PERMS = {"crm.view": "all", "crm.manage": "all", **dict.fromkeys(KEYS, "all")}


def items(*prospects):
    return {"items": [{"id": str(p.pk), "version": fresh(p).version} for p in prospects]}


def post(actor, action: str, *prospects, **extra):
    return actor.send("post", f"/api/crm/prospects/{action}/", {**items(*prospects), **extra})


def get_list(actor, name: str):
    return actor.send("get", f"/api/crm/prospects/?list={name}")


def touch(lead, **fields):
    """Sets columns straight in the database (a test's set-up, not an action)."""
    Prospect.objects.filter(pk=lead.pk).update(**fields)


def refreshed_followup(followup) -> FollowUp:
    return FollowUp.objects.get(pk=followup.pk)


def test_new_keys_are_declared_with_no_role_default():
    for key in KEYS:
        assert catalog.exists(key)
    assert set(catalog.get("crm.purge").scopes) == {"all"}
    assert set(catalog.get("crm.archive").scopes) == {"all", "own"}
    assert not RolePermission.objects.filter(permission__in=KEYS).exists()


def test_each_action_needs_its_own_key(clock):
    actor = sign_in(clock, "a@example.test", {"crm.view": "all", "crm.manage": "all", "crm.archive": "all"})
    lead = make_prospect(actor.user)
    assert post(actor, "delete", lead).status_code == 403
    assert post(actor, "restore", lead).status_code == 403
    assert post(actor, "purge", lead, confirm="purge").status_code == 403
    assert post(actor, "archive", lead).status_code == 200
    assert get_list(actor, "deleted").status_code == 403
    assert get_list(actor, "rotated").status_code == 403
    assert actor.send("get", "/api/crm/duplicates/").status_code == 403
    assert actor.send("get", "/api/crm/rotation/").status_code == 403


def test_archive_hides_from_all_keeps_it_readable_and_read_only(clock):
    actor = sign_in(clock, "a@example.test", ALL_PERMS)
    lead = make_prospect(actor.user)
    follow = make_followup(lead)
    assert post(actor, "archive", lead).status_code == 200
    got = fresh(lead)
    assert got.archived_at and got.archived_by_id == actor.user.pk
    assert refreshed_followup(follow).cancelled_at is not None
    assert actor.send("get", "/api/crm/prospects/").json()["results"] == []
    archived = get_list(actor, "archived").json()["results"]
    assert [row["id"] for row in archived] == [str(lead.pk)]
    assert actor.send("get", f"/api/crm/prospects/{lead.pk}/").status_code == 200
    edit = actor.send("patch", f"/api/crm/prospects/{lead.pk}/", {"name": "New", "version": fresh(lead).version})
    assert (edit.status_code, error_of(edit)) == (409, "prospect_archived")
    again = post(actor, "archive", lead)
    assert (again.status_code, error_of(again)) == (409, "already_archived")
    assert post(actor, "unarchive", lead).status_code == 200
    assert fresh(lead).archived_at is None
    assert len(actor.send("get", "/api/crm/prospects/").json()["results"]) == 1
    actions = set(AuditEvent.objects.values_list("action", flat=True))
    assert {"crm.prospect_archived", "crm.prospect_unarchived"} <= actions


def test_archive_needs_the_scope_own_covers(clock):
    seller = sign_in(clock, "s@example.test", {**SALES, "crm.archive": "own"})
    other = staff("o@example.test", SALES)
    mine, theirs = make_prospect(seller.user), make_prospect(other)
    assert post(seller, "archive", theirs).status_code == 404
    assert post(seller, "archive", mine).status_code == 200


def test_delete_restore_purge_flow_and_the_audit_never_holds_a_contact(clock):
    actor = sign_in(clock, "a@example.test", ALL_PERMS)
    lead = make_prospect(actor.user, phone=phone(1), email="x@example.test")
    old = make_followup(lead)
    ProspectActivity.objects.create(
        prospect=lead, kind="note", occurred_at=timezone.now(), author=actor.user, body="hi"
    )
    assert post(actor, "purge", lead, confirm="purge").status_code == 409  # not deleted yet
    assert post(actor, "delete", lead).status_code == 200
    assert refreshed_followup(old).cancelled_at is not None
    assert actor.send("get", "/api/crm/prospects/").json()["results"] == []
    assert actor.send("get", f"/api/crm/prospects/{lead.pk}/").status_code == 200  # crm.view_deleted
    deleted = get_list(actor, "deleted").json()["results"]
    assert [row["id"] for row in deleted] == [str(lead.pk)] and deleted[0]["deleted_by_name"]
    edit = actor.send("patch", f"/api/crm/prospects/{lead.pk}/", {"name": "N", "version": fresh(lead).version})
    assert edit.status_code in (404, 409)
    assert post(actor, "restore", lead).status_code == 200
    assert fresh(lead).deleted_at is None
    assert post(actor, "delete", lead).status_code == 200
    wrong = post(actor, "purge", lead, confirm="no")
    assert wrong.status_code == 400 and fresh(lead).deleted_at is not None
    assert post(actor, "purge", lead, confirm="purge").json() == {"purged": 1}
    assert not Prospect.objects.filter(pk=lead.pk).exists()
    assert not ProspectActivity.objects.filter(prospect_id=lead.pk).exists()
    blob = " ".join(str(e.details) for e in AuditEvent.objects.all())
    assert phone(1) not in blob and "x@example.test" not in blob and "Prospect" not in blob
    assert AuditEvent.objects.filter(action="crm.prospect_purged").exists()


def test_a_timeline_can_go_only_with_a_purged_lead(clock):
    actor = sign_in(clock, "a@example.test", ALL_PERMS)
    lead = make_prospect(actor.user)
    note = ProspectActivity.objects.create(prospect=lead, kind="note", occurred_at=timezone.now(), author=actor.user)
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("DELETE FROM crm_prospectactivity WHERE id = %s", [note.pk])
    touch(lead, deleted_at=timezone.now(), deleted_by=actor.user)
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("DELETE FROM crm_prospectactivity WHERE id = %s", [note.pk])  # deleted, no purge started


def test_a_converted_lead_is_never_deleted(clock):
    from crm import lists
    from crm.exceptions import Conflict

    actor = sign_in(clock, "a@example.test", ALL_PERMS)
    lead = make_prospect(actor.user)
    lead.stage_id = "converted"  # in memory: the database ties this stage to a client
    with pytest.raises(Conflict) as refused:
        lists._check_deletable([lead])
    assert constant_time_equals(refused.value.code, "already_converted")


def test_bulk_is_all_or_nothing_and_checks_the_version(clock):
    actor = sign_in(clock, "a@example.test", ALL_PERMS)
    one, two = make_prospect(actor.user), make_prospect(actor.user)
    body = {"items": [{"id": str(one.pk), "version": 1}, {"id": str(two.pk), "version": 99}]}
    response = actor.send("post", "/api/crm/prospects/delete/", body)
    assert (response.status_code, error_of(response)) == (409, "stale_version")
    assert fresh(one).deleted_at is None
    assert post(actor, "delete", one, two).json() == {"deleted": 2}


def test_lists_and_counts(clock):
    actor = sign_in(clock, "a@example.test", ALL_PERMS)
    fresh_lead = make_prospect(actor.user)
    cold = make_prospect(actor.user, kind="cold")
    other = make_prospect(staff("o@example.test", SALES), kind="cold")
    rotated = make_prospect(actor.user, is_rotated=True)
    gone = make_prospect(actor.user)
    parked = make_prospect(actor.user)
    post(actor, "delete", gone)
    post(actor, "archive", parked)
    counts = actor.send("get", "/api/crm/prospects/lists/").json()
    assert counts == {
        "all": 4, "fresh": 2, "cold": 2, "mine": 3, "archived": 1, "rotated": 1, "deleted": 1, "duplicate": 0,
    }  # fmt: skip

    def ids(name):
        return {row["id"] for row in get_list(actor, name).json()["results"]}

    assert ids("cold") == {str(cold.pk), str(other.pk)}
    assert ids("fresh") == {str(fresh_lead.pk), str(rotated.pk)}
    assert ids("mine") == {str(fresh_lead.pk), str(cold.pk), str(rotated.pk)}
    assert ids("rotated") == {str(rotated.pk)}
    assert get_list(actor, "nope").status_code == 400
    plain = sign_in(clock, "p@example.test", {"crm.view": "all"})
    assert plain.send("get", "/api/crm/prospects/lists/").json()["deleted"] is None


def test_kind_is_a_field(clock):
    actor = sign_in(clock, "a@example.test", ALL_PERMS)
    made = actor.send("post", "/api/crm/prospects/", {"name": "Prospect K", "kind": "cold"})
    assert made.status_code == 201 and made.json()["kind"] == "cold"
    assert actor.send("post", "/api/crm/prospects/", {"name": "Prospect K", "kind": "warm"}).status_code == 400


# --- duplicates
# ----------------------------------------------------------------------------------------------------------


@pytest.fixture
def twins(clock):
    actor = sign_in(clock, "a@example.test", {**ALL_PERMS, "crm.assign": "all"})
    older = make_prospect(actor.user, phone=phone(7))
    newer = make_prospect(actor.user, phone=phone(7))
    touch(older, created_at=timezone.now() - timedelta(days=2))
    return actor, older, newer


def only_case() -> DuplicateCase:
    return DuplicateCase.objects.get()


def test_scan_opens_one_case_the_newer_waits_read_only(twins):
    actor, older, newer = twins
    assert actor.send("post", "/api/crm/duplicates/scan/").json() == {"cases": 1, "leads": 1}
    assert actor.send("post", "/api/crm/duplicates/scan/").json() == {"cases": 0, "leads": 0}  # nothing new
    case = only_case()
    assert case.primary_id == older.pk and fresh(newer).duplicate_case_id == case.pk
    assert [r["id"] for r in actor.send("get", "/api/crm/prospects/").json()["results"]] == [str(older.pk)]
    edit = actor.send("patch", f"/api/crm/prospects/{newer.pk}/", {"name": "N", "version": fresh(newer).version})
    assert (edit.status_code, error_of(edit)) == (409, "prospect_duplicate")
    shown = actor.send("get", "/api/crm/duplicates/").json()["results"]
    assert len(shown) == 1 and len(shown[0]["leads"]) == 2 and phone(7) not in str(shown)
    assert actor.send("get", "/api/crm/prospects/lists/").json()["duplicate"] == 1


def test_scan_is_stable_when_one_lead_matches_two_different_leads(clock):
    """A's phone matches B and A's WhatsApp matches C: A waits in ONE case, the same one on every scan (it used to swap
    between the two cases each time, bumping its version and counting as new)."""
    actor = sign_in(clock, "a@example.test", {**ALL_PERMS, "crm.assign": "all"})
    first = make_prospect(actor.user, phone=phone(7))
    second = make_prospect(actor.user, phone=phone(8))
    both = make_prospect(actor.user, phone=phone(7), whatsapp=phone(8))
    touch(first, created_at=timezone.now() - timedelta(days=3))
    touch(second, created_at=timezone.now() - timedelta(days=2))
    assert actor.send("post", "/api/crm/duplicates/scan/").json() == {"cases": 1, "leads": 1}
    case = only_case()  # one case: the lead already waits there, so the other pair opens nothing
    assert fresh(both).duplicate_case_id == case.pk
    settled = (fresh(both).duplicate_case_id, version_of(both))
    for _ in range(3):
        assert actor.send("post", "/api/crm/duplicates/scan/").json() == {"cases": 0, "leads": 0}
        assert (fresh(both).duplicate_case_id, version_of(both)) == settled
    assert (
        DuplicateCase.objects.count() == 1
        and fresh(first).duplicate_case_id is None
        and fresh(second).duplicate_case_id is None
    )


def test_scan_keeps_the_case_a_lead_already_waits_in(clock):
    """A lead already waiting in a case stays there when a second group names it: the later pair does not take it."""
    actor = sign_in(clock, "a@example.test", {**ALL_PERMS, "crm.assign": "all"})
    first = make_prospect(actor.user, phone=phone(7))
    both = make_prospect(actor.user, phone=phone(7), whatsapp=phone(8))
    touch(first, created_at=timezone.now() - timedelta(days=3))
    assert actor.send("post", "/api/crm/duplicates/scan/").json() == {"cases": 1, "leads": 1}
    waiting_in = fresh(both).duplicate_case_id
    second = make_prospect(actor.user, phone=phone(8))
    touch(second, created_at=timezone.now() - timedelta(days=4))  # the oldest of the number both shares with `both`
    actor.send("post", "/api/crm/duplicates/scan/")
    assert fresh(both).duplicate_case_id == waiting_in
    assert actor.send("post", "/api/crm/duplicates/scan/").json() == {"cases": 0, "leads": 0}


def _resolve(actor, resolution, **extra):
    case = only_case()
    body = {"resolution": resolution, "version": case.version, **extra}
    return actor.send("post", f"/api/crm/duplicates/{case.pk}/resolve/", body)


def test_keep_separate(twins):
    actor, _older, newer = twins
    actor.send("post", "/api/crm/duplicates/scan/")
    assert _resolve(actor, "keep_separate").status_code == 200
    assert fresh(newer).duplicate_case_id is None and only_case().status == "kept_separate"
    assert actor.send("post", "/api/crm/duplicates/scan/").json() == {"cases": 0, "leads": 0}  # decided: not again


def test_merge_never_hard_deletes_the_loser(twins):
    actor, older, newer = twins
    actor.send("post", "/api/crm/duplicates/scan/")
    assert _resolve(actor, "merge", primary_id=str(older.pk)).status_code == 200
    assert fresh(newer).deleted_at is not None and fresh(older).deleted_at is None
    assert post(actor, "restore", newer).status_code == 200  # restorable
    assert Prospect.objects.count() == 2


def test_reassign(twins):
    actor, older, newer = twins
    seller = staff("s@example.test", {"crm.view": "all", "crm.manage": "all"})
    actor.send("post", "/api/crm/duplicates/scan/")
    response = _resolve(actor, "reassign", assignee=str(seller.pk))
    assert response.status_code == 200, response.content
    assert fresh(older).assignee_id == seller.pk and fresh(newer).assignee_id == seller.pk
    assert fresh(newer).duplicate_case_id is None


def test_reassign_locks_the_new_owner_before_the_leads(twins):
    """Lock order (docs/DEVELOPMENT.md): account rows (the actor's and the new owner's) come before any crm row."""
    actor, _older, _newer = twins
    seller = staff("s@example.test", {"crm.view": "all", "crm.manage": "all"})
    actor.send("post", "/api/crm/duplicates/scan/")
    with CaptureQueriesContext(connection) as captured:
        assert _resolve(actor, "reassign", assignee=str(seller.pk)).status_code == 200
    locks = [q["sql"] for q in captured if "FOR NO KEY UPDATE" in q["sql"]]
    first_crm = next(i for i, sql in enumerate(locks) if 'FROM "crm_' in sql)
    owner_rows = [i for i, sql in enumerate(locks) if 'FROM "accounts_staffuser"' in sql and seller.pk.hex in sql]
    assert owner_rows and min(owner_rows) < first_crm, locks  # a later re-lock of a held row is harmless


def test_delete_closes_the_case_when_one_lead_is_left(twins):
    actor, older, newer = twins
    actor.send("post", "/api/crm/duplicates/scan/")
    assert _resolve(actor, "delete", lead_ids=[str(newer.pk)]).status_code == 200
    assert fresh(newer).deleted_at is not None and fresh(older).duplicate_case_id is None
    assert only_case().status == "deleted"
    assert _resolve(actor, "keep_separate").status_code == 409


# --- rotation
# ------------------------------------------------------------------------------------------------------------


@pytest.fixture
def sales_team(clock):
    owner = sign_in(clock, "boss@example.test", owner=True)
    team = [staff(f"s{n}@example.test", {"crm.view": "all", "crm.manage": "all"}) for n in range(3)]
    return owner, sorted(team, key=lambda user: user.pk)


def _stale(lead, minutes=90):
    touch(lead, assigned_at=timezone.now() - timedelta(minutes=minutes))


def _enable(minutes=60):
    CrmSettings.objects.update(rotation_enabled=True, rotation_minutes=minutes)


def test_rotation_is_off_by_default(sales_team):
    _owner, team = sales_team
    lead = make_prospect(team[0])
    _stale(lead)
    assert CrmSettings.objects.get().rotation_enabled is False
    assert rotation.sweep() == 0 and fresh(lead).assignee_id == team[0].pk


def test_settings_need_their_permission_and_check_the_version(sales_team, clock):
    owner, _ = sales_team
    row = CrmSettings.objects.get()
    body = {"rotation_enabled": True, "rotation_minutes": 30, "version": row.version}
    plain = sign_in(clock, "p@example.test", {"crm.view": "all"})
    assert plain.send("patch", "/api/crm/rotation/", body).status_code == 403
    assert owner.send("patch", "/api/crm/rotation/", {**body, "rotation_minutes": 1}).status_code == 400
    assert owner.send("patch", "/api/crm/rotation/", body).json()["rotation_enabled"] is True
    assert owner.send("patch", "/api/crm/rotation/", body).status_code == 409  # stale
    assert AuditEvent.objects.filter(action="crm.rotation_settings_changed").exists()


def _next_after(order, current, visited):
    """The round robin the sweep follows: the next account id after ``current``, skipping who had the lead."""
    others = [person for person in order if person != current]
    pool = [person for person in others if person not in visited] or others
    after = [person for person in pool if person > current]
    return (after or pool)[0]


def test_untouched_fresh_lead_moves_round_robin_and_keeps_history(sales_team):
    owner, team = sales_team
    _enable()
    order = sorted(str(user.pk) for user in [owner.user, *team])  # the Owner holds the sales permissions too
    lead = make_prospect(team[0])
    follow = make_followup(lead, assignee=team[0])
    current, visited = str(team[0].pk), set()
    for turn in range(5):
        _stale(lead)
        assert rotation.sweep() == 1
        wanted = _next_after(order, current, visited)
        assert str(fresh(lead).assignee_id) == wanted
        visited.add(wanted)
        current = wanted
        if turn == 0:
            got = fresh(lead)
            assert got.is_rotated and got.assigned_at > timezone.now() - timedelta(minutes=1)
            assert str(refreshed_followup(follow).assignee_id) == wanted
            assert rotation.sweep() == 0  # just moved: not stale again yet
    assert RotationEntry.objects.count() == 5
    assert AuditEvent.objects.filter(action="crm.prospects_rotated").count() == 5


def test_rotation_leaves_touched_cold_archived_lost_and_recent_leads(sales_team):
    owner, team = sales_team
    _enable()
    touched, cold, parked, lost, recent = (make_prospect(team[0]) for _ in range(5))
    touch(cold, kind="cold")
    touch(parked, archived_at=timezone.now(), archived_by=owner.user)
    touch(lost, stage_id="lost", lost_reason_id="price", lost_at=timezone.now())
    for lead in (touched, cold, parked, lost):
        _stale(lead)
    ProspectActivity.objects.create(
        prospect=touched, kind="call", outcome="answered", occurred_at=timezone.now(), author=team[0]
    )
    _stale(recent, 10)
    assert rotation.sweep() == 0


def test_manual_assignment_clears_rotated(sales_team, clock):
    _owner, team = sales_team
    _enable()
    lead = make_prospect(team[0])
    _stale(lead)
    rotation.sweep()
    boss = sign_in(clock, "m@example.test", LEAD)
    body = {"assignee": str(team[2].pk), "version": fresh(lead).version}
    response = boss.send("post", f"/api/crm/prospects/{lead.pk}/assign/", body)
    assert response.status_code in (200, 204), response.content
    assert fresh(lead).is_rotated is False and RotationEntry.objects.count() == 1


def test_rotated_list_needs_view_rotated(sales_team, clock):
    _owner, team = sales_team
    lead = make_prospect(team[0], is_rotated=True)
    seller = sign_in(clock, "r@example.test", {**SALES, "crm.view_rotated": "own"})
    assert get_list(seller, "rotated").json()["results"] == []
    touch(lead, assignee=seller.user)
    assert len(get_list(seller, "rotated").json()["results"]) == 1


# --- review fixes (round 2) ---


def test_a_deleted_leads_follow_ups_are_in_no_list_count_or_reminder(clock):
    actor = sign_in(clock, "a@example.test", {**ALL_PERMS, "crm.view_deleted": "all"})
    reader = sign_in(clock, "r@example.test", {"crm.view": "all", "crm.manage": "all"})
    lead = make_prospect(actor.user, assignee=reader.user)
    due = make_followup(lead, assignee=reader.user, due_on=timezone.localdate())
    assert post(actor, "delete", lead).status_code == 200
    assert refreshed_followup(due).cancelled_at is not None
    for url in (
        "/api/crm/follow-ups/",
        "/api/crm/follow-ups/?tab=done",
        "/api/crm/follow-ups/?status=cancelled",
        "/api/crm/follow-ups/?assignee=anyone&status=cancelled",
    ):
        assert reader.send("get", url).json()["results"] == [], url
    counts = reader.send("get", "/api/crm/follow-ups/counts/").json()
    assert set(counts["tabs"].values()) == {0}
    assert reader.send("get", "/api/crm/follow-ups/reminders/").json() == {
        "attention": 0,
        "items": [],
        "to_remind": [],
        "play_sound": True,
    }
    assert reader.send("post", f"/api/crm/follow-ups/{due.pk}/reminded/").status_code == 404
    # the lead's own page, gated by crm.view_deleted, still shows them
    assert len(actor.send("get", f"/api/crm/prospects/{lead.pk}/follow-ups/").json()["results"]) == 1


def test_a_frozen_lead_refuses_follow_up_writes(clock):
    actor = sign_in(clock, "a@example.test", ALL_PERMS)
    lead = make_prospect(actor.user)
    open_one = make_followup(lead)
    touch(lead, archived_at=timezone.now(), archived_by=actor.user)
    tomorrow = str(timezone.localdate() + timedelta(days=2))
    for action, body in (("complete", {}), ("reschedule", {"due_on": tomorrow}), ("cancel", {})):
        response = actor.send(
            "post",
            f"/api/crm/follow-ups/{open_one.pk}/{action}/",
            {**body, "version": refreshed_followup(open_one).version},
        )
        assert (response.status_code, error_of(response)) == (409, "prospect_archived"), action
    assert refreshed_followup(open_one).done_at is None


def test_delete_restore_and_view_deleted_have_an_own_scope(clock):
    seller = sign_in(
        clock, "s@example.test", {**SALES, "crm.delete": "own", "crm.restore": "own", "crm.view_deleted": "own"}
    )
    other = staff("o@example.test", SALES)
    mine, theirs = make_prospect(seller.user), make_prospect(other)
    assert post(seller, "delete", theirs).status_code == 404
    assert post(seller, "delete", mine).status_code == 200
    touch(theirs, deleted_at=timezone.now(), deleted_by=other)
    assert [r["id"] for r in get_list(seller, "deleted").json()["results"]] == [str(mine.pk)]
    assert seller.send("get", f"/api/crm/prospects/{theirs.pk}/").status_code == 404
    assert seller.send("get", f"/api/crm/prospects/{mine.pk}/").status_code == 200
    assert post(seller, "restore", theirs).status_code == 404
    assert post(seller, "restore", mine).status_code == 200


def test_the_scan_leaves_lost_and_archived_leads_out_and_reassign_skips_ones_that_became_so(twins):
    actor, older, newer = twins
    third = make_prospect(actor.user, phone=phone(7))
    touch(third, archived_at=timezone.now(), archived_by=actor.user)
    actor.send("post", "/api/crm/duplicates/scan/")
    assert fresh(third).duplicate_case_id is None
    assert len(actor.send("get", "/api/crm/duplicates/").json()["results"][0]["leads"]) == 2
    seller = staff("s@example.test", {"crm.view": "all", "crm.manage": "all"})
    touch(newer, stage_id="lost", lost_reason_id="price", lost_at=timezone.now())  # lost after the case opened
    response = _resolve(actor, "reassign", assignee=str(seller.pk))
    assert response.status_code == 200, response.content
    assert fresh(older).assignee_id == seller.pk and fresh(newer).assignee_id != seller.pk
    # and when nothing is left to give, a plain message rather than a server error
    other_case = make_prospect(actor.user, phone=phone(8))
    twin = make_prospect(actor.user, phone=phone(8))
    touch(other_case, created_at=timezone.now() - timedelta(days=3))
    actor.send("post", "/api/crm/duplicates/scan/")
    case = DuplicateCase.objects.get(status="open")
    touch(other_case, stage_id="lost", lost_reason_id="price", lost_at=timezone.now())
    touch(twin, archived_at=timezone.now(), archived_by=actor.user)
    refused = actor.send(
        "post",
        f"/api/crm/duplicates/{case.pk}/resolve/",
        {"resolution": "reassign", "version": case.version, "assignee": str(seller.pk)},
    )
    assert refused.status_code == 400
