"""The partners: their register, their default shares and what each put into the company or lent it.

**Never revenue, an expense or a payment** (docs/design/partners.md): no report, dashboard or export reads these
tables. Every write needs ``finance.partners.manage`` and a fresh step-up (``finance.partners``), and is audited with
ids, kinds and days, **never a name, a share, an amount or free text**. No text may hold a card or account number.

- **shares**: one request records rows for one or more partners from one day; it names the history's version (its
  number of rows), so two people never overwrite each other unseen. Any total is stored; ``shares_on`` says whether
  the day's shares are usable (exactly 10,000 basis points).
- **entries**: a contribution, a loan or a repayment. A partner's loans less repayments, in each currency, never go
  below zero **on any day**: a repayment beyond that is refused, and so is reversing a loan that was already repaid.

Lock order (DEVELOPMENT.md): the actor, the partner rows by ascending id, the session, the
step-up, the write and the audit event.
"""

from __future__ import annotations

from datetime import date, timedelta

from django.db import transaction
from django.db.models import BigIntegerField, Case, F, Sum, When
from django.utils import timezone

from audit import services as audit
from core.currencies import require_listed
from core.periods import EARLIEST
from finance.services import cairo_today
from rbac import services as rbac

from .exceptions import Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .ledger import whole
from .models import FULL_SHARE, NOTE_MAX, PARTNERS_MANAGE, Partner, PartnerEntry, PartnerShare
from .services import currency, name, save_named, step_up, text, without_number

PURPOSE = "finance.partners"  # the step-up purpose (accounts.services.STEP_UP_PURPOSES)
MAX_AHEAD = timedelta(days=3660)  # a share starts at most about ten years ahead
Kind = PartnerEntry.Kind
_NO_NUMBER = "Never a card or account number here: a text with 6 or more digits is refused."


def _require(permissions: dict) -> None:
    if PARTNERS_MANAGE not in permissions:
        raise Forbidden(f"You need the {PARTNERS_MANAGE} permission.", "permission_denied")


# Checked by the view before it reads the request or looks anything up (as in ``services``).
@audit.refusals("finance.partner_saved", target_type="partner")
def may_save(actor, *, request=None) -> None:
    _require(rbac.effective_permissions(actor))


@audit.refusals("finance.partner_shares_recorded", target_type="partner")
def may_record_shares(actor, *, request=None) -> None:
    _require(rbac.effective_permissions(actor))


@audit.refusals("finance.partner_entry_recorded", target_type="partner_entry")
def may_record(actor, *, request=None) -> None:
    _require(rbac.effective_permissions(actor))


@audit.refusals("finance.partner_entry_reversed", target_type="partner_entry")
def may_reverse(actor, *, request=None) -> None:
    _require(rbac.effective_permissions(actor))


def _actor(actor):
    actor, permissions = rbac.lock_actor(actor)
    _require(permissions)
    return actor


def _locked_partner(pk) -> Partner | None:
    # guard: unscoped-ok: the partner named, locked; the caller holds finance.partners.manage (scope all)
    return Partner.objects.select_for_update(no_key=True).filter(pk=pk).first()


def _free_text(value) -> str:
    return without_number(text(value, NOTE_MAX), _NO_NUMBER)


# --- the register --------------------------------------------------------------------------------------------------


def _clean(values: dict) -> dict:
    cleaned = {}
    if "name" in values:
        cleaned["name"] = without_number(name(values["name"]), _NO_NUMBER)
    if "active" in values:
        cleaned["active"] = bool(values["active"])
    return cleaned


def _audit_saved(row: Partner, actor, request, *, created: bool, fields: list[str]) -> None:
    audit.record(
        "finance.partner_saved",
        actor=actor,
        target_type="partner",
        target_id=row.pk,
        request=request,
        details={"partner_id": str(row.pk), "created": created, "fields": sorted(fields)},
    )


@audit.refusals("finance.partner_saved", target_type="partner")
def create(actor, values: dict, *, request=None) -> Partner:
    with transaction.atomic():
        actor = _actor(actor)
        cleaned = _clean(values)
        if "name" not in cleaned:
            raise Invalid("Give a name.", "name_required")
        step_up(actor, request, PURPOSE)
        row = Partner(**cleaned, created_by=actor)
        save_named(row, None)
        _audit_saved(row, actor, request, created=True, fields=list(cleaned))
    return row


def _has_share(partner: Partner) -> bool:
    """Whether the partner has a share above zero today or from a later day. Of one day's rows only the last recorded
    counts, as in :func:`shares_on`: a share corrected to zero is no share."""
    today = cairo_today()
    # guard: unscoped-ok: the locked partner's own rows
    rows = PartnerShare.objects.filter(partner=partner)
    current = rows.filter(starts_on__lte=today).order_by("-starts_on", "-recorded_at").first()
    later = rows.filter(starts_on__gt=today).order_by("starts_on", "-recorded_at", "id").distinct("starts_on")
    return bool(current and current.share_bps) or any(row.share_bps for row in later)


@audit.refusals("finance.partner_saved", target_type="partner")
def update(actor, pk, values: dict, *, version, request=None) -> Partner:
    if version is None:
        raise VersionRequired("Send the version you changed.", "version_required")
    with transaction.atomic():
        actor = _actor(actor)
        row = _locked_partner(pk)
        if row is None:
            raise NotFound("This partner does not exist.", "not_found")
        if row.version != version:
            raise StaleVersion()
        cleaned = _clean(values)
        changed = [field for field, value in cleaned.items() if getattr(row, field) != value]
        if not changed:
            return row  # nothing to write: no step-up spent, nothing audited
        if "active" in changed and not cleaned["active"] and _has_share(row):
            raise Conflict("Set this partner's share to zero first.", "partner_has_share")
        step_up(actor, request, PURPOSE)
        for field in changed:
            setattr(row, field, cleaned[field])
        row.version += 1
        save_named(row, [*changed, "version", "updated_at"])
        _audit_saved(row, actor, request, created=False, fields=changed)
    return row


# --- the shares ----------------------------------------------------------------------------------------------------


def shares_on(rows, day: date) -> dict:
    """The default shares in force on ``day``, from ``rows`` (a scoped ``PartnerShare`` queryset). They are ``usable``
    only when they add up to exactly 10,000; otherwise ``code`` says why not."""
    found = (
        rows.filter(starts_on__lte=day)
        .order_by("partner_id", "-starts_on", "-recorded_at", "id")
        .distinct("partner_id")
        .select_related("partner")
    )
    shares = sorted((row for row in found if row.share_bps), key=lambda row: (row.partner.name, str(row.partner_id)))
    total = sum(row.share_bps for row in shares)
    code = None if total == FULL_SHARE else "shares_not_complete" if shares else "no_shares"
    return {"shares": shares, "total_bps": total, "usable": code is None, "code": code}


@audit.refusals("finance.partner_shares_recorded", target_type="partner")
def record_shares(actor, *, starts_on, shares: list[dict], version, request=None) -> None:
    if version is None:
        raise VersionRequired("Send the version of the shares you changed.", "version_required")
    if not isinstance(starts_on, date) or not EARLIEST <= starts_on <= cairo_today() + MAX_AHEAD:
        raise Invalid("Give the day the shares start.", "invalid_date")
    wanted = [line["partner"] for line in shares]
    if len(set(wanted)) != len(wanted):
        raise Invalid("One line for each partner.", "repeated_line")
    with transaction.atomic():
        actor = _actor(actor)
        # guard: unscoped-ok: every partner, locked by id, so the history cannot move under its version
        partners = {row.pk: row for row in Partner.objects.select_for_update(no_key=True).order_by("id")}
        if PartnerShare.objects.count() != version:  # guard: unscoped-ok: the history's version, under those locks
            raise StaleVersion()
        for line in shares:
            partner = partners.get(line["partner"])
            if partner is None:
                raise Invalid("This partner does not exist.", "unknown_partner")
            if line["share_bps"] and not partner.active:
                raise Invalid("This partner is switched off.", "inactive_partner")
        step_up(actor, request, PURPOSE)
        now = timezone.now()
        for line in shares:
            # guard: unscoped-ok: system write under the partner locks
            PartnerShare.objects.create(
                partner=partners[line["partner"]],
                share_bps=line["share_bps"],
                starts_on=starts_on,
                recorded_by=actor,
                recorded_at=now,
            )
        audit.record(
            "finance.partner_shares_recorded",
            actor=actor,
            target_type="partner",
            request=request,
            details={"partner_ids": sorted(map(str, wanted)), "starts_on": starts_on.isoformat()},
        )


# --- contributions, loans and repayments ---------------------------------------------------------------------------

# a reversal counts against the row it cancels
NET = Sum(
    Case(
        When(reverses__isnull=False, then=-F("amount_minor")), default=F("amount_minor"), output_field=BigIntegerField()
    )
)


def _dealt_in(partner, code: str) -> str | None:
    """``code`` if this partner has an entry in it, reversed ones included: a wrong entry can be reversed and recorded
    again after its currency was hidden."""
    # guard: unscoped-ok: one fact about the locked partner, for the currencies list's exception
    return code if PartnerEntry.objects.filter(partner=partner, currency=code).exists() else None


def _loans_cover(partner_id, code: str, day: date, change: int) -> bool:
    """Whether the partner's loans less repayments in one currency stay at zero or above on every day once ``change``
    is added on ``day``. Called under the partner lock."""
    # guard: unscoped-ok: the locked partner's own loans and repayments
    rows = PartnerEntry.objects.filter(partner_id=partner_id, currency=code, kind__in=[Kind.LOAN, Kind.LOAN_REPAYMENT])
    days = {day: change}
    for row in rows.order_by().values("happened_on", "kind").annotate(net=NET):
        signed = int(row["net"]) if row["kind"] == Kind.LOAN else -int(row["net"])
        days[row["happened_on"]] = days.get(row["happened_on"], 0) + signed
    outstanding = 0
    for when in sorted(days):
        outstanding += days[when]
        if outstanding < 0:
            return False
    return True


def _audit_details(row: PartnerEntry) -> dict:
    return {
        "entry_id": str(row.pk),
        "partner_id": str(row.partner_id),
        "kind": str(row.kind),
        "month": f"{row.happened_on:%Y-%m}",
    }


@audit.refusals("finance.partner_entry_recorded", target_type="partner_entry")
def record(
    actor, *, partner, kind: str, happened_on, amount_minor, currency_code: str, note: str = "", request=None
) -> PartnerEntry:
    if kind not in Kind.values:
        raise Invalid("Choose a contribution, a loan or a loan repayment.", "invalid_kind")
    if not isinstance(happened_on, date) or happened_on < EARLIEST:
        raise Invalid("Give the day it happened.", "invalid_date")
    if happened_on > cairo_today():
        raise Invalid("The day cannot be in the future (Cairo).", "happened_in_future")
    values = {
        "kind": kind,
        "happened_on": happened_on,
        "amount_minor": whole(amount_minor),
        "currency": currency(currency_code),
        "note": _free_text(note),
    }
    with transaction.atomic():
        actor = _actor(actor)
        row = _locked_partner(partner)
        if row is None:
            raise Invalid("This partner does not exist.", "unknown_partner")
        repays = kind == Kind.LOAN_REPAYMENT
        if not repays:  # a repayment needs a loan in its currency (below), and a loan can always be repaid
            require_listed(values["currency"], "currency", kept=_dealt_in(row, values["currency"]))
        if not row.active and not repays:  # what the company still owes can always be repaid
            raise Invalid("This partner is switched off.", "inactive_partner")
        if repays and not _loans_cover(row.pk, values["currency"], happened_on, -values["amount_minor"]):
            raise Conflict(
                "The repayment is more than this partner's outstanding loans in this currency.",
                "repayment_exceeds_loans",
            )
        step_up(actor, request, PURPOSE)
        # guard: unscoped-ok: system write under the partner lock
        entry = PartnerEntry.objects.create(partner=row, recorded_by=actor, recorded_at=timezone.now(), **values)
        audit.record(
            "finance.partner_entry_recorded",
            actor=actor,
            target_type="partner_entry",
            target_id=entry.pk,
            request=request,
            details=_audit_details(entry),
        )
    return entry


@audit.refusals("finance.partner_entry_reversed", target_type="partner_entry")
def reverse(actor, entry_id, *, reason: str, request=None) -> PartnerEntry:
    reason = _free_text(reason)
    if not reason:
        raise Invalid("Give the reason for the reversal.", "reason_required")
    with transaction.atomic():
        actor = _actor(actor)
        # guard: unscoped-ok: the entry named; it never changes, so it is read before its partner is locked
        original = PartnerEntry.objects.filter(pk=entry_id).first()
        if original is None:
            raise NotFound("This entry does not exist.", "not_found")
        _locked_partner(original.partner_id)  # a second reversal and a repayment wait here
        if original.reverses_id:
            raise Conflict("A reversal cannot be reversed: record the entry again.", "cannot_reverse_reversal")
        # guard: unscoped-ok: whether the entry was reversed already, under the partner lock
        if PartnerEntry.objects.filter(reverses=original).exists():
            raise Conflict("This entry has already been reversed.", "already_reversed")
        if original.kind == Kind.LOAN and not _loans_cover(
            original.partner_id, original.currency, original.happened_on, -original.amount_minor
        ):
            raise Conflict("This loan was already repaid: reverse the repayment first.", "loan_already_repaid")
        step_up(actor, request, PURPOSE)
        # guard: unscoped-ok: system write under the partner lock
        entry = PartnerEntry.objects.create(
            partner_id=original.partner_id,
            kind=original.kind,
            happened_on=original.happened_on,
            amount_minor=original.amount_minor,
            currency=original.currency,
            reverses=original,
            reason=reason,
            recorded_by=actor,
            recorded_at=timezone.now(),
        )
        audit.record(
            "finance.partner_entry_reversed",
            actor=actor,
            target_type="partner_entry",
            target_id=original.pk,
            request=request,
            details={**_audit_details(entry), "reversed_entry_id": str(original.pk), "reason_given": True},
        )
    return entry


def balances(rows) -> list[dict]:
    """Per partner and currency, from ``rows`` (a scoped ``PartnerEntry`` queryset): what they contributed, lent and
    were repaid, net of reversals, and what is outstanding. Currencies are never added."""
    found: dict[tuple, dict] = {}
    grouped = rows.order_by().values("partner_id", "partner__name", "currency", "kind").annotate(net=NET)
    for row in grouped:
        key = (row["partner__name"], str(row["partner_id"]), row["currency"])
        found.setdefault(key, dict.fromkeys(Kind.values, 0))[row["kind"]] = int(row["net"])
    return [
        {
            "partner": {"id": pk, "name": label},
            "currency": code,
            "contributed_minor": nets[Kind.CONTRIBUTION],
            "lent_minor": nets[Kind.LOAN],
            "repaid_minor": nets[Kind.LOAN_REPAYMENT],
            "outstanding_minor": nets[Kind.LOAN] - nets[Kind.LOAN_REPAYMENT],
        }
        for (label, pk, code), nets in sorted(found.items())
        if any(nets.values())
    ]
