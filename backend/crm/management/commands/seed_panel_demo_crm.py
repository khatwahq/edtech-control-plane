"""Part of ``seed_panel_demo`` (development only; run that command, not this one): the sales CRM.

Through ``crm.pipeline`` and ``crm.services``: a few pipeline rows of the seed's own (a stage, a lost reason, two
sources, one of them deactivated: C7's editable pipeline), then 18 made-up leads (``Sample Prospect 01`` ...) spread
over every active open stage and Lost, assigned to the demo Owner, the two sample sellers or nobody, each with logged
activities of every kind, a note and follow-ups (overdue, due today and upcoming), so "My follow-ups" and its badge
are not empty for the Owner. Most have an estimate, in one of two currencies, and some one of the seed's own packages.
Contacts are ``+20 100 000 02xx`` and ``prospectNN@example.test``.

Converted (PR C6): one more lead, ``Sample Prospect 19``, converted through ``crm.services.convert`` (fleet's own
``create_client`` and ``add_contact`` inside it) into the seed's client ``Sample Client 06`` (``sample-client-06``),
which the seed then marks as its own (``notes``: ``MARK``, through ``fleet.services.update_client``), in the same
transaction. A client with that slug but not the mark, or the lead without its mark, is left alone and reported.

Only the seed's own rows: a lead is the seed's when its notes are the seed's mark (``MARK``). A lead with one of the
seed's names but not its mark, or holding one of its phone numbers or addresses, is left alone and reported. A
pipeline row has no field for a mark, so the seed cannot tell its own from another's: it makes its reserved rows
(names ending `` (demo)``) only when no row has that name, sets them up in the same run, and never changes or reuses
a pipeline row that is already there. The pipeline rows the panel ships with are read (a lead is put in a stage,
from a source), never changed.

One direct write: a follow-up can only be set for today or later, and becomes overdue with time. The overdue ones are
set through the service for today, then their due date is moved back (``due_on``).
"""

import argparse
from datetime import time, timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.models import StaffUser
from crm import contacts, pipeline, services
from crm.exceptions import Conflict
from crm.models import FollowUp, Prospect, Source, Stage
from fleet import services as fleet
from fleet.models import Client

SUBJECTS = ("English", "Mathematics", "Physics", "Chemistry", "Arabic", "Biology")
EXTRA = (
    (pipeline.STAGES, "Sample Trial (demo)", {"color": "info"}, True),
    (pipeline.LOST_REASONS, "Sample budget frozen (demo)", {"requires_description": False}, True),
    (pipeline.SOURCES, "Sample Partner Network (demo)", {}, True),
    (pipeline.SOURCES, "Sample Old Campaign (demo)", {}, False),  # deactivated: kept, no longer offered
)
SELLERS = ("demo-seed-staff1@example.test", "demo-seed-staff2@example.test")
SELLER_NAMES = ("Sample Seller A", "Sample Seller B")  # the seed's own (rbac's seed_panel_demo_staff)
LEADS = 18
MARK = "seed_panel_demo: made-up data of the local demo. Edit this note and the demo seed leaves the row alone."
PACKAGES = {1: "Sample Starter", 2: "Sample Standard", 3: "Sample Complete"}  # by number % 4; monitoring.panel_demo's
LOST = {17: ("price", ""), 18: ("other", "Made-up reason: the client paused every new project this year.")}
CONVERTED = 19  # the lead converted into the seed's client below (PR C6)
CONVERTED_CLIENT = ("sample-client-06", "Sample Client 06")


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
        found = StaffUser.objects.filter(email__in=SELLERS, name__in=SELLER_NAMES, activated_at__isnull=False)
        sellers = list(found.order_by("email"))
        assignees = [context.actor.pk, *(seller.pk for seller in sellers), None]
        # guard: unscoped-ok: reference data (the pipeline), read to spread the leads over it
        stages = list(Stage.objects.filter(kind=Stage.Kind.OPEN, is_active=True).order_by("order"))
        # guard: unscoped-ok: reference data (the pipeline), read to spread the leads over it
        sources = list(Source.objects.filter(is_active=True).order_by("order"))
        for number in range(1, LEADS + 1):
            self._lead(number, stages, sources, assignees)
        self._converted(sources)

    def _pipeline(self) -> None:
        self.reason = None  # the seed's lost reason, when this run made it
        for kind, name, values, active in EXTRA:
            # guard: unscoped-ok: whether a pipeline row has this name (reference data, read by every CRM user)
            if kind.model.objects.filter(name__iexact=name).exists():
                continue  # made by an earlier run, or by someone else: left alone either way (module docstring)
            row = pipeline.create(self.context.actor, kind, data={"name": name, **values}, request=self.context.request)
            self.context.count("pipeline rows")
            if not active:
                pipeline.update(
                    self.context.actor, kind, row, changes={"is_active": False}, version=row.version,
                    request=self.context.request,
                )  # fmt: skip
            if kind is pipeline.LOST_REASONS:
                self.reason = row.slug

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
            **self._interest(number),
        }
        try:
            prospect = services.create_prospect(
                actor, data=data, assignee_id=assignees[number % len(assignees)], request=request
            )
        except Conflict as exc:  # another lead holds this phone or address: not the seed's, left alone
            if exc.code not in {"duplicate_contact"}:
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

    def _interest(self, number: int) -> dict:
        """A made-up estimate (every fourth lead has none) and one of the seed's own packages, when it is there."""
        name = PACKAGES.get(number % 4)
        if name is None:
            return {}
        package = services.packages().filter(name=name, description__endswith=MARK, archived_at__isnull=True).first()
        return {
            "estimate_minor": number * 250_000 if number % 3 else number * 10_000,
            "estimate_currency": "EGP" if number % 3 else "USD",
            "package": package.pk if package else None,
        }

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

    def _converted(self, sources: list) -> None:
        """One lead converted into a client of the seed's own (module docstring)."""
        actor, request = self.context.actor, self.context.request
        name = f"Sample Prospect {CONVERTED:02d}"
        slug, client_name = CONVERTED_CLIENT
        if self.context.mine(Prospect, "lead", {"name": name}, lambda row: row.notes == MARK) is not None:
            return  # converted by an earlier run, or a stranger's lead: left alone either way
        if self.context.mine(Client, "client", {"slug": slug}, lambda row: row.notes == MARK) is not None:
            return  # the slug is taken (a stranger's is reported): the conversion would be refused, so no lead either
        phone = contacts.normalize("phone", f"+20 100 000 0{200 + CONVERTED}")
        data = {
            "name": name,
            "brand_name": f"Sample Brand {CONVERTED:02d}",
            "subject": SUBJECTS[CONVERTED % len(SUBJECTS)],
            "source": sources[0].slug,
            "notes": MARK,
            "whatsapp": phone,  # no phone: the copied contact takes the WhatsApp number (§3 step 4)
            "email": contacts.normalize("email", f"prospect{CONVERTED:02d}@example.test"),
        }
        try:
            prospect = services.create_prospect(actor, data=data, request=request)
        except Conflict as exc:
            if exc.code not in {"duplicate_contact"}:
                raise
            self.context.skipped.append(f"lead ({name}: another lead holds its contact)")
            return
        self.context.count("leads")
        services.log_activity(
            actor, prospect,
            data={"kind": "demo", "outcome": "held", "duration_minutes": 40, "body": f"Made-up demo with {name}.",
                  "occurred_at": timezone.now() - timedelta(days=3)},
            request=request,
        )  # fmt: skip
        prospect.refresh_from_db()
        _prospect, client = services.convert(
            actor, prospect, slug=slug, name=client_name, copy_contact=True, version=prospect.version, request=request
        )
        client.refresh_from_db()  # add_contact raised its version
        fleet.update_client(actor, client, changes={"notes": MARK}, version=client.version, request=request)
        self.context.count("converted leads")
        self.context.count("clients")
