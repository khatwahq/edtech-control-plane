"""Part of ``seed_panel_demo`` (development only; run that command, not this one): the sales CRM.

Through ``crm.pipeline`` and ``crm.services``: a few pipeline rows of the seed's own (a stage, a lost reason, two
sources, one of them deactivated: C7's editable pipeline), then 18 made-up leads (``Sample Prospect 01`` ...) spread
over every active open stage and Lost, assigned to the demo Owner, the two sample sellers or nobody, each with logged
activities of every kind, a note and follow-ups (overdue, due today and upcoming), so "My follow-ups" and its badge
are not empty for the Owner. Contacts are ``+20 100 000 02xx`` and ``prospectNN@example.test``.

Not seeded: Converted. A lead reaches it only by the conversion (PR C6), which is not built.

Only the seed's own rows: a lead is the seed's when its notes are the seed's mark (``MARK``); a pipeline row, which
has no such field, when its name ends with the reserved `` (demo)`` and the audit event that created it carries the
seed's request id (``REQUEST_PREFIX``). Any other row with one of these names, or a lead holding one of the seed's
phone numbers or addresses, is left alone and reported. The pipeline rows the panel ships with are read (a lead is
put in a stage, from a source), never changed.

One direct write: a follow-up can only be set for today or later, and becomes overdue with time. The overdue ones are
set through the service for today, then their due date is moved back (``due_on``).
"""

import argparse
from datetime import time, timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.models import StaffUser
from audit.models import AuditEvent
from crm import contacts, pipeline, services
from crm.exceptions import Conflict
from crm.models import FollowUp, Prospect, Source, Stage

SUBJECTS = ("English", "Mathematics", "Physics", "Chemistry", "Arabic", "Biology")
EXTRA = (
    (pipeline.STAGES, "Sample Trial (demo)", {"color": "info"}, True),
    (pipeline.LOST_REASONS, "Sample budget frozen (demo)", {"requires_description": False}, True),
    (pipeline.SOURCES, "Sample Partner Network (demo)", {}, True),
    (pipeline.SOURCES, "Sample Old Campaign (demo)", {}, False),  # deactivated: kept, no longer offered
)
SELLERS = ("demo-seed-staff1@example.test", "demo-seed-staff2@example.test")
LEADS = 18
MARK = "seed_panel_demo: made-up data of the local demo. Edit this note and the demo seed leaves the row alone."
REQUEST_PREFIX = "demo-seed-"  # monitoring.panel_demo.REQUEST_PREFIX (crm does not import monitoring)
LOST = {17: ("price", ""), 18: ("other", "Made-up reason: the client paused every new project this year.")}


def allowed() -> bool:
    module = getattr(settings, "SETTINGS_MODULE", "") or ""
    return bool(settings.DEBUG) and not module.endswith(".prod")


class Command(BaseCommand):
    help = "Part of seed_panel_demo (development only): run seed_panel_demo, not this command."

    def add_arguments(self, parser):
        parser.add_argument("--context", default=None, help=argparse.SUPPRESS)  # given by seed_panel_demo only

    def handle(self, *args, context=None, **options):
        if context is None or isinstance(context, str) or not allowed():
            raise CommandError("Run seed_panel_demo (development only), not this part of it. Nothing was written.")
        self.context = context
        self._pipeline()
        # guard: unscoped-ok: the seed's own sellers, by their keys
        sellers = list(StaffUser.objects.filter(email__in=SELLERS, activated_at__isnull=False).order_by("email"))
        assignees = [context.actor.pk, *(seller.pk for seller in sellers), None]
        # guard: unscoped-ok: reference data (the pipeline), read to spread the leads over it
        stages = list(Stage.objects.filter(kind=Stage.Kind.OPEN, is_active=True).order_by("order"))
        sources = list(Source.objects.filter(is_active=True).order_by("order"))  # guard: unscoped-ok: as above
        for number in range(1, LEADS + 1):
            self._lead(number, stages, sources, assignees)

    def _pipeline(self) -> None:
        self.reason = None  # the seed's own lost reason, when it has one
        for kind, name, values, active in EXTRA:
            row = self.context.mine(kind.model, f"pipeline {kind.name}", {"name__iexact": name}, self._own(kind))
            if not isinstance(row, kind.model | type(None)):
                continue
            if row is None:
                row = pipeline.create(
                    self.context.actor, kind, data={"name": name, **values}, request=self.context.request
                )
                self.context.count("pipeline rows")
            if row.is_active != active:
                pipeline.update(
                    self.context.actor, kind, row, changes={"is_active": active}, version=row.version,
                    request=self.context.request,
                )  # fmt: skip
            if kind is pipeline.LOST_REASONS:
                self.reason = row.slug

    @staticmethod
    def _own(kind):
        def made_by_the_seed(row) -> bool:
            # guard: unscoped-ok: the event that created the row, read for the seed's tag
            return AuditEvent.objects.filter(
                action=kind.action, target_id=str(row.pk), request_id__startswith=REQUEST_PREFIX, details__created=True
            ).exists()

        return made_by_the_seed

    def _lead(self, number: int, stages: list, sources: list, assignees: list) -> None:
        actor, request = self.context.actor, self.context.request
        name = f"Sample Prospect {number:02d}"
        found = self.context.mine(Prospect, "lead", {"name": name}, lambda row: row.notes == MARK)
        if found is not None:  # the seed's own (made by an earlier run), or a stranger's: left alone either way
            return
        phone = contacts.normalize("phone", f"+20 100 000 0{200 + number}")
        data = {
            "name": name,
            "brand_name": f"Sample Brand {number:02d}",
            "subject": SUBJECTS[number % len(SUBJECTS)],
            "source": sources[number % len(sources)].slug,
            "notes": MARK,
            "phone": phone,
            "whatsapp": phone if number % 2 else "",
            "email": contacts.normalize("email", f"prospect{number:02d}@example.test"),
        }
        try:
            prospect = services.create_prospect(
                actor, data=data, assignee_id=assignees[number % len(assignees)], request=request
            )
        except Conflict as exc:  # another lead holds this phone or address: not the seed's, left alone
            if exc.code != "duplicate_contact":
                raise
            self.context.skipped.append(f"lead ({name}: another lead holds its contact)")
            return
        self.context.count("leads")
        now = timezone.now()
        log = [
            ({"kind": "call", "outcome": "answered", "duration_minutes": 8 + number}, 20),
            ({"kind": "whatsapp", "outcome": "replied" if number % 3 else "no_reply"}, 14),
        ]
        if number % 3 == 0:
            log.append(({"kind": "meeting", "outcome": "held", "duration_minutes": 45}, 9))
        if number % 4 == 0:
            log.append(({"kind": "demo", "outcome": "held", "duration_minutes": 30}, 5))
        if number % 5 == 0:
            log.append(({"kind": "call", "outcome": "no_answer"}, 2))
        for values, days in log:
            body = f"Made-up {values['kind']} with {name}."
            services.log_activity(
                actor, prospect, data={**values, "body": body, "occurred_at": now - timedelta(days=days, hours=number)},
                request=request,
            )  # fmt: skip
        services.add_note(actor, prospect, body=f"Made-up note: {name} asked about online exams.", request=request)
        prospect.refresh_from_db()
        if number in LOST:
            reason, description = LOST[number]
            if number == 17 and self.reason:
                reason = self.reason
            services.mark_lost(
                actor, prospect, reason=reason, description=description, version=prospect.version, request=request
            )
            return
        stage = stages[number % len(stages)]
        if stage.slug != prospect.stage_id:
            services.change_stage(actor, prospect, stage=stage.slug, version=prospect.version, request=request)
        self._followups(number, prospect)

    def _followups(self, number: int, prospect: Prospect) -> None:
        actor, request, today = self.context.actor, self.context.request, self.context.today
        plans = [  # (kind, title, days from today, overdue)
            ("call", "Call back about the offer", 0, False),
            ("demo", "Show the exams module", 2 + number % 5, False),
        ]
        if number % 2:
            plans.append(("whatsapp", "Send the price list", 0, True))
        if number % 3 == 0:
            plans.append(("meeting", "Meet the head of studies", 7, False))
        for kind, title, days, overdue in plans:
            data = {"kind": kind, "title": title, "due_on": today + timedelta(days=days)}
            if kind == "meeting":
                data["due_time"] = time(11, 30)
            followup = services.set_followup(actor, prospect, data=data, request=request)
            self.context.count("follow-ups")
            if overdue:  # the one direct write here (module docstring)
                # guard: unscoped-ok: the follow-up the seed has just set
                FollowUp.objects.filter(pk=followup.pk).update(due_on=today - timedelta(days=1 + number % 4))
