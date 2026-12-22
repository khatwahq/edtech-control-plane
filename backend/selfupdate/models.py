"""Previews and update requests of the panel itself. A row's ``pk.hex`` is the request id the host's dispatcher answers
under. Owners only: no permission of the catalog lists these rows. The audit log holds the history."""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from core.models import BaseModel


class Preview(BaseModel):
    class State(models.TextChoices):
        QUEUED = "queued"  # waiting for the worker
        DISPATCHED = "dispatched"  # in the host's inbox
        DONE = "done"  # the host answered (``result`` says how)

    requested_by = models.ForeignKey("accounts.StaffUser", on_delete=models.PROTECT, related_name="+")
    to_commit = models.CharField(max_length=40)
    state = models.CharField(max_length=10, choices=State.choices, default=State.QUEUED)
    # "ok", the dispatcher's own word ("dry_run_failed", "not_on_main", ...) or the worker's ("no_answer", "bad_answer")
    result = models.CharField(max_length=40, blank=True)
    from_commit = models.CharField(max_length=40, blank=True)  # what the host says is running
    detail = models.JSONField(default=dict, blank=True)  # the host's summary, bounded (selfupdate.spool.read_answer)
    log = models.TextField(blank=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class UpdateRequest(BaseModel):
    class State(models.TextChoices):
        WAITING = "waiting"  # for a second Owner
        APPROVED = "approved"  # cancellable until the worker takes it
        DISPATCHED = "dispatched"  # in the host's inbox: no way back
        FINISHED = "finished"  # the host ran it (``result``: "ok" or how it failed)
        REFUSED = "refused"  # stopped before anything ran, by the worker or the host
        NO_ANSWER = "no_answer"  # the host never answered: a person checks the server
        CANCELLED = "cancelled"
        EXPIRED = "expired"

    class Rule(models.TextChoices):
        SECOND_PERSON = "second_person"
        SINGLE_HOLDER = "single_holder"  # an Owner alone while no other Owner can approve
        OWNER_BYPASS = "owner_bypass"  # an Owner alone past another Owner

    ACTIVE = (State.WAITING, State.APPROVED, State.DISPATCHED)

    preview = models.ForeignKey(Preview, on_delete=models.PROTECT, related_name="+")
    from_commit = models.CharField(max_length=40)
    to_commit = models.CharField(max_length=40)
    state = models.CharField(max_length=10, choices=State.choices)
    requested_by = models.ForeignKey("accounts.StaffUser", on_delete=models.PROTECT, related_name="+")
    requester_session = models.ForeignKey(
        "accounts.UserSession", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    rule = models.CharField(max_length=13, choices=Rule.choices)
    alone_reason = models.CharField(max_length=500, blank=True)  # never in the audit log
    approved_by = models.ForeignKey(
        "accounts.StaffUser", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    approver_session = models.ForeignKey(
        "accounts.UserSession", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    cancelled_by = models.ForeignKey(
        "accounts.StaffUser", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    result = models.CharField(max_length=40, blank=True)
    detail = models.JSONField(default=dict, blank=True)
    log = models.TextField(blank=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # one update at a time, whatever the code above it does
            models.UniqueConstraint(
                models.Value(1),
                condition=Q(state__in=["waiting", "approved", "dispatched"]),
                name="selfupdate_one_active_request",
            ),
        ]
