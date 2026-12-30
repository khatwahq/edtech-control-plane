"""The library of reports (Screen 82, docs/design/reports.md §9): each report as an Excel file, and when it was last
downloaded. A file is made from the page's own answer to the same reader (``views.ReportView.report``), so it holds
nothing that the page would not show. ``reports.export`` is needed too, and the step-up of every export (decision 56).
**Every attempt is audited**, a refused one too, never with a figure or a name. Nothing is stored."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException

from accounts import services as accounts
from audit import services as audit
from exports import services as exports
from rbac import services as rbac

from . import files, views

LANGUAGES = exports.labels.LANGUAGES
PERMISSION = "reports.export"
FILTERS = ("period", "from", "to", "client")


@dataclass(frozen=True)
class Report:
    page: str  # the page that shows it, by its place in the API
    view: type[views.ReportView] | None  # None: its page has no data yet
    names: tuple[str, str]  # English, Arabic


REPORTS = {
    "overview": Report("overview", views.OverviewView, ("Manager summary", "ملخص المدير")),
    "money": Report("money", views.MoneyView, ("Collections and invoices", "التحصيل والفواتير")),
    "profit": Report("money", views.MoneyView, ("Profit and loss", "الأرباح والخسائر")),
    "client_value": Report("money", views.MoneyView, ("Value of each client", "قيمة كل عميل")),
    "client_health": Report("client-health", views.ClientHealthView, ("Client health", "صحة العملاء")),
    "learning": Report("learning", None, ("Students and learning", "الطلاب والتعلّم")),
    "khatwa_ai": Report("khatwa-ai", views.KhatwaAiView, ("Khatwa AI use and margin", "استخدام وهامش Khatwa AI")),
    "sales": Report("sales", views.SalesView, ("CRM sales", "مبيعات CRM")),
    "crm_activity": Report("crm-activity", views.CrmActivityView, ("CRM follow-up", "متابعة CRM")),
    "operations": Report("operations", views.OperationsView, ("Servers and deployments", "السيرفرات والنشر")),
}


@dataclass(frozen=True)
class ReportFile:
    name: str
    content: bytes
    sha256: str


def _may_export(user) -> bool:
    return rbac.effective_permissions(user).get(PERMISSION) == "all"


def listed(user) -> list[dict]:
    """The reports whose page opens for the caller, and the one that has no data yet when any does."""
    may, newest = _may_export(user), audit.newest_by("reports.exported", "report")
    opened = {key for key, report in REPORTS.items() if report.view is not None and report.view.allows(user)}
    return [
        {
            "report": key,
            "page": report.page,
            "name": dict(zip(LANGUAGES, report.names, strict=True)),
            "ready": report.view is not None,
            "can_export": may and report.view is not None,
            "last_exported_at": newest[key].isoformat() if key in newest else None,
        }
        for key, report in REPORTS.items()
        if key in opened or (report.view is None and opened)
    ]


def _attempt(data) -> dict:
    """What the audit may say of a request: a known report and language, never the caller's own text."""
    data = data if hasattr(data, "get") else {}
    key, language = data.get("report"), data.get("language")
    return {
        "report": key if isinstance(key, str) and key in REPORTS else None,
        "language": language if isinstance(language, str) and language in LANGUAGES else None,
        "filter_period": None,
        "filter_from": None,
        "filter_to": None,
        "filter_client": None,
    }


def _audit(actor, request, attempt: dict, **extra) -> None:
    audit.record(
        "reports.exported",
        actor=actor,
        target_type="report",
        outcome=audit.REFUSED if "refusal" in extra else audit.SUCCESS,
        request=request,
        details={**attempt, **extra},
    )


def refuse_throttled(actor, data, *, request) -> None:
    _audit(actor, request, _attempt(data), refusal="throttled")


def create(actor, data, *, request) -> ReportFile:
    attempt = _attempt(data)
    try:
        return _create(actor, data, attempt, request)
    except Exception as exc:  # the transaction is rolled back by now: the refusal is recorded in its own
        code = str(getattr(exc, "code", "") or exc.default_code) if isinstance(exc, APIException) else "failed"
        _audit(actor, request, attempt, refusal=code)
        raise


def _allowed(user, report: Report) -> None:
    if not _may_export(user) or not report.view.allows(user):
        raise exports.Forbidden(f"You need {PERMISSION} and what this report's page needs.", "permission_denied")


def _about(answer: dict, names: tuple[str, str], language: str) -> list[tuple[str, object]]:
    """The lines above the figures: which report, of which days and client."""
    before, client = answer.get("compared_with") or {}, answer.get("client") or {}
    day = files.day
    return [
        ("report", names[LANGUAGES.index(language)]),
        ("from", day(answer["period"]["from"])),
        ("to", day(answer["period"]["to"])),
        ("compared_from", day(before.get("from"))),
        ("compared_to", day(before.get("to"))),
        ("client", client.get("name")),
        ("own_leads", files.own_leads(language) if answer.get("scope") == "own" else None),
        ("made", timezone.localdate()),
    ]


def _create(actor, data, attempt: dict, request) -> ReportFile:
    if not hasattr(data, "get") or set(data) - {"report", "language", *FILTERS}:
        raise exports.Invalid("Send report, language, and the page's period and client.", "invalid_request")
    if attempt["report"] is None:
        raise exports.Invalid("There is no such report.", "unknown_report")
    if attempt["language"] is None:
        raise exports.Invalid("The languages are en and ar.", "unknown_language")
    key, language = attempt["report"], attempt["language"]
    report = REPORTS[key]
    if report.view is None:
        raise exports.Invalid("This report has no data yet.", "report_not_ready")
    params = {name: data[name] for name in FILTERS if data.get(name) is not None}
    if not all(isinstance(text, str) for text in params.values()):
        raise exports.Invalid("The period and the client are text.", "invalid_filters")
    _allowed(actor, report)
    # outside the transaction: the Khatwa AI page asks its service, and no lock waits for a network
    answer = report.view().report(actor, params)
    client = answer.get("client") or {}
    attempt.update(
        filter_period=answer["period"]["name"],
        filter_from=answer["period"]["from"],
        filter_to=answer["period"]["to"],
        filter_client=client.get("id"),
    )
    sheets = files.sheets(key, answer, _about(answer, report.names, language), language)
    content = exports.xlsxfile.workbook(sheets, right_to_left=language == "ar")
    digest = hashlib.sha256(content).hexdigest()
    with transaction.atomic():
        locked, _ = rbac.lock_actor(actor)
        _allowed(locked, report)  # still, now that nothing can take it away before the audit says it
        rbac.require_session(locked, request)
        # last, so that a proof is spent only on a file that is otherwise allowed; one code, one file
        accounts.require_step_up(getattr(request, "staff_session", None), exports.PURPOSE)
        _audit(locked, request, attempt, sheets=len(sheets), sha256=digest)
    return ReportFile(f"report-{key}-{timezone.localtime():%Y-%m-%d-%H%M}.xlsx", content, digest)
