"""The name of an event's target, looked up when the log is read (SECURITY_AND_PERMISSIONS.md §7).

The log stores a target's type and id only. A name is shown to a reader who may see that object on its own page, by that
page's rule: the rows come from ``for_user`` under the reader's own permission for that object. ``audit.view`` alone
names nothing but the reader themselves. "Not allowed", "no such row" and "a type that has no name here" are one
answer, None, so the log does not tell them apart.

One query per target type of a page, whatever the page's length. Nothing is written.
"""

from __future__ import annotations

import uuid
from collections import defaultdict

from django.db.models import Q, TextField
from django.db.models.functions import Cast

from accounts.models import StaffUser
from core.querysets import ALL, SELF
from crm.models import PROSPECT_READERS, Prospect
from deployments.models import DEPLOY_READERS, Deployment
from features.models import PERMISSION as PACKAGES
from features.models import Package
from fleet.models import CLIENT_READERS, SERVER_READERS, Client, Server
from rbac import services as rbac
from rbac.models import ROLE_READERS, Role
from releases.models import RELEASE_READERS, Release

USER_READERS = ("users.view", "users.manage")


def _widest(held: dict[str, str], keys) -> str | None:
    """The permission of ``keys`` the reader holds at the widest scope, or None."""
    mine = sorted(key for key in keys if key in held)
    return max(mine, key=lambda key: held[key] == ALL, default=None)


def _rows(model, keys):
    """The rows of ``model`` the reader may see: none without one of ``keys``."""

    def rows(user, held):
        key = _widest(held, keys)
        return model.objects.for_user(user, key) if key else None

    return rows


def _staff(user, held):
    return StaffUser.objects.for_user(user, _widest(held, USER_READERS) or SELF)


def _deployments(user, held):
    """As ``deployments.views``: a deploy reader, and only of the clients they may see."""
    deployments, clients = _rows(Deployment, DEPLOY_READERS)(user, held), _rows(Client, CLIENT_READERS)(user, held)
    if deployments is None or clients is None:
        return None
    return deployments.filter(client__in=clients.values("pk"))


# target type -> (the rows the reader may see, the field that names one)
NAMED = {
    "client": (_rows(Client, CLIENT_READERS), "name"),
    "deployment": (_deployments, "server__label"),
    "package": (_rows(Package, (PACKAGES,)), "name"),
    "prospect": (_rows(Prospect, PROSPECT_READERS), "name"),
    "release": (_rows(Release, RELEASE_READERS), "tag"),
    "role": (_rows(Role, ROLE_READERS), "name"),
    "server": (_rows(Server, SERVER_READERS), "label"),
    "staff_user": (_staff, "name"),
}


def named_like(user, text: str) -> Q:
    """The events about a target whose name holds ``text``, among the names ``names`` shows this ``user``: a search
    never tells that a name they may not see exists."""
    held = rbac.effective_permissions(user)
    found = Q(pk__in=[])
    for kind, (visible, field) in NAMED.items():
        rows = visible(user, held)
        if rows is not None:
            ids = rows.filter(**{f"{field}__icontains": text}).annotate(audit_id=Cast("pk", TextField()))
            found |= Q(target_type=kind, target_id__in=ids.order_by().values("audit_id"))
    return found


def names(user, events) -> dict[tuple[str, str], str]:
    """``{(target_type, target_id): name}`` for the targets of ``events`` that ``user`` may see."""
    wanted: dict[str, set[uuid.UUID]] = defaultdict(set)
    for event in events:
        if event.target_type in NAMED:
            try:
                wanted[event.target_type].add(uuid.UUID(event.target_id))
            except ValueError:
                continue  # no id, or not a row's
    if not wanted:
        return {}
    held = rbac.effective_permissions(user)
    found = {}
    for kind, ids in wanted.items():
        visible, field = NAMED[kind]
        rows = visible(user, held)
        if rows is not None:
            for pk, name in rows.filter(pk__in=ids).values_list("pk", field):
                found[kind, str(pk)] = name
    return found
