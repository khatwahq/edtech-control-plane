"""Part of ``seed_panel_demo`` (development only; run that command, not this one): the vendors and their expenses.

Eight made-up vendors, one or more of each way of billing, through the vendor and ledger services with a step-up proof
for each write. A vendor with a due date has two expenses, on its last two due dates; a prepaid one has one, today.
Amounts, rates and labels are invented, and no real vendor is named.

Only the seed's own rows: a vendor's mark is its note. Expenses are written once, in the transaction that adds their
vendor, so a later run adds nothing.
"""

import argparse

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from expenses import billing, ledger, services
from expenses.models import ExpenseCategory, Vendor

MARK = "seed_panel_demo: made-up data of the local demo. Edit this note and the demo seed leaves the row alone."
CARD = "Demo card A"
HOME = "EGP"
RATES = {"EUR": "56.4", "USD": "50"}  # made up
VENDORS = (
    # name, what it is for, category, service, billing, due day, due month, currency, paid from, amount (minor units)
    ("Sample Hosting", "Client servers", "servers", "lms", "subscription", 5, None, "EUR", CARD, 6890),
    ("Sample Mailer", "Platform emails", "tools", "lms", "subscription", 9, None, "USD", CARD, 2000),
    ("Sample Shield", "Domain protection", "domains", "", "subscription", 10, None, "USD", CARD, 2500),
    ("Sample Speech", "Speech scoring", "ai", "khatwa_ai", "postpaid", 22, None, "USD", CARD, 6240),
    ("Sample Domains", "Domains", "domains", "", "yearly", 8, 12, "USD", CARD, 1200),
    ("Sample Writer", "AI feedback text", "ai", "khatwa_ai", "prepaid", None, None, "USD", CARD, 4000),
    ("Sample Writer Two", "Backup for AI text", "ai", "khatwa_ai", "prepaid", None, None, "USD", CARD, 2000),
    ("Sample Stream", "Video streaming", "video", "vstream", "prepaid", None, None, HOME, "Demo wallet", 148000),
)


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
        # guard: unscoped-ok: the installed categories, by their fixed names
        categories = dict(ExpenseCategory.objects.filter(active=True).values_list("slug", "pk"))
        for name, purpose, category, service, kind, day, month, currency, paid_from, amount in VENDORS:
            if category not in categories:
                context.skipped.append(f"vendor ({name}): its category is switched off or gone")
                continue
            vendor = context.mine(Vendor, "vendor", {"name__iexact": name}, lambda row: row.note == MARK)
            if vendor is None:
                context.prove(services.PURPOSE)
                values = {
                    "name": name,
                    "purpose": purpose,
                    "category": categories[category],
                    "currency": currency,
                    "paid_from": paid_from,
                    "service": service,
                    "billing": kind,
                    "due_day": day,
                    "due_month": month,
                    "owner": context.actor.pk,
                    "note": MARK,
                }
                vendor = services.create_vendor(context.actor, values, request=context.request)
                context.count("vendors")
                self._expenses(context, vendor, amount)

    def _expenses(self, context, vendor: Vendor, amount: int) -> None:
        cycle = {"subscription": "monthly", "yearly": "yearly"}.get(vendor.billing, "")
        rate = RATES.get(vendor.currency)
        for day in self._days(vendor, context.today):
            context.prove(services.PURPOSE)
            ledger.record(
                context.actor,
                spent_on=day,
                vendor=vendor.pk,
                amount_minor=amount,
                currency_code=vendor.currency,
                fx_rate=rate,
                fx_currency=HOME if rate else "",
                paid_from_label=vendor.paid_from,
                recurring=bool(cycle),
                cycle=cycle,
                note=MARK,
                request=context.request,
            )
            context.count("expenses")

    @staticmethod
    def _days(vendor: Vendor, today) -> list:
        """The vendor's last two due dates up to today; today for one without a due date."""
        if not billing.has_due_date(vendor):
            return [today]
        start = today.replace(year=today.year - 3, day=1)
        due = billing.coming(vendor, start)
        days = []
        while due <= today:
            days.append(due)
            due = billing.following(vendor, due)
        return days[-2:]
