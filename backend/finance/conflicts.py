"""Resolving a conflicting monthly report (FQ12, decision 44), the Deal CRM's duplicate-lead merge applied to finance.

Two reports of one (client, period, version) with different bytes: the ingest keeps the first as the
``MonthlyReport`` and each other one as a ``MonthlyReportCandidate`` (``finance.monthly``), with a critical alert per
candidate that nothing closes by itself. A person with ``finance.view`` **and** ``finance.manage`` compares them side
by side and picks the right one, with a **fresh step-up** (purpose ``finance.report_resolve``, single use, spent only
on a resolution that would happen):

- **keep** (``"kept"``): the report already held stays; the open candidates become ``rejected``.
- **a candidate**: a new ``MonthlyReport`` row is made from the candidate's bytes (signed by a trusted key when it
  came in; refused if that key has since been revoked, ``candidate_key_revoked``), with the daily check run again for
  it. It ``supersedes`` the kept row, which becomes ``rejected`` (not ``superseded``: it was never a valid report of
  its version, and ``superseded`` stays the mark of an older version). The candidate becomes ``chosen``, the others
  ``rejected``. Refused ``409 conflict_outdated`` when a higher version of the period is held: a newer report has
  already settled the numbers, so only "keep" is left, which just closes the conflict.

Then every conflict alert of that version is resolved, and ``finance.monthly_report_conflict_resolved`` is audited with
the ids, the period, the version, the choice, the SHA-256 of both sides and whether the period is already invoiced:
**never an amount**. An issued invoice is never changed by a resolution, as by a correction (design/finance.md §2.4):
it keeps citing the report it was issued from; the screen says the period is invoiced before the person confirms, and
the difference is shown and alerted (``finance.corrections``), and a ``finance.manage`` holder decides on a credit
note or an adjustment (F5a's tools).

**The conflict's version** (optimistic locking): the number of its candidates plus the number already decided. A new
candidate or a resolution raises it, so two people resolving at once cannot both win: the second gets ``409
stale_version`` with the current version, and nothing changed.

Lock order: the actor (step 1), the ``Client`` row (step 2b), the client's ``MonthlyReport`` rows of the period, the
version's candidates (as the ingest takes them), then the session (step 3), the step-up, the writes, the alerts (step
2d) and the audit events (last).
"""

from __future__ import annotations

from django.db import transaction

from accounts import services as accounts
from audit import services as audit
from fleet.models import Client
from notifications import services as alerts
from notifications.models import Alert
from rbac import services as rbac

from . import corrections, monthly
from . import monthly_schema as schema
from .exceptions import Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .models import MANAGE, VIEW, Invoice, MonthlyReport, MonthlyReportCandidate, ReportSigningKey

PURPOSE = "finance.report_resolve"  # the step-up purpose (accounts.services.STEP_UP_PURPOSES)
KEPT = "kept"
Open = MonthlyReportCandidate.State.OPEN


def _require(permissions: dict) -> None:
    if VIEW not in permissions or MANAGE not in permissions:
        raise Forbidden(f"You need the {VIEW} and {MANAGE} permissions.", "permission_denied")


# Checked by the view before it reads the request or looks anything up: a refused caller gets 403 (audited), never a
# 400 or a 404 that would say whether a report exists. The service checks again under its locks.
@audit.refusals("finance.monthly_report_conflict_resolved", target_type="client")
def may_resolve(actor, *, request=None) -> None:
    _require(rbac.effective_permissions(actor))


def conflict_version(candidates: list[MonthlyReportCandidate]) -> int:
    """Raised by every new candidate and every decision: never the same value for two different states."""
    return len(candidates) + sum(1 for row in candidates if row.state != Open)


def open_alerts(client_id, kept: MonthlyReport) -> list[str]:
    """The dedupes of this version's open conflict alerts: one per kept candidate, and the one of the reports refused
    past ``MAX_CANDIDATES``. An alert of the latter can be open with no open candidate (all already decided): "keep"
    then just closes it, so no conflict alert is ever left open with no way to close it."""
    prefix = monthly.conflict_dedupe_prefix(client_id, kept.period, kept.version)
    # guard: unscoped-ok: system path; the open conflict alerts of one version, read to show or resolve them
    rows = Alert.objects.filter(dedupe__startswith=prefix, resolved_at__isnull=True).values_list("dedupe", flat=True)
    return sorted(rows)


def invoiced(client_id, period) -> bool:
    """An issued (or overdue) invoice of the period exists. A resolution never changes it (design/finance.md §2.4, as
    for a correction): the person decides on a credit note or an adjustment; the flag is shown and audited."""
    # guard: unscoped-ok: system path; whether the period is invoiced, a flag only (no amount, no number)
    return Invoice.objects.filter(
        client_id=client_id,
        period=period,
        charges_only=False,  # an invoice of service charges only uses no report (§4.6)
        status__in=[Invoice.Status.ISSUED, Invoice.Status.OVERDUE],
    ).exists()


def _locked(report_id) -> tuple[Client, MonthlyReport, list[MonthlyReport], list[MonthlyReportCandidate]]:
    # guard: unscoped-ok: the report the caller named; the caller holds finance.view and finance.manage (checked first)
    found = MonthlyReport.objects.filter(pk=report_id).values_list("client_id", "period").first()
    if found is None:
        raise NotFound("This report does not exist.", "not_found")
    # guard: unscoped-ok: the report's client, locked (step 2b)
    client = Client.objects.select_for_update(no_key=True).get(pk=found[0])
    # guard: unscoped-ok: the locked client's reports of the period, locked as the ingest locks them
    held = list(MonthlyReport.objects.select_for_update().filter(client=client, period=found[1]).order_by("version"))
    kept = next(row for row in held if str(row.pk) == str(report_id))
    candidates = list(
        # guard: unscoped-ok: the version's candidates, locked after the reports (as the ingest does)
        MonthlyReportCandidate.objects.select_for_update()
        .filter(client=client, period=kept.period, version=kept.version)
        .order_by("received_at", "id")
    )
    return client, kept, held, candidates


@audit.refusals("finance.monthly_report_conflict_resolved", target_type="client")
def resolve(actor, report_id, *, choice: str, version: int | None, request=None) -> MonthlyReport:
    """Resolves the conflict of the version ``report_id`` holds; returns the report that now counts."""
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        client, kept, held, candidates = _locked(report_id)
        if version is None:
            raise VersionRequired("Name the version this decision was made on.", "version_required")
        if version != conflict_version(candidates):
            raise StaleVersion()
        open_rows = [row for row in candidates if row.state == Open]
        dedupes = open_alerts(client.pk, kept)
        if kept.state == MonthlyReport.State.REJECTED or not (open_rows or dedupes):
            raise Conflict("This conflict is already resolved.", "conflict_closed")
        chosen = None
        if choice not in (KEPT,):
            chosen = next((row for row in open_rows if str(row.pk) == str(choice)), None)
            if chosen is None:
                raise Invalid("Choose the kept report or one of the open candidates.", "unknown_choice")
            newer = [row.version for row in held if row.version > kept.version and row.state != "rejected"]
            if newer:
                raise Conflict(
                    f"Version {max(newer)} of this month already settled the numbers: keep the first report.",
                    "conflict_outdated",
                )
            if chosen.signer.state == ReportSigningKey.State.REVOKED:
                raise Conflict("The key that signed this report has been revoked.", "candidate_key_revoked")
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)
        for row in open_rows:
            row.state = MonthlyReportCandidate.State.CHOSEN if row is chosen else MonthlyReportCandidate.State.REJECTED
            row.save(update_fields=["state", "updated_at"])
        counts = kept if chosen is None else _replace(actor, client, kept, chosen, request)
        for dedupe in dedupes:
            alerts.resolve_alert(dedupe)
        corrections.evaluate(client, kept.period)  # the month's numbers are certain again (design/finance.md §2.4)
        audit.record(
            "finance.monthly_report_conflict_resolved",
            actor=actor,
            target_type="client",
            target_id=client.pk,
            request=request,
            details={
                "client_id": str(client.pk),
                "period": f"{kept.period:%Y-%m}",
                "version": kept.version,
                "chosen": KEPT if chosen is None else str(chosen.pk),
                "report_id": str(counts.pk),
                "kept_payload_sha256": kept.payload_sha256,
                "candidate_payload_sha256": [row.payload_sha256 for row in open_rows],
                "chosen_payload_sha256": counts.payload_sha256,
                "invoiced": invoiced(client.pk, kept.period),
            },
        )
    return counts


def _replace(actor, client: Client, kept: MonthlyReport, chosen: MonthlyReportCandidate, request) -> MonthlyReport:
    """The candidate's bytes become the version's report; the kept row is rejected and superseded by it."""
    payload = bytes(chosen.payload)
    report = schema.parse(payload)  # parsed when it came in; the same bytes parse the same
    kept.state = MonthlyReport.State.REJECTED
    kept.save(update_fields=["state", "updated_at"])
    check, mismatch = monthly.daily_check(client, report)
    # guard: unscoped-ok: the write of a resolution; the caller holds finance.view and finance.manage
    row = MonthlyReport.objects.create(
        client=client,
        server_id=chosen.server_id,
        period=chosen.period,
        version=chosen.version,
        payload=payload,
        payload_sha256=chosen.payload_sha256,
        signature=bytes(chosen.signature),
        signer_id=chosen.signer_id,
        received_at=chosen.received_at,
        late=chosen.received_at >= monthly.due_at(chosen.period),
        totals=chosen.totals,
        daily_check=check,
        mismatch_days=mismatch,
        supersedes=kept,
    )
    # the same event the ingest writes for a report it accepts: finance_verify_reports checks every row against it
    audit.record(
        "finance.monthly_report_accepted",
        actor=actor,
        target_type="client",
        target_id=client.pk,
        request=request,
        details={
            "client_id": str(client.pk),
            "server_id": str(chosen.server_id),
            "report_id": str(row.pk),
            "period": f"{chosen.period:%Y-%m}",
            "version": chosen.version,
            "supersedes_version": kept.version,
            "payload_sha256": chosen.payload_sha256,
            "check": check,
            "late": row.late,
            "candidate_id": str(chosen.pk),
        },
    )
    return row
