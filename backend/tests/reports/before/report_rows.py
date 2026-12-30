"""The rows the copies beside it read."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time
from functools import cached_property

from django.utils import timezone

from crm.models import LOST, WON, FollowUp, LostReason, Prospect, ProspectActivity, Source, Stage

MOVES = ("created", "stage_changed", "lost", "reopened", "converted")
CONTACT_KINDS = ("call", "whatsapp", "meeting", "demo")  # a note is no contact


@dataclass(frozen=True)
class Move:
    at: datetime
    from_stage: str
    to_stage: str


@dataclass(frozen=True)
class Lead:
    id: object
    name: str
    brand_name: str
    subject: str
    source: str | None
    package: str | None
    stage: str
    assignee: str | None
    created_at: datetime
    lost_at: datetime | None
    lost_reason: str | None
    converted_at: datetime | None
    client_id: object
    currency: str
    amount: int | None  # what the seller expects, in minor units
    assignee_id: object = None
    moves: list[Move] = field(default_factory=list)

    @property
    def won(self) -> bool:
        return self.stage == WON

    @property
    def lost(self) -> bool:
        return self.stage == LOST


@dataclass(frozen=True)
class Contact:
    lead: object
    kind: str
    outcome: str
    at: datetime
    author_id: object
    author: str

    @cached_property
    def day(self) -> date:
        """Its day in Cairo, worked out once: a report asks for it for every week and month it shows."""
        return timezone.localtime(self.at).date()


@dataclass(frozen=True)
class Next:
    """A follow-up that was not cancelled."""

    lead: object
    kind: str
    due_on: date
    due_time: time | None
    done_at: datetime | None
    assignee_id: object
    assignee: str

    @property
    def open(self) -> bool:
        return self.done_at is None


def contacts(user, key: str) -> list[Contact]:
    """Every call, WhatsApp, meeting and demo that was logged."""
    rows = ProspectActivity.objects.for_user(user, key).filter(kind__in=CONTACT_KINDS).order_by("occurred_at", "id")
    fields = ("prospect_id", "kind", "outcome", "occurred_at", "author_id", "author__name")
    return [Contact(*row) for row in rows.values_list(*fields)]


def followups(user, key: str) -> list[Next]:
    rows = FollowUp.objects.for_user(user, key).filter(cancelled_at__isnull=True).order_by("due_on", "id")
    fields = ("prospect_id", "kind", "due_on", "due_time", "done_at", "assignee_id", "assignee__name")
    return [Next(*row) for row in rows.values_list(*fields)]


def leads(user, key: str) -> list[Lead]:
    rows = Prospect.objects.for_user(user, key).order_by("created_at", "id")
    moved = ProspectActivity.objects.for_user(user, key).filter(kind__in=MOVES)
    moves = defaultdict(list)
    for pk, *move in moved.order_by("occurred_at", "created_at", "id").values_list(
        "prospect_id", "occurred_at", "from_stage", "to_stage"
    ):
        moves[pk].append(Move(*move))
    fields = (
        "id", "name", "brand_name", "subject", "source_id", "package__name", "stage_id", "assignee__name",
        "created_at", "lost_at", "lost_reason_id", "converted_at", "converted_client_id", "estimate_currency",
        "estimate_minor", "assignee_id",
    )  # fmt: skip
    return [Lead(*row, moves=moves[row[0]]) for row in rows.values_list(*fields)]


def with_a_demo(user, key: str) -> set:
    """The leads a demo was planned or logged for, whatever came of it."""
    planned = FollowUp.objects.for_user(user, key).filter(kind="demo", cancelled_at__isnull=True)
    logged = ProspectActivity.objects.for_user(user, key).filter(kind="demo")
    return {pk for rows in (planned, logged) for pk in rows.order_by().values_list("prospect_id", flat=True)}


def names(model) -> dict[str, str]:
    """``{slug: name}`` of a list of the pipeline, in its order, the switched off ones too."""
    # guard: unscoped-ok: reference data without a person in it
    return dict(model.objects.order_by("order", "slug").values_list("slug", "name"))


def open_stages() -> list[Stage]:
    # guard: unscoped-ok: reference data without a person in it
    return list(Stage.objects.filter(kind=Stage.Kind.OPEN).order_by("order", "slug"))


def all_names() -> dict[str, dict[str, str]]:
    return {"stages": names(Stage), "sources": names(Source), "lost_reasons": names(LostReason)}
