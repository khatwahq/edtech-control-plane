"""The quick log of the redesign (docs/design/crm.md §12): how the lead took it, lost in the same request, and the
contacts that were shown, on the timeline."""

from __future__ import annotations

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from audit.models import AuditEvent
from crm.models import OUTCOMES, LostReason, ProspectActivity

from .conftest import SALES, error_of, fresh, fresh_followup, make_followup, make_prospect, phone, sign_in

pytestmark = pytest.mark.django_db


@pytest.fixture
def sales(db, clock):
    return sign_in(clock, "sales@example.test", SALES)


def log(actor, prospect, **body):
    data = {"kind": "call", "outcome": "answered", **body}
    return actor.send("post", f"/api/crm/prospects/{prospect.pk}/activities/", data)


def plain_reason() -> str:
    """A lost reason that needs no description."""
    # guard: unscoped-ok: test
    return LostReason.objects.filter(is_active=True, requires_description=False).values_list("slug", flat=True)[0]


def timeline(actor, prospect) -> list[dict]:
    return actor.get(f"/api/crm/prospects/{prospect.pk}/timeline/").json()["results"]


def recorded(action: str) -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action=action, outcome="success"))  # guard: unscoped-ok: test


@pytest.mark.parametrize("kind", list(OUTCOMES))
def test_every_kind_of_contact_can_say_how_the_lead_took_it(sales, kind):
    mine = make_prospect(sales.user)
    for answer in ("call_back_later", "interested", "not_interested"):
        assert log(sales, mine, kind=kind, outcome=answer).status_code == 201
    assert log(sales, mine, kind="note", outcome="interested", body="x").status_code == 400


def test_lost_in_the_same_request_ends_the_other_follow_ups(sales):
    mine = make_prospect(sales.user)
    done, other = make_followup(mine), make_followup(mine)
    answer = log(
        sales, mine, outcome="not_interested", body="Staying with his system", version=1,
        completes={"id": str(done.pk), "version": 1}, lost={"reason": plain_reason()},
    )  # fmt: skip
    assert answer.status_code == 201, answer.content
    now = fresh(mine)
    assert now.stage_id == "lost" and now.lost_at is not None
    assert fresh_followup(done).done_at is not None and fresh_followup(done).cancelled_at is None
    assert fresh_followup(other).cancelled_at is not None
    assert len(recorded("crm.prospect_lost")) == len(recorded("crm.activity_logged")) == 1
    assert {row["kind"] for row in timeline(sales, mine)} == {"call", "lost"}


@pytest.mark.parametrize(
    ("extra", "code"),
    [
        ({}, "version_required"),
        ({"version": 9}, "stale_version"),
        ({"version": 1, "stage": "contacted"}, ""),
        ({"version": 1, "next_follow_up": {"kind": "call", "title": "x", "due_on": "2099-01-01"}}, ""),
        ({"version": 1, "lost": {"reason": "no-such-reason"}}, ""),
        ({"version": 1, "lost": {}}, ""),
    ],
)
def test_a_lost_that_cannot_be_saves_nothing(sales, extra, code):
    mine = make_prospect(sales.user)
    answer = log(sales, mine, **{"lost": {"reason": plain_reason()}, **extra})
    assert answer.status_code in ((428, 409) if code else (400,)), answer.content
    if code:
        assert error_of(answer) in (code,)
    assert fresh(mine).stage_id == "new" and not ProspectActivity.objects.exists()  # guard: unscoped-ok: test


def test_a_shown_contact_is_on_the_timeline_without_the_contact(sales):
    mine = make_prospect(sales.user, phone=phone(90), email="ninety@example.test")
    for field in ("phone", "email"):
        assert sales.send("post", f"/api/crm/prospects/{mine.pk}/reveal/", {"field": field}).status_code == 200
    rows = timeline(sales, mine)
    assert [(row["kind"], row["outcome"]) for row in rows] == [("revealed", "email"), ("revealed", "phone")]
    # guard: not-a-secret: a staff id
    assert {row["author"] for row in rows} == {str(sales.user.pk)}
    assert phone(90) not in str(rows) and "ninety" not in str(rows)
    [row] = sales.get("/api/crm/prospects/").json()["results"]
    assert row["last_action"] is None and row["never_contacted"] is True
    assert fresh(mine).last_activity_at is None and len(recorded("crm.contact_revealed")) == 2


@pytest.mark.parametrize(("kind", "outcome"), [("revealed", ""), ("revealed", "answered"), ("created", "phone")])
def test_the_database_refuses_an_outcome_of_another_kind(sales, kind, outcome):
    mine = make_prospect(sales.user)
    with pytest.raises(IntegrityError), transaction.atomic():
        ProspectActivity.objects.create(prospect=mine, kind=kind, outcome=outcome, occurred_at=timezone.now())
