"""GET /api/audit/ (PR 4): audit.view at scope all or own, read only, explicit fields, filters, newest first."""

from __future__ import annotations

import pytest

from audit import services as audit
from audit.models import AuditEvent
from tests.rbac.conftest import make_role, sign_in

pytestmark = pytest.mark.django_db
URL = "/api/audit/"
FIELDS = {
    "seq",
    "created_at",
    "actor_id",
    "actor_label",
    "actor_name",
    "action",
    "action_label",
    "target_type",
    "target_id",
    "target_name",
    "outcome",
    "request_id",
    "ip",
    "details",
    "hash",
}


def _seed(*actors) -> None:
    for actor in actors:
        audit.record(
            "auth.step_up", actor=actor, target_type="staff_user", target_id=actor.pk, details={"purpose": "x"}
        )
    audit.record("host.create_owner", actor=audit.HOST, target_type="staff_user", target_id=actors[0].pk)


def test_all_scope_lists_every_event_newest_first_with_exactly_the_declared_fields(owner, clock):
    reader = sign_in(clock, "reader@example.test", {"audit.view": "all"})
    _seed(owner.user, reader.user)
    body = reader.get(URL).json()
    seqs = [event["seq"] for event in body["results"]]
    assert seqs == sorted(seqs, reverse=True) and len(seqs) == AuditEvent.objects.count()
    assert all(set(event) == FIELDS for event in body["results"])
    assert {e["actor_label"] for e in body["results"]} >= {owner.user.email, reader.user.email, "host"}


def test_own_scope_lists_only_the_events_the_user_did(owner, clock):
    mine = sign_in(clock, "mine@example.test", {"audit.view": "own"})
    _seed(owner.user, mine.user)
    events = mine.get(URL).json()["results"]
    assert events and {event["actor_id"] for event in events} == {str(mine.user.pk)}


def test_an_owner_reads_everything(owner, clock):
    _seed(owner.user)
    assert len(owner.get(URL).json()["results"]) == AuditEvent.objects.count()


def test_without_audit_view_the_log_is_refused(owner, clock):
    other = sign_in(clock, "other@example.test", {"users.view": "all"})
    _seed(owner.user)
    assert other.get(URL).status_code == 403
    assert sign_in(clock, "pending@example.test", None).get(URL).status_code == 403


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_there_is_no_write_method_at_all(owner, clock, method):
    _seed(owner.user)
    before = list(AuditEvent.objects.order_by("seq").values_list("seq", "hash"))
    response = owner.send(method, URL, {"seq": 1, "outcome": "refused"})
    assert response.status_code == 405
    assert list(AuditEvent.objects.order_by("seq").values_list("seq", "hash")) == before


def test_filters_and_pagination(owner, clock):
    reader = sign_in(clock, "reader@example.test", {"audit.view": "all"})
    _seed(owner.user, reader.user)
    audit.record("auth.step_up", actor=reader.user, outcome=audit.REFUSED, details={"purpose": "x", "refusal": "y"})

    def results(query: str) -> list[dict]:
        response = reader.get(f"{URL}?{query}")
        assert response.status_code == 200, response.content
        return response.json()["results"]

    assert {e["actor_id"] for e in results(f"actor={reader.user.pk}")} == {str(reader.user.pk)}
    assert {e["action"] for e in results("action=host.create_owner")} == {"host.create_owner"}
    assert [e["outcome"] for e in results("outcome=refused")] == ["refused"]
    assert {e["target_id"] for e in results(f"target_type=staff_user&target_id={owner.user.pk}")} == {
        str(owner.user.pk)
    }
    first = AuditEvent.objects.order_by("seq").first().created_at.isoformat()
    assert len(results(f"since={first.replace('+', '%2B')}")) == AuditEvent.objects.count()
    assert results("until=2000-01-01T00:00:00%2B00:00") == []
    for bad in ("actor=nope", "action=no.such_action", "outcome=maybe", "since=yesterday", "until=2026-01-01"):
        assert reader.get(f"{URL}?{bad}").status_code == 400, bad
    page = reader.get(f"{URL}?page_size=2").json()
    assert len(page["results"]) == 2 and page["next"]
    rest = reader.client.get(page["next"]).json()["results"]
    assert rest and max(e["seq"] for e in rest) < min(e["seq"] for e in page["results"])


def test_the_permission_is_in_the_catalog_and_a_role_can_hold_it_at_either_scope(owner, clock):
    for scope in ("all", "own"):
        role = make_role({"audit.view": scope}, name=f"auditors {scope}")
        assert role.pk


def test_every_event_carries_the_catalogs_label_for_its_action(owner, clock):
    reader = sign_in(clock, "labels@example.test", {"audit.view": "all"})
    _seed(owner.user)
    from audit import catalog

    results = reader.get(URL).json()["results"]
    assert results and all(event["action_label"] == catalog.get(event["action"]).label for event in results)
