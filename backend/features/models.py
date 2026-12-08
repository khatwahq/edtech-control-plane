"""Feature packages and the package a client is meant to have (design/phase-3.md §3.4). Record only.

``Package``: a named set of catalog keys. Never deleted: archived, so what a client was meant to have stays
explainable. ``version`` starts at 1 and goes up by one on every change (an edit, an archive, a restore); every write
names the version it was made on (409 ``stale_version`` otherwise).

``ChosenPackage``: the package (and the version of it) a client is **meant** to have, or a custom set. It is **not**
the set installed on any server: nothing signs or delivers it yet (PRs 3d and 3h). ``features`` is a copy of the keys
chosen at that moment, so a later edit of the package shows the client as being on an older version instead of
changing what was chosen. A client has at most one row; the first choice is made on version 0 (no row yet).

Field names avoid ``key``/``keys``: the credential-name guard reads them as secrets (tests/guards).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet
from fleet.models import Client

PERMISSION = "features.manage"


class PackageQuerySet(ScopedQuerySet):
    scope_permissions = frozenset({PERMISSION})


class ChosenPackageQuerySet(ScopedQuerySet):
    scope_permissions = frozenset({PERMISSION})


class Package(BaseModel):
    name = models.CharField(max_length=100, unique=True)
    description = models.CharField(max_length=500, blank=True, default="")
    # Catalog keys, in catalog order (features.catalog); checked by the service on every write.
    features = models.JSONField(default=list)
    archived_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    objects = ScopedManager.from_queryset(PackageQuerySet)()

    class Meta:
        ordering = ["name", "id"]

    def __str__(self) -> str:
        return self.name


class ChosenPackage(BaseModel):
    """What a client is meant to have. Not delivered: signing and delivery come in PRs 3d and 3h."""

    client = models.OneToOneField(Client, on_delete=models.PROTECT, related_name="+")
    package = models.ForeignKey(Package, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    # The package's version when it was chosen (or last re-applied); null for a custom set.
    package_version = models.PositiveIntegerField(null=True, blank=True)
    features = models.JSONField(default=list)  # the chosen keys, copied at that moment
    reason = models.CharField(max_length=500)  # the written reason of the last choice (§3.3); never audited as text
    chosen_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    chosen_at = models.DateTimeField()
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(ChosenPackageQuerySet)()

    class Meta:
        ordering = ["client_id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(package__isnull=True, package_version__isnull=True)
                | Q(package__isnull=False, package_version__isnull=False),
                name="features_chosen_package_version_with_package",
            ),
        ]
