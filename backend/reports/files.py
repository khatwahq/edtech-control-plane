"""Each report as sheets (docs/design/reports.md §9): which fields of a page's answer stand in which sheet, and how
they are written. The rows come from the page's own answer, so a file cannot say anything else than the page, nor
anything its reader may not see. A test compares the declarations with real answers: a field is in a sheet or it is
named in ``LEFT_OUT``."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.utils import timezone

from crm import services as crm
from exports import services as exports
from finance import services as finance

from .file_words import CODES, HEADINGS, HIDDEN, NOT_LOOKED_AT, SHEETS, TEXTS, WEEKDAYS

LANGUAGES = exports.labels.LANGUAGES
# the last part of a path says what its text is: a name that a person typed can look like a day or a code, and stays
DAYS = frozenset(("day", "from", "to", "as_of", "last_report", "renews_on", "runs_out_on"))
MOMENTS = frozenset(("last_ok_at", "published_at", "starts_at"))
CODED = frozenset(
    ("age", "state", "reasons", "speed", "contacts", "outcome", "feature", "purpose", "why", "incomplete", "status",
     "attention")
)  # fmt: skip


@dataclass(frozen=True)
class Sheet:
    """``rows``: the path of a list in the answer, or a function of the answer. ``columns``: paths in one row.
    ``months``: the column is a list with one value for each month of ``months`` in the answer. ``typed``: columns with
    words that a person typed about a lead, where a phone number or an address may stand."""

    name: str
    rows: str | Callable[[dict], list[dict]]
    columns: tuple[str, ...]
    months: str = ""
    typed: tuple[str, ...] = ()


@dataclass(frozen=True)
class Card:
    """One line of the first sheet: a figure, the one of the period before, and the change."""

    value: str
    previous: str = ""
    change: str = ""


def at(answer, path: str):
    for name in path.split("."):
        if not isinstance(answer, dict):
            return None
        answer = answer.get(name)
    return answer


def _card(path: str) -> Card:
    """A figure that stands with ``previous_...`` and ``change_bp`` beside it."""
    head, _, last = path.rpartition(".")
    before = {"amount_minor": "previous_minor", "count": "previous", "bp": "previous_bp", "average": "previous"}[last]
    return Card(path, f"{head}.{before}", f"{head}.change_bp")


def _named(rows: str, name: str) -> Callable[[dict], list[dict]]:
    """The rows of an object: one for each name in it."""

    def read(answer: dict) -> list[dict]:
        found = at(answer, rows) or {}
        return [
            {name: key, **(value if isinstance(value, dict) else {"value_minor": value})}
            for key, value in found.items()
        ]

    return read


def _leads_by_source(answer: dict) -> list[dict]:
    names = {row["source"]: row["name"] for row in at(answer, "sources.rows") or []}
    return [
        {"month": month["month"], "source": names.get(row["source"], row["source"]), "count": row["count"]}
        for month in answer["new_by_month"]
        for row in month["by_source"]
    ]


def _lost_from(answer: dict) -> list[dict]:
    names = {row["stage"]: row["name"] for row in answer["funnel"]}
    return [
        {"reason": reason["name"], "stage": names.get(row["stage"], row["stage"]), "count": row["count"]}
        for reason in answer["lost"]["reasons"]
        for row in reason["from_stages"]
    ]


def _stuck(answer: dict) -> list[dict]:
    """Each lead's expected amount is in its own currency, with that currency's decimals."""

    def amount(row: dict) -> Decimal | None:
        if row["amount_minor"] is None or not row["currency"]:
            return None
        return Decimal(row["amount_minor"]).scaleb(-finance.exponent(row["currency"]))

    return [{**row, "lead": row["name"], "expected": amount(row)} for row in answer["stuck"]["rows"]]


def _attention(answer: dict) -> list[dict]:
    items = at(answer, "attention.items") or []
    return [{"attention": item["code"], "of": item["count"], **row} for item in items for row in item["rows"]]


def _server_days(answer: dict) -> list[dict]:
    """``days`` ends with the period's last day."""
    last = date.fromisoformat(answer["period"]["to"])
    return [
        {"server": row["server"], "day": f"{last - timedelta(days=len(row['days']) - 1 - index)}", "bp": share}
        for row in answer["uptime"]["rows"]
        for index, share in enumerate(row["days"])
    ]


_PAID = ("collected.amount_minor", "collected.without_rate")
_AI_MONEY = tuple(
    f"money.{name}"
    for name in ("revenue_micro", "plan_revenue_micro", "packs_revenue_micro", "azure_micro", "llm_micro",
                 "unsplit_micro", "server_micro", "cost_micro", "profit_micro", "margin_bp", "used_ms", "assessments")
)  # fmt: skip
_AI_TOTALS = tuple(f"money.totals.{name.removeprefix('money.')}" for name in _AI_MONEY)
_KINDS = ("upfront", "revenue_share", "khatwa_ai", "vstream", "other", "untagged")

CARDS: dict[str, tuple[Card, ...]] = {
    "overview": (
        Card("clients.count"),
        Card("clients.reported_today"),
        *(Card(f"students.{name}") for name in ("students", "active_30d", "active_7d", "measured", "clients")),
        Card("students.change.count", "", "students.change.change_bp"),
        Card("students.change.clients"),
        _card("money.collected.amount_minor"),
        Card("money.collected.without_rate"),
        _card("money.expenses.amount_minor"),
        _card("money.profit.amount_minor"),
        Card("money.profit_why"),
        Card("money.owed.amount_minor"),
        Card("money.owed.without_rate"),
        Card("money.owed.overdue.amount_minor"),
        Card("money.owed.overdue.without_rate"),
        Card("money.owed.overdue.invoices"),
        *(Card(f"money.recurring.{name}") for name in ("month", "amount_minor", "without_rate")),
        *(Card(f"money.by_client.{name}") for name in ("top_share_bp", "others.clients", "others.amount_minor")),
        *(Card(f"khatwa_ai.{name}") for name in ("revenue_micro", "cost_micro", "profit_micro", "margin_bp")),
        Card("khatwa_ai.why"),
        Card("khatwa_ai.incomplete"),
        *(Card(f"week.{name}") for name in ("from", "to", "collected.amount_minor", "collected.without_rate")),
        *(Card(f"week.{name}") for name in ("collected.clients", "students.change", "students.clients")),
        *(Card(f"week.sales.{name}") for name in ("demos_booked", "won", "lost")),
    ),
    "money": (
        _card("collected.amount_minor"),
        Card("collected.without_rate"),
        _card("invoiced.amount_minor"),
        Card("invoiced.without_rate"),
        *(Card(f"owed.{name}") for name in ("as_of", "amount_minor", "without_rate")),
        *(Card(f"owed.overdue.{name}") for name in ("amount_minor", "without_rate", "invoices")),
        *(Card(f"days_to_pay.{name}") for name in ("days", "invoices", "unpaid")),
    ),
    "profit": (
        _card("profit.cards.expenses.amount_minor"),
        _card("profit.cards.profit.amount_minor"),
        Card("profit.rates_missing"),
        Card("profit.why"),
    ),
    "client_value": tuple(
        Card(f"per_student.{name}") for name in ("amount_minor", "collected_minor", "students", "measured", "clients")
    ),
    "client_health": (
        Card("as_of"),
        Card("clients"),
        Card("measured"),
        *(Card(f"counts.{name}") for name in ("healthy", "watch", "at_risk", "not_measured")),
        *(Card(f"totals.{name}") for name in ("students", "active_30d", "active_7d", "ai_minutes_30d")),
    ),
    "khatwa_ai": (
        Card("subscribed"),
        Card("measured"),
        _card("minutes.count"),
        Card("minutes.compared_clients"),
        _card("attempts.count"),
        Card("attempts.compared_clients"),
        Card("students.count"),
        Card("students.share_of_active_bp"),
        Card("score.average", "score.previous"),
        *(Card(path) for path in _AI_TOTALS),
        Card("money.totals.server_unassigned_micro"),
        Card("money.why"),
        Card("money.incomplete"),
        Card("minutes_left.why"),
    ),
    "operations": (
        Card("servers"),
        Card("measured"),
        Card("uptime.bp", "uptime.previous_bp"),
        Card("uptime.down_minutes"),
        Card("uptime.starts_at"),
        Card("deployments.success_bp", "deployments.previous_bp"),
        Card("deployments.worked"),
        Card("deployments.failed"),
        _card("alerts.count"),
        Card("alerts.open"),
        *(Card(f"versions.{name}") for name in ("newest", "on_newest", "unknown")),
    ),
    "sales": (
        _card("new.count"),
        _card("won.count"),
        Card("conversion.bp", "conversion.previous_bp"),
        Card("conversion.won"),
        Card("conversion.of"),
        *(Card(f"open.{name}") for name in ("count", "amount_minor", "without_rate", "without_estimate")),
        Card("stage_days.days"),
        Card("stage_days.leads"),
        Card("forecast.expected_minor"),
        Card("forecast.min_closed"),
        *(Card(f"stuck.{name}") for name in ("after_days", "count", "amount_minor", "without_rate")),
        Card("stuck.without_estimate"),
        Card("lost.count"),
        *(Card(f"subjects.others.{name}") for name in ("subjects", "count", "won", "won_bp")),
        *(Card(f"sources.total.{name}") for name in ("count", "demos", "won", "won_bp", "days_to_win")),
        *(Card(f"sources.total.{name}") for name in ("collected_minor", "without_rate")),
    ),
    "crm_activity": (
        _card("calls.count"),
        Card("answered.count"),
        Card("answered.bp", "answered.previous_bp"),
        *(Card(f"first_response.{name}") for name in ("median_minutes", "leads", "not_contacted")),
        Card("overdue.count"),
        *(Card(f"call_times.best.{name}") for name in ("weekday", "hour")),
        Card("call_times.min_calls"),
    ),
}  # fmt: skip

TABLES: dict[str, tuple[Sheet, ...]] = {
    "overview": (
        Sheet("clients_by_month", "clients.by_month", ("month", "clients")),
        Sheet("students_by_week", "students.by_week", ("day", "active_30d", "active_7d", "measured")),
        Sheet("money_by_month", "money.by_month",
              ("month", *_PAID, "expenses_minor", "profit_minor", "rates_missing")),
        Sheet("collected_by_kind", _named("money.by_kind", "purpose"), ("purpose", "value_minor")),
        Sheet("largest_clients", "money.by_client.rows", ("client.name", "amount_minor", "share_bp")),
        Sheet("late_invoices", "money.owed.latest",
              ("invoice", "client.name", "days", "amount_minor", "without_rate")),
        Sheet("attention", _attention,
              ("attention", "of", "client.name", "growth_bp", "invoice", "days", "amount_minor", "without_rate",
               "last_report", "server.label", "kind", "last_ok_at")),
        Sheet("week_collected", "week.collected.rows", ("client.name", "amount_minor", "without_rate")),
        Sheet("week_students", "week.students.most", ("client.name", "change")),
        Sheet("week_few_active", "week.few_active", ("client.name", "active_share_bp")),
    ),
    "money": (
        Sheet("money_by_month", "by_month",
              ("month", "invoiced.amount_minor", "invoiced.without_rate", *_PAID)),
        Sheet("collected_by_kind", "by_kind",
              ("month", *(f"{kind}.{name}" for kind in _KINDS for name in ("amount_minor", "without_rate")))),
        Sheet("owed_by_age", "owed.ages", ("age", "invoices", "amount_minor", "without_rate")),
        Sheet("late_invoices", "owed.latest", ("invoice", "client.name", "days", "amount_minor", "without_rate")),
        Sheet("days_to_pay", "days_to_pay.by_client", ("client.name", "days", "invoices")),
    ),
    "profit": (
        Sheet("profit_by_month", "profit.by_month",
              ("month", "revenue_minor", "expenses_minor", "profit_minor", "running_minor", "complete",
               "rates_missing")),
        Sheet("expenses_by_category", "profit.expenses_by_category",
              ("category.name", "amount_minor", "rows_without_rate")),
    ),
    "client_value": (
        Sheet("clients", "by_client",
              ("client.name", "amount_minor", "without_rate", "cost_minor", "margin_bp", "per_student_minor",
               "by_month"), months="months"),
    ),
    "client_health": (
        Sheet("clients", "rows",
              ("client.name", "state", "score", "reasons", "points.activity", "points.growth", "points.payment",
               "points.features", "students", "active_30d", "active_7d", "active_share_bp", "growth_bp",
               "ai_minutes_30d", "days_late", "last_report", "features.courses", "features.exams",
               "features.video_questions", "features.payments", "features.khatwa_ai")),
        Sheet("health_by_month", "by_month", ("month", "healthy", "watch", "at_risk", "not_measured")),
        Sheet("features", _named("features.used_by", "feature"), ("feature", "clients", "of")),
    ),
    "khatwa_ai": (
        Sheet("clients", "by_client",
              ("client.name", "counted", "subscribed", "minutes", "attempts", "students", "score", *_AI_MONEY)),
        Sheet("minutes_left", "minutes_left.clients",
              ("client.name", "used_ms", "limit_ms", "left_ms", "renews_on", "runs_out_on")),
        Sheet("ai_by_month", "by_month", ("month", "minutes", "attempts", "score")),
        Sheet("ai_by_day", "by_day", ("day", "minutes", "attempts")),
        Sheet("cost_per_minute", "provider_cost_per_minute", ("month", "micro_usd")),
    ),
    "operations": (
        Sheet("uptime", "uptime.rows", ("server.label", "client.name", "bp", "down_minutes")),
        Sheet("uptime_by_day", _server_days, ("server.label", "day", "bp")),
        Sheet("deployments", "deployments.by_month", ("month", "worked", "failed")),
        Sheet("alerts", "alerts.by_kind", ("kind", "count", "open")),
        Sheet("versions", "versions.rows", ("tag", "published_at", "servers")),
        Sheet("pinned", "versions.pinned", ("client.name", "tag")),
        Sheet("disks", "disks",
              ("server.label", "used_bp", "forecast.status", "forecast.days", "forecast.threshold_pct",
               "forecast.basis_days")),
        Sheet("response", "response", ("month", "ms")),
        Sheet("recovery", "recovery", ("month", "minutes", "outages")),
    ),
    "sales": (
        Sheet("leads_by_month", "new_by_month", ("month", "count")),
        Sheet("leads_by_source", _leads_by_source, ("month", "source", "count")),
        Sheet("funnel", "funnel", ("name", "count", "of_previous_bp")),
        Sheet("stage_days", "stage_days.stages", ("name", "days")),
        Sheet("forecast", "forecast.stages",
              ("name", "count", "amount_minor", "without_rate", "without_estimate", "chance_bp", "closed",
               "expected_minor")),
        Sheet("stuck", _stuck,
              ("lead", "brand_name", "stage.name", "days", "expected", "currency", "assignee"),
              typed=("lead", "brand_name")),
        Sheet("lost", "lost.reasons", ("name", "count", "share_bp")),
        Sheet("lost_from", _lost_from, ("reason", "stage", "count")),
        Sheet("packages", "packages", ("name", "count", "share_bp", "won", "won_bp")),
        Sheet("subjects", "subjects.rows", ("name", "count", "share_bp", "won", "won_bp"), typed=("name",)),
        Sheet("sources", "sources.rows",
              ("name", "count", "demos", "won", "won_bp", "days_to_win", "collected_minor", "without_rate")),
    ),
    "crm_activity": (
        Sheet("sellers", "sellers",
              ("seller.name", "calls", "answered_bp", "whatsapp", "demos", "won", "won_of_demos_bp",
               "first_response_minutes", "overdue")),
        Sheet("contacts_by_week", "by_week", ("from", "calls", "whatsapp", "meetings")),
        Sheet("by_speed", "by_speed", ("speed", "leads", "won", "won_bp")),
        Sheet("call_times", "call_times.rows", ("weekday", "hour", "calls", "answered_bp")),
        Sheet("contacts_to_win", "contacts_to_win", ("contacts", "won")),
        Sheet("on_time", "on_time", ("month", "due", "on_time", "bp")),
        Sheet("outcomes", "outcomes", ("outcome", "count", "share_bp")),
        Sheet("demos", "demos", ("month", "booked", "held")),
    ),
}  # fmt: skip

# What a page's answer holds and its file does not: the same thing said elsewhere, an id, or how the page is drawn.
LEFT_OUT: dict[str, tuple[str, ...]] = {
    "": (
        "period.",
        "compared_with.",
        "client",
        "currency",
        "exponent",
        "scope",
        "months[]",
        "not_reported[]",
        "not_recorded[]",
        "features.not_reported[]",
        "rules.",
    ),
    "overview": (
        "attention.as_of",
        "attention.hidden[]",
        "money.recurring.kind",
        "money.currency",
        "money.exponent",
        "khatwa_ai.currency",
        "khatwa_ai.exponent",
    ),
    "profit": (),
    "client_value": ("forecast.",),  # always null: no expected payment is recorded
    "khatwa_ai": (
        "money.currency",
        "money.exponent",
        "money.clients",
        "money.totals.llm.",
        "by_client[].money.llm.",
    ),  # the parts of ``llm_micro``
    "sales": ("sources.collected.",),
    "crm_activity": ("call_times.slot_hours",),
}


# --- how a value is written -------------------------------------------------------------------------------------------


def _amounts(rows: list[dict]) -> str:
    """The money that has no exchange rate: it is never added to the rest."""
    return "; ".join(f"{Decimal(row['amount_minor']).scaleb(-row['exponent'])} {row['currency']}" for row in rows)


def value(path: str, found, language: str):
    """A figure as Excel can add it, a day as a day, a code in words. ``None`` stays empty: it is not known."""
    last = path.rsplit(".", 1)[-1]
    if found is None:
        return None
    if last == "without_rate":
        return _amounts(found) or None
    if isinstance(found, bool):
        return CODES["yes" if found else "no"][LANGUAGES.index(language)]
    place = LANGUAGES.index(language)
    if last == "weekday":
        return WEEKDAYS[found][place]
    if last in CODED:
        # a code the words do not have yet is still said: a test looks for every one the pages can give
        codes = [CODES.get(one, (one, one))[place] for one in (found if isinstance(found, list) else [found])]
        return ("، " if language == "ar" else ", ").join(codes) or None
    if isinstance(found, int | float) and not isinstance(found, bool):
        if last.endswith("_minor"):
            return Decimal(found).scaleb(-2)
        if last.endswith("_micro") or last == "micro_usd":
            return Decimal(found).scaleb(-6)
        if last.endswith("_ms"):
            return (Decimal(found) / 60_000).quantize(Decimal("0.1"))  # in minutes
        if last == "bp" or last.endswith("_bp"):
            return Decimal(found).scaleb(-2)  # in %
        return found if isinstance(found, int) else Decimal(str(found))
    if last in DAYS:
        return date.fromisoformat(found)
    if last in MOMENTS:
        return f"{timezone.localtime(datetime.fromisoformat(found)):%Y-%m-%d %H:%M}"
    return found


def day(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


def own_leads(language: str) -> str:
    return TEXTS["own"][LANGUAGES.index(language)]


def words(path: str, language: str) -> str:
    """The heading of a column or the name of a figure: the words of the whole path, else of its last parts."""
    parts = path.split(".")
    for start in range(len(parts)):
        if found := HEADINGS.get(".".join(parts[start:])):
            return found[LANGUAGES.index(language)]
    raise KeyError(path)


def _cell(row: dict, path: str, sheet: Sheet, language: str):
    if path == "category.name" and language == "ar":
        return at(row, "category.name_ar") or at(row, path)
    found = at(row, path)
    if path in sheet.typed and found:
        found = crm.hide_contacts(found)
    return value(path, found, language)


def _table(sheet: Sheet, answer: dict, language: str) -> tuple[list[str], list[str], list[dict]] | None:
    rows = sheet.rows(answer) if callable(sheet.rows) else at(answer, sheet.rows)
    if not rows:
        return None
    columns = [path for path in sheet.columns if not (sheet.months and path == "by_month")]
    months = at(answer, sheet.months) if sheet.months else []
    headings = [words(path, language) for path in columns] + months
    lines = []
    for row in rows:
        line = {path: _cell(row, path, sheet, language) for path in columns}
        if months:
            line |= {month: value("_minor", one, language) for month, one in zip(months, row["by_month"], strict=True)}
        lines.append(line)
    return headings, columns + months, lines


HEAD = ("item", "value", "previous", "change")


def _first_sheet(key: str, answer: dict, about: list[tuple[str, object]], language: str) -> tuple:
    place = LANGUAGES.index(language)
    lines = [{"item": TEXTS[name][place], "value": found} for name, found in about if found is not None]
    for card in CARDS[key]:
        found = at(answer, card.value)
        if found is None and not (card.previous and at(answer, card.previous) is not None):
            continue
        lines.append(
            {
                "item": words(card.value, language),
                "value": value(card.value, found, language),
                "previous": value(card.previous, at(answer, card.previous), language) if card.previous else None,
                "change": value("change_bp", at(answer, card.change), language) if card.change else None,
            }
        )
    hidden = [HIDDEN[path][place] for path in HIDDEN if at(answer, f"{path}.hidden") is True]
    hidden += [
        f"{SHEETS['attention'][place]}: {NOT_LOOKED_AT[code][place]}" for code in at(answer, "attention.hidden") or []
    ]
    lines += [{"item": TEXTS["hidden"][place], "value": name} for name in hidden]
    lines.append({"item": TEXTS["empty"][place]})
    return SHEETS["summary"][place], [TEXTS[name][place] for name in HEAD], list(HEAD), lines


def sheets(key: str, answer: dict, about: list[tuple[str, object]], language: str) -> list[tuple]:
    """``(name, headings, columns, rows)`` of each sheet of the report ``key``, the figures first. A table without a
    row is left out."""
    found = [_first_sheet(key, answer, about, language)]
    for sheet in TABLES[key]:
        if table := _table(sheet, answer, language):
            found.append((SHEETS[sheet.name][LANGUAGES.index(language)], *table))
    return found
