"""Making an export (decision 56). One transaction in the global lock order (DEVELOPMENT.md, "Lock order"): the actor's
account row, the actor's session confirmed live, the audit event last. **Every attempt is audited**, a refused one
too: the dataset, the filters (codes and ids; only their names for ``filter_names_only``), the row count and the
file's sha256, never a value from a row. The file is made in memory and returned; nothing is stored."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException

from accounts import services as accounts
from audit import services as audit
from rbac import services as rbac

from . import (  # noqa: F401  (parsers, throttles: for the report files, reports.library)
    csvfile,
    labels,
    parsers,
    throttles,
    xlsxfile,
)
from .datasets import DATASETS, Dataset
from .exceptions import Forbidden, Invalid

PURPOSE = "exports.create"
FORMATS = ("csv", "xlsx")


@dataclass(frozen=True)
class ExportFile:
    name: str
    content: bytes
    sha256: str
    format: str


def _may(dataset: Dataset, held: dict) -> bool:
    needed = (dataset.permission, *dataset.also)
    return all(key in held for key in needed) and any(key in held for key in dataset.readers)


def available(user) -> list[dict]:
    """What the caller may export now."""
    held = rbac.effective_permissions(user)
    return [
        {"dataset": dataset.key, "formats": list(FORMATS), "filters": list(dataset.filters().fields)}
        for dataset in DATASETS.values()
        if _may(dataset, held)
    ]


def _audit(actor, request, attempt: dict, **extra) -> None:
    filters = attempt["filters"]
    refusal = extra.get("refusal")
    names = None
    if filters and DATASETS[attempt["dataset"]].filter_names_only:
        names, filters = sorted(filters), {}
    details = {
        "dataset": attempt["dataset"],
        "format": attempt["format"],
        "language": attempt["language"],
        "filter_client": _plain(filters.get("client")),
        "filter_period": filters.get("period"),
        "filter_status": filters.get("status"),
        "filter_stage": filters.get("stage"),
        "filter_kind": filters.get("kind"),
        "filter_include_archived": filters.get("include_archived"),
        "filter_from": _plain(filters.get("from")),
        "filter_to": _plain(filters.get("to")),
        "filter_vendor": _plain(filters.get("vendor")),
        "filter_category": _plain(filters.get("category")),
        "filter_service": filters.get("service"),
        "filter_recurring": filters.get("recurring"),
        "filter_paid_from": True if filters.get("paid_from") else None,  # that it was given, never the label
        **({"filter_names": names} if names else {}),
        "row_count": extra.get("row_count"),
        "sha256": extra.get("sha256"),
    }
    if refusal:
        details["refusal"] = refusal
    audit.record(
        "exports.created",
        actor=actor,
        target_type="export",
        outcome=audit.REFUSED if refusal else audit.SUCCESS,
        request=request,
        details=details,
    )


def _plain(value):
    return value if value is None or isinstance(value, bool) else str(value)


def _attempt(data) -> dict:
    """What the audit may say of a request: a known dataset and format, never the caller's own text."""
    data = data if hasattr(data, "get") else {}
    name, form, language = data.get("dataset"), data.get("format"), data.get("language")
    return {
        "dataset": name if isinstance(name, str) and name in DATASETS else None,
        "format": form if isinstance(form, str) and form in FORMATS else None,
        "language": language if isinstance(language, str) and language in labels.LANGUAGES else None,
        "filters": {},  # filled once they are validated
    }


def refuse_throttled(actor, data, *, request) -> None:
    _audit(actor, request, _attempt(data), refusal="throttled")


def create(actor, data, *, request) -> ExportFile:
    attempt = _attempt(data)
    try:
        return _create(actor, data, attempt, request)
    except Exception as exc:  # the transaction is rolled back by now: the refusal is recorded in its own
        code = str(getattr(exc, "code", "") or exc.default_code) if isinstance(exc, APIException) else "failed"
        _audit(actor, request, attempt, refusal=code)
        raise


def _create(actor, data, attempt: dict, request) -> ExportFile:
    if not hasattr(data, "get") or set(data) - {"dataset", "format", "filters", "language"}:
        raise Invalid("Send dataset, format, language and filters.", "invalid_request")
    if attempt["dataset"] is None:
        raise Invalid("There is no such dataset.", "unknown_dataset")
    dataset = DATASETS[attempt["dataset"]]
    with transaction.atomic():
        actor, held = rbac.lock_actor(actor)
        if not _may(dataset, held):
            needed = " and ".join((dataset.permission, " or ".join(dataset.readers), *dataset.also))
            raise Forbidden(f"You need these permissions: {needed}.", "permission_denied")
        if attempt["format"] is None:
            raise Invalid("The formats are csv and xlsx.", "unknown_format")
        if attempt["language"] is None and data.get("language") is not None:
            raise Invalid("The languages are en and ar.", "unknown_language")
        given = data.get("filters")
        given = {} if given is None else given
        serializer = dataset.filters(data=given)
        if not isinstance(given, dict) or not serializer.is_valid():
            raise Invalid("Some filters are unknown or invalid.", "invalid_filters")
        filters = attempt["filters"] = dict(serializer.validated_data)
        rows = dataset.rows(actor, held, filters)
        content = _render(dataset, rows, attempt["format"], attempt["language"])
        digest = hashlib.sha256(content).hexdigest()
        rbac.require_session(actor, request)
        # last, so that a proof is spent only on an export that is otherwise allowed; one code, one file
        accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)
        _audit(actor, request, attempt, row_count=len(rows), sha256=digest)
    form = attempt["format"]
    name = f"{dataset.key}-{timezone.localtime():%Y-%m-%d-%H%M}.{form}"
    return ExportFile(name=name, content=content, sha256=digest, format=form)


def _render(dataset: Dataset, rows: list[dict], form: str, language: str | None) -> bytes:
    """With a ``language``, a file for a person (``labels``); without, the API's own column names and codes."""
    headings = columns = list(dataset.columns)
    if language is not None:
        headings, columns, rows = labels.for_a_person(dataset.columns, rows, language)
    if form == "csv":
        return csvfile.render(columns, rows, headings)
    sheet = labels.DATASETS[dataset.key][labels.LANGUAGES.index(language or "en")]
    return xlsxfile.render(headings, columns, rows, sheet=sheet, right_to_left=language == "ar")
