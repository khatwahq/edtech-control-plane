"""Prospects and their pipeline (docs/design/crm.md §2; DATA_MODEL.md, "CRM prospects as built").

- ``Stage``, ``LostReason`` and ``Source`` are reference data, seeded by a migration (§2.2) and edited by holders of
  ``pipeline.configure`` (PR C7, ``crm.pipeline``): added, renamed, reordered, recoloured, deactivated and reactivated,
  never deleted; each edit names the row's ``version``. The two system stages, ``converted`` (kind ``won``) and
  ``lost`` (kind ``lost``), always exist, stay active and last (order ``SYSTEM_ORDER``), and the code relies on their
  slugs. A prospect points at its stage BY SLUG, so the database itself checks the rules tied to them.
- ``Prospect``: the person being sold to. ``own`` = the prospects whose ``assignee`` is the user (§4.1). Phone,
  WhatsApp and email are stored only encrypted under DATA_KEK (``vault.services.encrypt``, AAD
  ``crm_prospect|<row id>|<field>|<key version>``), each with a keyed digest for exact search and duplicates (purpose
  ``crm.phone`` for both phone and WhatsApp, ``crm.email``). Nothing else holds them: not the list, the audit log, a
  log line or a URL.

Rows are never deleted (``PROTECT`` everywhere): a prospect is lost, converted or (PR C8) erased. Every write names the
prospect's ``version``.

PR C2 (§2.3, §2.4):

- ``ProspectActivity``: the prospect's timeline, what people did (call, WhatsApp, meeting, demo, note) and what the
  services recorded (created, stage changed, assigned, lost, reopened; converted and erased are written by C6 and
  C8). **Append-only**: no update or delete through the model, its queryset or any database client (triggers,
  migration 0004); a correction is a new note. Its text is plain text, shown as text.
- ``FollowUp``: a dated next step with an assignee. Its status (``upcoming``, ``due``, ``overdue``, ``done``,
  ``cancelled``) is derived, never stored (``followup_status``), in Cairo time with the Deal CRM's 30-minute grace.

Activities and follow-ups follow their prospect: visible exactly when the prospect is (``own`` through
``prospect__assignee``).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet
from fleet.models import Client

PROSPECT_READERS = ("crm.view", "crm.manage")
CONTACT_FIELDS = ("phone", "whatsapp", "email")
CURRENCY = r"^[A-Z]{3}$"  # ISO 4217, upper case
ESTIMATE_MAX = 999_999_999_999  # minor units
WON, LOST = "converted", "lost"  # the system stages' slugs
# The system stages' fixed places, after every open stage (open stages are numbered 10, 20, ... and at most
# ``crm.pipeline.LIST_MAX`` exist), so the board and the pills show them last whatever the open stages' order.
SYSTEM_ORDER = {WON: 1000, LOST: 1010}


class ReferenceQuerySet(ScopedQuerySet):
    """Stages, lost reasons and sources: the same for everyone, no personal data. Read by the services and the
    options endpoint with a reviewed ``unscoped-ok`` marker; no permission lists them through ``for_user``."""


class ProspectQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(PROSPECT_READERS)
    owner_field = "assignee"


class Color(models.TextChoices):
    """A stage's colour: one of the panel's status tones (BRAND.md), never a free value."""

    NEUTRAL = "neutral"
    INFO = "info"
    PRIMARY = "primary"
    WARNING = "warning"
    SUCCESS = "success"
    DANGER = "danger"


class Stage(BaseModel):
    class Kind(models.TextChoices):
        OPEN = "open"
        WON = "won"
        LOST = "lost"

    slug = models.SlugField(max_length=40, unique=True)  # fixed once created
    name = models.CharField(max_length=60)
    order = models.PositiveSmallIntegerField()
    color = models.CharField(max_length=10, choices=Color.choices, default=Color.NEUTRAL)
    kind = models.CharField(max_length=4, choices=Kind.choices, default=Kind.OPEN)
    is_active = models.BooleanField(default=True)
    is_system = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)  # every edit names it (PR C7)
    objects = ScopedManager.from_queryset(ReferenceQuerySet)()

    class Meta:
        ordering = ["order", "slug"]
        constraints = [
            # exactly the two system stages are not open, each with its fixed slug; they stay active
            models.CheckConstraint(
                condition=(Q(kind="open") & Q(is_system=False) & ~Q(slug__in=[WON, LOST]))
                | (Q(kind="won") & Q(slug=WON) & Q(is_system=True) & Q(is_active=True))
                | (Q(kind="lost") & Q(slug=LOST) & Q(is_system=True) & Q(is_active=True)),
                name="crm_stage_system_stages",
            ),
        ]

    def __str__(self) -> str:
        return self.slug


class LostReason(BaseModel):
    slug = models.SlugField(max_length=40, unique=True)
    name = models.CharField(max_length=80)
    order = models.PositiveSmallIntegerField()
    requires_description = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)  # every edit names it (PR C7)
    objects = ScopedManager.from_queryset(ReferenceQuerySet)()

    class Meta:
        ordering = ["order", "slug"]

    def __str__(self) -> str:
        return self.slug


class Source(BaseModel):
    slug = models.SlugField(max_length=40, unique=True)
    name = models.CharField(max_length=80)
    order = models.PositiveSmallIntegerField()
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)  # every edit names it (PR C7)
    objects = ScopedManager.from_queryset(ReferenceQuerySet)()

    class Meta:
        ordering = ["order", "slug"]

    def __str__(self) -> str:
        return self.slug


def _sealed(field: str) -> Q:
    """A contact is either absent (no digest, no ciphertext) or present with all four parts."""
    empty = Q(**{f"{field}_digest": ""}) & Q(
        **{f"{field}_key_version__isnull": True, f"{field}_nonce__isnull": True, f"{field}_ciphertext__isnull": True}
    )
    present = ~Q(**{f"{field}_digest": ""}) & Q(
        **{f"{field}_key_version__isnull": False, f"{field}_nonce__isnull": False, f"{field}_ciphertext__isnull": False}
    )
    return empty | present


class Priority(models.TextChoices):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Prospect(BaseModel):
    name = models.CharField(max_length=200)
    brand_name = models.CharField(max_length=200, blank=True, default="")
    subject = models.CharField(max_length=100, blank=True, default="")
    source = models.ForeignKey(
        Source, to_field="slug", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    notes = models.CharField(max_length=1000, blank=True, default="")
    # what the seller thinks of the lead: for the list's column, filter and sort; nothing decides on it
    priority = models.CharField(
        max_length=6, choices=Priority.choices, default=Priority.MEDIUM, db_default=Priority.MEDIUM
    )
    # moved only by crm.services: a free move between open stages, lost with a reason, reopen, and (PR C6) conversion
    stage = models.ForeignKey(Stage, to_field="slug", on_delete=models.PROTECT, related_name="+")
    # the owner field of the 'own' scope (§4.1); null = unassigned, seen only at scope 'all'
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    lost_reason = models.ForeignKey(
        LostReason, to_field="slug", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    lost_description = models.CharField(max_length=500, blank=True, default="")
    lost_at = models.DateTimeField(null=True, blank=True)
    # the conversion (PR C6): set exactly when the stage is 'converted'; one prospect per client. fleet keeps no field
    # pointing back (related_name "+"), so fleet never needs crm.
    converted_client = models.OneToOneField(Client, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    converted_at = models.DateTimeField(null=True, blank=True)
    converted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # set when the personal data was erased (§2.1, §2.7; PR C8 erases). The conversion refuses an erased prospect
    # (409 ``prospect_erased``, PR C6).
    erased_at = models.DateTimeField(null=True, blank=True)
    # what the seller expects the deal to be worth (§2.8): integer minor units and a currency, both or neither. A guess
    # for the pipeline's totals: no contract, invoice or report reads it, and the conversion copies it nowhere.
    estimate_minor = models.BigIntegerField(null=True, blank=True)
    estimate_currency = models.CharField(max_length=3, blank=True, default="", db_default="")
    # the features package the lead is interested in (§2.8): display only; choosing one gives no client anything. By
    # name, as finance's ContractVersion.package: crm imports no features code.
    package = models.ForeignKey("features.Package", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    # contacts: AES-256-GCM under DATA_KEK, with a keyed digest each (crm.contacts). Never in an API list, the audit
    # log, a log line or a URL; the detail shows them masked, the reveal returns one, audited and throttled.
    phone_key_version = models.PositiveSmallIntegerField(null=True, blank=True)
    phone_nonce = models.BinaryField(max_length=12, null=True, blank=True)
    phone_ciphertext = models.BinaryField(max_length=128, null=True, blank=True)
    phone_digest = models.CharField(max_length=80, blank=True, default="", db_index=True)
    whatsapp_key_version = models.PositiveSmallIntegerField(null=True, blank=True)
    whatsapp_nonce = models.BinaryField(max_length=12, null=True, blank=True)
    whatsapp_ciphertext = models.BinaryField(max_length=128, null=True, blank=True)
    whatsapp_digest = models.CharField(max_length=80, blank=True, default="", db_index=True)
    email_key_version = models.PositiveSmallIntegerField(null=True, blank=True)
    email_nonce = models.BinaryField(max_length=12, null=True, blank=True)
    email_ciphertext = models.BinaryField(max_length=512, null=True, blank=True)
    email_digest = models.CharField(max_length=80, blank=True, default="", db_index=True)
    # the newest occurred_at of an activity a person logged (§2.1): for the list's sort; null until the first one.
    # Written with each such activity, without raising the version (it is not an edit of the prospect).
    last_activity_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(ProspectQuerySet)()

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(stage_id=LOST) & Q(lost_reason__isnull=False) & Q(lost_at__isnull=False))
                | (~Q(stage_id=LOST) & Q(lost_reason__isnull=True) & Q(lost_at__isnull=True) & Q(lost_description="")),
                name="crm_prospect_lost_fields",
            ),
            # PR C6: the conversion sets the client, the time and the person together, exactly with the stage
            # 'converted'; the unique converted_client (OneToOne) makes it one prospect per client (§3, §9.3)
            models.CheckConstraint(
                condition=(
                    Q(stage_id=WON)
                    & Q(converted_client__isnull=False)
                    & Q(converted_at__isnull=False)
                    & Q(converted_by__isnull=False)
                )
                | (
                    ~Q(stage_id=WON)
                    & Q(converted_client__isnull=True)
                    & Q(converted_at__isnull=True)
                    & Q(converted_by__isnull=True)
                ),
                name="crm_prospect_converted_by_set",
            ),
            models.CheckConstraint(condition=Q(priority__in=["high", "medium", "low"]), name="crm_prospect_priority"),
            models.CheckConstraint(
                condition=Q(estimate_minor__isnull=True, estimate_currency="")
                | Q(estimate_minor__isnull=False, estimate_minor__gte=0, estimate_currency__regex=CURRENCY),
                name="crm_prospect_estimate_complete",
            ),
            *(
                models.CheckConstraint(condition=_sealed(field), name=f"crm_prospect_{field}_sealed")
                for field in CONTACT_FIELDS
            ),
        ]

    def __str__(self) -> str:
        return str(self.pk)  # never the name: a prospect's string form may reach a log line

    def has_contact(self, field: str) -> bool:
        return bool(getattr(self, f"{field}_digest"))


# --- activities (§2.3) ------------------------------------------------------------------------------------------------


class AppendOnlyError(Exception):
    """An attempt to change or delete an append-only row: a prospect activity (a correction is a new note) or the
    record of an import."""


class AppendOnlyQuerySet(ScopedQuerySet):
    def update(self, **kwargs):
        raise AppendOnlyError("these rows are never updated")

    def delete(self):
        raise AppendOnlyError("these rows are never deleted")

    def bulk_update(self, objs, fields, batch_size=None):
        raise AppendOnlyError("these rows are never updated")

    def update_or_create(self, *args, **kwargs):
        raise AppendOnlyError("these rows are never updated")

    def _raw_delete(self, using):
        raise AppendOnlyError("these rows are never deleted")


class AppendOnlyModel(BaseModel):
    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("this row is never updated")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("this row is never deleted")


class LeadImportQuerySet(AppendOnlyQuerySet):
    scope_permissions = frozenset({"crm.import"})


class LeadImport(AppendOnlyModel):
    """One file of leads that was imported (docs/design/crm.md §13): who, when, how many, and the file's sha256; never
    the file, its name or a value from it. **One file is imported once** (``file_sha256`` is unique): a request sent
    twice finds this row and creates nothing. Append-only, also in the database (migration 0011)."""

    class FileType(models.TextChoices):
        CSV = "csv"
        XLSX = "xlsx"

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    file_type = models.CharField(max_length=4, choices=FileType.choices)
    file_sha256 = models.CharField(max_length=64, unique=True)
    check_hash = models.CharField(max_length=64)  # what the person had seen when they saved (crm.lead_import)
    created_count = models.PositiveIntegerField()
    duplicate_count = models.PositiveIntegerField()
    invalid_count = models.PositiveIntegerField()

    objects = ScopedManager.from_queryset(LeadImportQuerySet)()

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(created_count__gte=1), name="crm_import_created_something"),
        ]

    def __str__(self) -> str:
        return str(self.pk)


class ActivityQuerySet(AppendOnlyQuerySet):
    scope_permissions = frozenset(PROSPECT_READERS)
    owner_field = "prospect__assignee"


class ActivityKind(models.TextChoices):
    # logged by people
    CALL = "call"
    WHATSAPP = "whatsapp"
    MEETING = "meeting"
    DEMO = "demo"
    NOTE = "note"
    # written by the services, in the transaction of the change they record
    CREATED = "created"
    STAGE_CHANGED = "stage_changed"
    ASSIGNED = "assigned"
    LOST = "lost"
    REOPENED = "reopened"
    CONVERTED = "converted"
    ERASED = "erased"


PEOPLE_KINDS = ("call", "whatsapp", "meeting", "demo", "note")
CONTACT_KINDS = ("call", "whatsapp", "meeting", "demo")  # someone was in touch with the lead; a note is not that
SYSTEM_KINDS = ("created", "stage_changed", "assigned", "lost", "reopened", "converted", "erased")
# the fixed outcomes of each kind a person logs (§2.3); a note and the system kinds have none
OUTCOMES: dict[str, tuple[str, ...]] = {
    "call": ("answered", "no_answer", "busy", "wrong_number"),
    "whatsapp": ("replied", "no_reply", "sent"),
    "meeting": ("held", "no_show", "rescheduled", "cancelled"),
    "demo": ("held", "no_show", "rescheduled", "cancelled"),
}
TIMED_KINDS = ("call", "meeting", "demo")  # the kinds that may carry a duration
BODY_MAX = 2000


def _outcomes_valid() -> Q:
    condition = Q(kind__in=["note", *SYSTEM_KINDS], outcome="")
    for kind, outcomes in OUTCOMES.items():
        condition |= Q(kind=kind, outcome__in=list(outcomes))
    return condition


class ProspectActivity(AppendOnlyModel):
    prospect = models.ForeignKey(Prospect, on_delete=models.PROTECT, related_name="activities")
    kind = models.CharField(max_length=16, choices=ActivityKind.choices)
    outcome = models.CharField(max_length=16, blank=True, default="")
    occurred_at = models.DateTimeField()
    duration_minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    body = models.CharField(max_length=BODY_MAX, blank=True, default="")  # plain text; never audited
    # who logged it, or whose action the services recorded; null only for a row no person caused (C8's job)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # the flat facts of a system row: stage slugs and assignee ids
    from_stage = models.CharField(max_length=40, blank=True, default="")
    to_stage = models.CharField(max_length=40, blank=True, default="")
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    previous_assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    # on the "created" row of a lead that came from a file: which import
    lead_import = models.ForeignKey(LeadImport, on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    objects = ScopedManager.from_queryset(ActivityQuerySet)()

    class Meta:
        ordering = ["-occurred_at", "-created_at", "-id"]
        indexes = [models.Index(fields=["prospect", "-occurred_at"], name="crm_activity_timeline")]
        constraints = [
            models.CheckConstraint(condition=_outcomes_valid(), name="crm_activity_outcome_of_kind"),
            models.CheckConstraint(
                condition=~Q(kind__in=list(PEOPLE_KINDS)) | Q(author__isnull=False),
                name="crm_activity_people_have_an_author",
            ),
            models.CheckConstraint(
                condition=Q(duration_minutes__isnull=True)
                | (Q(kind__in=list(TIMED_KINDS)) & Q(duration_minutes__gte=1) & Q(duration_minutes__lte=1440)),
                name="crm_activity_duration",
            ),
            models.CheckConstraint(
                condition=Q(lead_import__isnull=True) | Q(kind="created"), name="crm_activity_import_created"
            ),
        ]

    def __str__(self) -> str:
        return str(self.pk)  # never the text


# --- follow-ups (§2.4, §5.1) ------------------------------------------------------------------------------------------


class FollowUpQuerySet(ScopedQuerySet):
    """``own``: the follow-ups of the prospects assigned to the user, whoever their own assignee is. "My follow-ups"
    narrows that to the follow-ups assigned to the user, so a follow-up is listed to its assignee only while they may
    see its prospect (§4.1)."""

    scope_permissions = frozenset(PROSPECT_READERS)
    owner_field = "prospect__assignee"

    def open(self):
        return self.filter(done_at__isnull=True, cancelled_at__isnull=True)


class FollowUp(BaseModel):
    class Kind(models.TextChoices):
        CALL = "call"
        WHATSAPP = "whatsapp"
        MEETING = "meeting"
        DEMO = "demo"
        OTHER = "other"

    prospect = models.ForeignKey(Prospect, on_delete=models.PROTECT, related_name="followups")
    assignee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    title = models.CharField(max_length=200)  # plain text; never audited
    due_on = models.DateField()  # a Cairo date
    due_time = models.TimeField(null=True, blank=True)  # Cairo wall time; null: any time that day
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    done_at = models.DateTimeField(null=True, blank=True)
    done_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    done_activity = models.ForeignKey(
        ProspectActivity, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # PR C5 (§5.2): when the assignee's panel first showed the "due" toast for it, so it shows once across tabs and
    # devices. Set by one conditional UPDATE (``mark_reminded``), never by a person's edit: it raises no version. A
    # reschedule or a move to another assignee clears it, so the new due moment (or person) is reminded again.
    reminded_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(FollowUpQuerySet)()

    class Meta:
        ordering = ["due_on", models.F("due_time").asc(nulls_first=True), "created_at", "id"]
        indexes = [
            models.Index(
                fields=["assignee", "due_on"],
                condition=Q(done_at__isnull=True, cancelled_at__isnull=True),
                name="crm_followup_open_by_assignee",
            ),
        ]
        constraints = [
            models.CheckConstraint(condition=~Q(title=""), name="crm_followup_title_not_empty"),
            models.CheckConstraint(
                condition=(Q(done_at__isnull=True) & Q(done_by__isnull=True) & Q(done_activity__isnull=True))
                | (Q(done_at__isnull=False) & Q(done_by__isnull=False)),
                name="crm_followup_done_recorded_together",
            ),
            models.CheckConstraint(
                condition=Q(cancelled_at__isnull=True, cancelled_by__isnull=True)
                | Q(cancelled_at__isnull=False, cancelled_by__isnull=False),
                name="crm_followup_cancel_recorded_together",
            ),
            models.CheckConstraint(
                condition=Q(done_at__isnull=True) | Q(cancelled_at__isnull=True), name="crm_followup_done_or_cancelled"
            ),
        ]

    def __str__(self) -> str:
        return str(self.pk)  # never the title

    @property
    def is_open(self) -> bool:
        return self.done_at is None and self.cancelled_at is None


# The Deal CRM's reminder delay (its ``reminder_delay_time``, default 30 minutes), a constant here (§1, §5.1).
GRACE = timedelta(minutes=30)
UPCOMING, DUE, OVERDUE, DONE, CANCELLED = "upcoming", "due", "overdue", "done", "cancelled"
OPEN_STATUSES = (UPCOMING, DUE, OVERDUE)


def _wall(moment: datetime) -> datetime:
    """``moment`` as a naive Cairo wall time (TIME_ZONE is Africa/Cairo)."""
    return timezone.localtime(moment).replace(tzinfo=None)


def status_bounds(now: datetime) -> tuple[date, datetime, datetime]:
    """The three facts the status of every open follow-up is read from, at ``now``: the Cairo date, the wall time
    from which a timed follow-up is due (now + 30 minutes) and the wall time from which it is overdue (now - 30
    minutes). ``followup_status`` and ``status_filter`` both use them, so a list filter and a row's status agree."""
    return timezone.localtime(now).date(), _wall(now + GRACE), _wall(now - GRACE)


def followup_status(followup: FollowUp, now: datetime | None = None) -> str:
    """``done`` and ``cancelled`` end a follow-up. An open one is, in Cairo time (§2.4, §5.1):

    - with a date only: ``upcoming`` before its day, ``due`` on its day, ``overdue`` from the next day on;
    - with a time: ``upcoming`` until 30 minutes before it, ``due`` from then, ``overdue`` from 30 minutes after it.
    """
    if followup.done_at is not None:
        return DONE
    if followup.cancelled_at is not None:
        return CANCELLED
    today, due_from, overdue_from = status_bounds(now or timezone.now())
    if followup.due_time is None:
        if followup.due_on < today:
            return OVERDUE
        return DUE if followup.due_on == today else UPCOMING
    at = datetime.combine(followup.due_on, followup.due_time)
    if at <= overdue_from:
        return OVERDUE
    return DUE if at <= due_from else UPCOMING


def _at_or_before(moment: datetime) -> Q:
    """A timed follow-up whose Cairo wall time is at or before ``moment`` (naive)."""
    return Q(due_time__isnull=False) & (
        Q(due_on__lt=moment.date()) | Q(due_on=moment.date(), due_time__lte=moment.time())
    )


def status_filter(status: str, now: datetime | None = None) -> Q:
    """The rows of one status, as ``followup_status`` decides it, for a queryset filter."""
    if status == DONE:
        return Q(done_at__isnull=False)
    if status == CANCELLED:
        return Q(cancelled_at__isnull=False)
    today, due_from, overdue_from = status_bounds(now or timezone.now())
    is_open = Q(done_at__isnull=True, cancelled_at__isnull=True)
    overdue = (Q(due_time__isnull=True) & Q(due_on__lt=today)) | _at_or_before(overdue_from)
    due_or_overdue = (Q(due_time__isnull=True) & Q(due_on__lte=today)) | _at_or_before(due_from)
    if status == OVERDUE:
        return is_open & overdue
    if status == DUE:
        return is_open & due_or_overdue & ~overdue
    if status == UPCOMING:
        return is_open & ~due_or_overdue
    raise ValueError(status)


# --- "My follow-ups" tabs and the 7-day strip (PR C5, §6) -------------------------------------------------------------

OVERDUE_TAB, TODAY_TAB, UPCOMING_TAB, DONE_TAB = "overdue", "today", "upcoming", "done"
TABS = (OVERDUE_TAB, TODAY_TAB, UPCOMING_TAB, DONE_TAB)
STRIP_DAYS = 7


def tab_filter(tab: str, now: datetime | None = None) -> Q:
    """The rows of one tab of "My follow-ups". The three open tabs split the open follow-ups exactly, by the Cairo day:

    - ``overdue``: overdue (``status_filter``);
    - ``today``: not overdue and due today or before (a timed one of yesterday still in its 30-minute grace);
    - ``upcoming``: due after today, whatever its status (one due at 00:10 tomorrow is already ``due`` at 23:50);
    - ``done``: done (cancelled ones are in no tab).
    """
    if tab == DONE_TAB:
        return status_filter(DONE, now)
    now = now or timezone.now()
    today = timezone.localtime(now).date()
    is_open = Q(done_at__isnull=True, cancelled_at__isnull=True)
    overdue = status_filter(OVERDUE, now)
    if tab == OVERDUE_TAB:
        return overdue
    if tab == TODAY_TAB:
        return is_open & Q(due_on__lte=today) & ~overdue
    if tab == UPCOMING_TAB:
        return is_open & Q(due_on__gt=today)
    raise ValueError(tab)


def strip_days(now: datetime | None = None) -> list[date]:
    """The 7 Cairo days of the strip, today first."""
    today = timezone.localtime(now or timezone.now()).date()
    return [today + timedelta(days=offset) for offset in range(STRIP_DAYS)]


def week_of(day: date) -> tuple[date, date]:
    """The first and last day of the Cairo calendar week holding ``day``: Sunday to Saturday, as the panel's calendar
    draws it (the weekend, Friday and Saturday, ends it)."""
    first = day - timedelta(days=(day.weekday() + 1) % 7)
    return first, first + timedelta(days=6)
