"""Helpers for the crm tests. Test data is invented and neutral ("Prospect A", numbers in the +20 10 0000 range,
addresses at example.test): never a real person's data."""

from __future__ import annotations

import itertools
import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from crm import contacts
from crm.models import FollowUp, Prospect
from crm.throttles import DuplicateCheckThrottle, RevealThrottle
from tests.accounts.conftest import make_user
from tests.rbac.conftest import give, make_role, sign_in  # noqa: F401  (re-exported)

clock = __import__("tests.accounts.conftest", fromlist=["clock"]).clock  # the shared fixture
_n = itertools.count(1)

SALES = {"crm.view": "own", "crm.manage": "own"}
LEAD = {"crm.view": "all", "crm.manage": "all", "crm.assign": "all"}


def phone(n: int) -> str:
    """An invented Egyptian mobile number in E.164 (the +20 100 000 0000 range)."""
    return f"+20100000{n:04d}"


def staff(email: str, perms: dict[str, str] | None = None, **fields):
    """A staff user holding ``perms`` (through a role of their own), not signed in."""
    user, _ = make_user(email, with_totp=False, **fields)
    if perms:
        give(user, make_role(perms, name=f"{email.split('@')[0]} role"))
    return user


def make_prospect(created_by, *, assignee=..., **fields) -> Prospect:
    """A prospect straight in the database; contacts (``phone``, ``whatsapp``, ``email``) are sealed as the service
    seals them."""
    n = next(_n)
    pk = uuid.uuid4()
    sealed: dict = {}
    for field in ("phone", "whatsapp", "email"):
        value = fields.pop(field, "")
        sealed.update(contacts.seal(pk, field, contacts.normalize(field, value) if value else ""))
    values = {
        "name": f"Prospect {chr(64 + n % 26 or 26)}{n}",
        "stage_id": "new",
        "created_by": created_by,
        "assignee": created_by if assignee is ... else assignee,
        **fields,
    }
    return Prospect.objects.create(id=pk, **values, **sealed)


def version_of(prospect) -> int:
    return Prospect.objects.filter(pk=prospect.pk).values_list("version", flat=True).get()  # guard: unscoped-ok: test


def fresh(prospect) -> Prospect:
    return Prospect.objects.get(pk=prospect.pk)  # guard: unscoped-ok: test


def error_of(response) -> str:
    return response.json().get("code", "")


@pytest.fixture
def low_contact_budget(monkeypatch):
    """Each contact budget at 2 requests an hour, so a test reaches the limit quickly."""
    for budget in (RevealThrottle, DuplicateCheckThrottle):
        monkeypatch.setattr(budget, "rate", "2/hour", raising=False)


def make_followup(prospect, *, assignee=..., created_by=None, **fields):
    """A follow-up straight in the database, due tomorrow (Cairo) unless told otherwise."""
    values = {
        "kind": "call",
        "title": "Call back",
        "due_on": timezone.localdate() + timedelta(days=1),
        "assignee": prospect.assignee if assignee is ... else assignee,
        "created_by": created_by or prospect.created_by,
        **fields,
    }
    return FollowUp.objects.create(prospect=prospect, **values)


def fresh_followup(followup):
    return FollowUp.objects.get(pk=followup.pk)  # guard: unscoped-ok: test
