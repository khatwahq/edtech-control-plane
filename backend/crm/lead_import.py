"""Leads from a file (docs/design/crm.md §13): first ``check``, which writes no lead and says what would happen to each
row, then ``save``, which does exactly that or nothing.

**One set of rules.** A row goes through ``ProspectCreateSerializer`` and the checks of ``services.create_prospect``,
and becomes a lead through the same code as one typed by hand. This module only turns headings and words into that
serializer's fields. A stage, source or package is found by the name the panel shows, among those that
can be chosen now.

**What was checked is what is saved.** ``check`` answers a ``check_hash`` over the file's sha256, the chosen assignee,
stage and source and the result of every row. ``save`` gets the file again, works the result out again under its locks,
and refuses (409 ``check_changed``) when the hash differs: another file, another choice, or a panel that changed
meanwhile (a new lead with one of the numbers, a stage switched off).

**Once.** One file is imported once: ``LeadImport.file_sha256`` is unique, and imports run one at a time (an advisory
lock). The same request again, by the same person, answers what the first one did; anyone else, or another choice, gets
409 ``already_imported``. The duplicate check alone would not do: a lead without a contact has no duplicate.

**Duplicates** are those of a single create (``services._check_duplicates``): a lead anywhere with the same number or
address, whoever may see it, and the answer says only that there is one. Also an earlier row of the file. They are
skipped; nothing here changes a lead.

Lock order (DEVELOPMENT.md): 1. the actor's account row and the assignee's; 2a. the import's advisory lock (no prospect
row is locked: they are only inserted); 3. the session, then the step-up; 5. the audit event, one for the whole file."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from decimal import Decimal

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounts import services as accounts
from audit import services as audit
from finance.services import exponent
from rbac import services as rbac

from . import contacts, import_files, services
from .exceptions import Conflict, Forbidden, Invalid
from .models import CONTACT_FIELDS, LeadImport, Priority, Prospect, ProspectActivity, Source, Stage
from .serializers import ProspectCreateSerializer

PERMISSION = PURPOSE = "crm.import"
CREATE, DUPLICATE, INVALID = "create", "duplicate", "invalid"  # what happens to a row
_LOCK = 734_600  # pg advisory lock: one import at a time
_BATCH = 500

# The heading of each column: as the API names it, in English, in Arabic. Where the leads export has the same column
# these are its headings (exports.labels; tests/crm/test_import.py compares them): exports reads crm, never the reverse.
# The export's masked phone has another heading on purpose: a masked number is no number.
HEADINGS = {
    "name": ("name", "Name", "الاسم"),
    "brand_name": ("brand_name", "Brand", "البراند"),
    "subject": ("subject", "Subject", "المادة"),
    "phone": ("phone", "Phone", "التليفون"),
    "whatsapp": ("whatsapp", "WhatsApp", "واتساب"),
    "email": ("email", "Email", "الإيميل"),
    "stage": ("stage_name", "Stage", "المرحلة"),
    "source": ("source_name", "Source", "المصدر"),
    "priority": ("priority", "Priority", "الأولوية"),
    "estimate_amount": ("estimate_amount", "Estimate", "القيمة المتوقعة"),
    "estimate_currency": ("estimate_currency", "Estimate currency", "عملة التقدير"),
    "package": ("package_name", "Package", "الباقة"),
    "notes": ("notes", "Notes", "ملاحظات"),
}
PRIORITIES = {
    Priority.HIGH: ("high", "High", "عالية"),
    Priority.MEDIUM: ("medium", "Medium", "متوسطة"),
    Priority.LOW: ("low", "Low", "منخفضة"),
}
_COLUMN_OF = {"estimate_minor": "estimate_amount"}  # the serializer's field -> the file's column

_SPELLINGS = str.maketrans("أإآىة", "ااايه")  # people write these either way
_UNSEEN = re.compile("[\u061c\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")  # marks Arabic text brings along
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬،", "0123456789" * 2 + ".,,")  # noqa: RUF001  (Arabic separators, meant)
_AMOUNT = re.compile(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,3})?")
_EGYPT_WITHOUT_PLUS = re.compile(r"201[0-9]{9}")


def _key(text: str) -> str:
    return " ".join(_UNSEEN.sub("", text).split()).casefold()


def _heading(text: str) -> str:
    return _key(text).translate(_SPELLINGS)


_FIELD_OF = {_heading(word): field for field, words in HEADINGS.items() for word in words}
_PRIORITY_OF = {_heading(word): str(code) for code, words in PRIORITIES.items() for word in words}


# --- who --------------------------------------------------------------------------------------------------------------


def may_import(actor, action: str, *, request=None) -> None:
    """Checked by the view before it reads the file (403, recorded as ``action``); checked again under the lock."""
    audit.refusals(action, target_type="lead_import")(_may_import)(actor, request=request)


def _may_import(actor, *, request=None) -> None:
    _require_import(rbac.effective_permissions(actor), actor)


def _require_import(permissions: dict[str, str], actor) -> None:
    if PERMISSION not in permissions:
        raise Forbidden("You need the crm.import permission.", "permission_denied")
    services._require_manage(permissions, actor, None)


def record_throttled(actor, action: str, *, request) -> None:
    audit.record(
        action,
        actor=actor,
        target_type="lead_import",
        outcome=audit.REFUSED,
        request=request,
        details={"refusal": "throttled"},
    )


def check_size(size: int) -> None:
    if size > settings.CRM_IMPORT["MAX_BYTES"]:
        raise import_files.too_big(settings.CRM_IMPORT["MAX_BYTES"])


# --- a row of the file -> the fields of a new lead --------------------------------------------------------------------


def _columns(cells: list[str]) -> tuple[dict[int, str], list[dict]]:
    """``{place: field}`` of the heading row, and the columns that are not read."""
    fields: dict[int, str] = {}
    ignored = []
    for place, cell in enumerate(cells):
        field = _FIELD_OF.get(_heading(cell))
        if field is None:
            if cell:
                ignored.append({"column": place + 1, "heading": cell[:100]})
        elif field in fields.values():
            refusal = Invalid("Two columns have the same heading.", "repeated_column")
            refusal.extra = {"field": field}
            raise refusal
        else:
            fields[place] = field
    if "name" not in fields.values():
        raise Invalid("The first row must hold the headings, and one of them must be Name.", "name_column_missing")
    return fields, ignored


def _choices() -> dict[str, dict[str, str]]:
    """What a stage, source or package cell may say: the name, or the slug, of one that can be chosen now."""
    # guard: unscoped-ok: reference data (the pipeline's stages), the same for everyone
    stages = Stage.objects.filter(kind=Stage.Kind.OPEN, is_active=True).values_list("slug", "name")
    # guard: unscoped-ok: reference data (sources), the same for everyone
    sources = Source.objects.filter(is_active=True).values_list("slug", "name")
    packages = services.packages().filter(archived_at__isnull=True).values_list("pk", "name")
    by_word = {
        field: {**{_key(slug): slug for slug, _ in rows}, **{_key(name): slug for slug, name in rows}}
        for field, rows in (("stage", list(stages)), ("source", list(sources)))
    }
    return {**by_word, "package": {_key(name): str(pk) for pk, name in packages}}


def _phone(text: str) -> str:
    """Excel drops the + of a number it takes for a number: ``201...`` with 12 digits is Egypt's own code, not a number
    inside Egypt, which never has 12."""
    digits = text.translate(_DIGITS)
    return "+" + digits if _EGYPT_WITHOUT_PLUS.fullmatch(digits) else text


def _minor(text: str, currency: str) -> int | None:
    amount = text.translate(_DIGITS)
    if not _AMOUNT.fullmatch(amount) or len(amount) > 24:
        return None
    minor = Decimal(amount.replace(",", "")).scaleb(exponent(currency))
    return int(minor) if minor == minor.to_integral_value() else None


def _data(cells: dict[str, str], choices: dict) -> tuple[dict, dict[str, str]]:
    """The cells as the create form would send them, and the problems found on the way (``{field: code}``)."""
    data: dict = {"name": ""}
    problems: dict[str, str] = {}
    currency = cells.get("estimate_currency", "").upper()
    for field, text in cells.items():
        if isinstance(text, import_files.Formula):
            problems[field] = "formula"
        elif not text:
            continue
        elif field in choices:
            data[field] = choices[field].get(_key(text))
            if data[field] is None:
                problems[field] = "not_available"
        elif field == "priority":
            data[field] = _PRIORITY_OF.get(_heading(text), text)
        elif field == "estimate_amount":
            data["estimate_minor"] = _minor(text, currency)
            if data["estimate_minor"] is None:
                problems[field] = "invalid"
        elif field == "estimate_currency":
            data[field] = currency
        else:
            data[field] = _phone(text) if field in ("phone", "whatsapp") else text
    return data, problems


class _Rules:
    """The single create's own validation, over many rows."""

    def __init__(self):
        self.whole = ProspectCreateSerializer()
        self.parts = ProspectCreateSerializer(partial=True)

    def __call__(self, data: dict, problems: dict[str, str]) -> dict:
        """The valid values of ``data``; the code of each other one goes to ``problems`` (one already there stays)."""
        given = {field: value for field, value in data.items() if _COLUMN_OF.get(field, field) not in problems}
        if "name" not in given:
            given["name"] = "-"  # its own problem is known: this one keeps the other fields' problems coming
        try:
            valid = dict(self.whole.run_validation(given))
        except ValidationError as exc:
            codes = exc.get_codes()
            for field, found in codes.items():
                problems.setdefault(_COLUMN_OF.get(field, field), found[0])
            valid = dict(self.parts.run_validation({k: v for k, v in given.items() if k not in codes}))
        if "name" in problems:
            valid.pop("name", None)
        try:
            estimate = services._estimate(valid)
        except ValidationError as exc:
            for field in exc.detail:  # the amount and its currency go together
                if not {"estimate_amount", "estimate_currency"} & set(problems):
                    problems[_COLUMN_OF.get(field, field)] = "required"
            estimate = {"estimate_minor": None, "estimate_currency": ""}
        return {**valid, **estimate}


def _identities(data: dict) -> set[tuple[str, str]]:
    """What makes two leads one: ``("phone", number)``, a phone and a WhatsApp number alike, ``("email", address)``."""
    return {("email" if field == "email" else "phone", data[field]) for field in CONTACT_FIELDS if data.get(field)}


# --- what would happen ------------------------------------------------------------------------------------------------


def _read(content: bytes, name: str) -> dict:
    """The file as rows of cells by field: everything that needs no lock and no lead."""
    check_size(len(content))
    table = import_files.read(content, name, max_rows=settings.CRM_IMPORT["MAX_ROWS"])
    if not table.rows:
        raise Invalid("This file is empty.", "file_empty")
    (_, heading), *rows = table.rows
    fields, ignored = _columns(heading)
    if not rows:
        raise Invalid("There are no rows under the headings.", "file_empty")
    unnamed = {place for _, cells in rows for place, cell in enumerate(cells) if cell}
    unnamed -= {place for place, cell in enumerate(heading) if cell}
    ignored += [{"column": place + 1, "heading": ""} for place in unnamed]
    return {
        "type": table.kind,
        "sheets": table.sheets,
        "sha256": hashlib.sha256(content).hexdigest(),
        "columns": list(fields.values()),
        "ignored_columns": sorted(ignored, key=lambda column: column["column"]),
        "rows": [
            (number, {field: cells[place] for place, field in fields.items() if place < len(cells)})
            for number, cells in rows
        ],
    }


def _work_out(file: dict, *, assignee_id, stage: str, source: str | None) -> tuple[dict, list[dict]]:
    """The answer of the check, and the data of the leads to create. A fixed number of queries, whatever the rows."""
    choices, rules = _choices(), _Rules()
    rows = []
    for number, cells in file["rows"]:
        data, problems = _data(cells, choices)
        data = {"stage": stage, "source": source, **data}
        rows.append((number, rules(data, problems), problems))
    taken = services.taken_contacts({one for _, data, _ in rows for one in _identities(data)})
    first: dict[tuple[str, str], int] = {}  # a contact of a row to create -> that row's number
    answers, new = [], []
    for number, data, problems in rows:
        identities = _identities(data)
        earlier = sorted(first[one] for one in identities if one in first)
        duplicate = None
        if identities & taken:
            duplicate = {"of": "lead", "row": None}  # that there is one, never which (§9.2)
        elif earlier:
            duplicate = {"of": "row", "row": earlier[0]}
        result = INVALID if problems else DUPLICATE if duplicate else CREATE
        if result == CREATE:
            first.update(dict.fromkeys(identities, number))
            new.append(data)
        answers.append(
            {
                "row": number,
                "result": result,
                "values": _shown(data),
                "problems": [{"field": field, "code": code} for field, code in sorted(problems.items())],
                "duplicate": duplicate,
            }
        )
    count = Counter(row["result"] for row in answers)
    answer = {
        "file": {name: file[name] for name in ("type", "sheets", "sha256")},
        "columns": file["columns"],
        "ignored_columns": file["ignored_columns"],
        "assignee": str(assignee_id) if assignee_id else None,
        "stage": stage,
        "source": source,
        "totals": {
            "rows": len(answers),
            "create": count[CREATE],
            "duplicate": count[DUPLICATE],
            "invalid": count[INVALID],
            "create_without_contact": sum(not _identities(data) for data in new),
        },
        "rows": answers,
    }
    answer["check_hash"] = hashlib.sha256(json.dumps(answer, sort_keys=True).encode()).hexdigest()
    return answer, new


def _shown(data: dict) -> dict:
    """A row's values as they would be saved, each contact masked as the lead's page masks it; null for one that is
    missing or has a problem."""
    package = data.get("package")
    return {
        **{field: data.get(field) or None for field in (*services.TEXT_FIELDS, "stage", "source")},
        "priority": data.get("priority") or str(Priority.MEDIUM),
        "estimate_minor": data["estimate_minor"],
        "estimate_currency": data["estimate_currency"] or None,
        "package": str(package) if package else None,
        "contacts": {field: contacts.mask(field, data.get(field)) for field in CONTACT_FIELDS},
    }


def _prepare(actor, permissions: dict[str, str], file: dict, form: dict, target) -> tuple[dict, list[dict]]:
    """Under the actor's lock: may they, for this assignee, and what would happen."""
    _require_import(permissions, actor)
    chosen = "assignee" in form and form["assignee"] != actor.pk
    if chosen:
        services._check_first_assignee(permissions, actor, target)
    stage = services._open_stage(form["stage"]) if form.get("stage") else services.first_open_stage()
    source = services._source(form.get("source"))
    return _work_out(file, assignee_id=form["assignee"] if chosen else actor.pk, stage=stage.slug, source=source)


def _target(actor, form: dict):
    wanted = form.get("assignee")
    return services._assignee(wanted) if wanted is not None and wanted != actor.pk else None


def _details(answer: dict) -> dict:
    return {
        "file_type": answer["file"]["type"],
        "sha256": answer["file"]["sha256"],
        "rows": answer["totals"]["rows"],
        "duplicates": answer["totals"]["duplicate"],
        "invalid": answer["totals"]["invalid"],
        **{"assignee_id": answer["assignee"], "stage": answer["stage"], "source": answer["source"]},
    }


# --- check and save ---------------------------------------------------------------------------------------------------


@audit.refusals("crm.import_checked", target_type="lead_import")
def check(actor, form: dict, *, request=None) -> dict:
    """What ``save`` would do with this file. Writes nothing but its audit event."""
    file = _read(form["content"], form["name"])
    target = _target(actor, form)
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor, others=[target.pk] if target else [])
        answer, _ = _prepare(actor, permissions, file, form, target)
        rbac.require_session(actor, request)
        # guard: unscoped-ok: whether this very file was imported; the caller holds it, and learns nothing else
        imported = LeadImport.objects.filter(file_sha256=file["sha256"]).exists()
        audit.record(
            "crm.import_checked",
            actor=actor,
            target_type="lead_import",
            request=request,
            details={"to_create": answer["totals"]["create"], **_details(answer)},
        )
    return {**answer, "already_imported": imported}


@audit.refusals("crm.leads_imported", target_type="lead_import")
def save(actor, form: dict, *, request=None) -> tuple[LeadImport, bool]:
    """Creates every lead the check said it would, or none. Returns the import, and whether it was made before by this
    same request."""
    file = _read(form["content"], form["name"])
    target = _target(actor, form)
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor, others=[target.pk] if target else [])
        _require_import(permissions, actor)
        # guard: unscoped-ok: an advisory lock, no rows read
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_LOCK])
        # guard: unscoped-ok: the import of this very file, if there is one; shown only to the person who made it
        before = LeadImport.objects.filter(file_sha256=file["sha256"]).first()
        if before is not None:
            rbac.require_session(actor, request)
            if before.created_by_id == actor.pk and before.check_hash == form["check_hash"]:
                return before, True
            raise Conflict("This file was already imported.", "already_imported")
        answer, new = _prepare(actor, permissions, file, form, target)
        if answer["check_hash"] != form["check_hash"]:
            raise Conflict("The file or the leads changed since the check. Check it again.", "check_changed")
        if not new:
            raise Invalid("No row of this file can be imported.", "nothing_to_import")
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)
        row = LeadImport.objects.create(
            created_by=actor,
            file_type=file["type"],
            file_sha256=file["sha256"],
            check_hash=answer["check_hash"],
            created_count=len(new),
            duplicate_count=answer["totals"]["duplicate"],
            invalid_count=answer["totals"]["invalid"],
        )
        _create(actor, new, row, answer["assignee"])
        audit.record(
            "crm.leads_imported",
            actor=actor,
            target_type="lead_import",
            target_id=row.pk,
            request=request,
            details={"created": len(new), **_details(answer)},
        )
    return row, False


def _create(actor, new: list[dict], row: LeadImport, assignee_id: str | None) -> None:
    now = timezone.now()
    leads = [services._new_prospect(actor, data, assignee_id=assignee_id) for data in new]
    Prospect.objects.bulk_create(leads, batch_size=_BATCH)
    ProspectActivity.objects.bulk_create(
        [
            ProspectActivity(
                prospect=lead,
                kind="created",
                occurred_at=now,
                author=actor,
                to_stage=lead.stage_id,
                assignee_id=assignee_id,
                lead_import=row,
            )
            for lead in leads
        ],
        batch_size=_BATCH,
    )
