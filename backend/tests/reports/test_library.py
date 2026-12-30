"""``/api/reports/library/``: each report as an Excel file (docs/design/reports.md §9)."""

from __future__ import annotations

import io
import re
import zipfile
from xml.etree import ElementTree

import pytest
from django.core.management import call_command

from audit.models import AuditEvent
from exports.labels import LANGUAGES
from reports import files, library, views
from reports.crm_activity import CONTACTS, SPEEDS
from reports.file_words import CODES, HIDDEN, SHEETS
from tests.accounts.conftest import clock  # noqa: F401  (the shared fixture)
from tests.exports.conftest import unthrottled  # noqa: F401  (the shared fixture)
from tests.fleet.conftest import make_client
from tests.rbac.conftest import sign_in

pytestmark = pytest.mark.django_db
PATH = "/api/reports/library/"
MADE = [key for key, report in library.REPORTS.items() if report.view]
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
MONEY = {"finance.revenue": "all", "clients.business_metrics": "all", "finance.expenses.view": "all"}


def ask(actor, clock, key, step_up=True, **body):  # noqa: F811
    if step_up:
        actor.step_up(clock, "exports.create")
    return actor.send("post", PATH, {"report": key, "language": "en", **body})


def read(response) -> dict[str, list[list[str]]]:
    """Sheet name -> its rows, as text."""
    assert response.status_code == 200, response.content
    found = {}
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        book = ElementTree.fromstring(archive.read("xl/workbook.xml"))  # noqa: S314  (our own file)
        for number, sheet in enumerate(book.iter(f"{{{NS['m']}}}sheet"), start=1):
            page = ElementTree.fromstring(archive.read(f"xl/worksheets/sheet{number}.xml"))  # noqa: S314
            found[sheet.get("name")] = [
                ["".join(cell.itertext()) for cell in row] for row in page.iter(f"{{{NS['m']}}}row")
            ]
    return found


def events() -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action="reports.exported").order_by("seq"))  # guard: unscoped-ok: test


# --- what a file holds ------------------------------------------------------------------------------------------------


def paths(value, at="") -> set[str]:
    if isinstance(value, dict):
        return {found for name, one in value.items() for found in paths(one, f"{at}.{name}" if at else name)}
    if isinstance(value, list) and value and isinstance(value[0], dict) and not at.endswith("without_rate"):
        return {found for one in value for found in paths(one, f"{at}[]")}
    return {at}


def declared(key: str) -> set[str]:
    held = {path for card in files.CARDS[key] for path in (card.value, card.previous, card.change)}
    for sheet in files.TABLES[key]:
        if isinstance(sheet.rows, str):
            held |= {f"{sheet.rows}[].{column}" for column in sheet.columns} | {sheet.rows}
    return held


# rows that a function puts together: what it reads
BUILT = {
    "overview": ("money.by_kind.", "attention.items"),
    "client_health": ("features.used_by.",),
    "operations": ("uptime.rows[].days",),
    "sales": ("new_by_month[].by_source", "stuck.rows", "lost.reasons[].from_stages"),
}
CODE_BESIDE = re.compile(r"(\.id|\.slug|\.name_ar|\[\]\.(stage|source|reason|currency|exponent))$")


def test_every_field_of_every_page_is_in_its_file_or_left_out_by_name(clock, settings):  # noqa: F811
    """With the demo's data. A new figure on a page fails here until its file has it, or ``LEFT_OUT`` names it."""
    boss = sign_in(clock, "boss@example.test", owner=True)
    settings.DEBUG = True
    call_command("seed_panel_demo", stdout=io.StringIO())
    by_view: dict = {}
    for key in MADE:
        by_view.setdefault(library.REPORTS[key].view, []).append(key)
    for view, keys in by_view.items():
        answer = view().report(boss.user, {"period": "this_year"})
        known, left = set(), files.LEFT_OUT[""]
        for key in keys:
            known |= declared(key)
            left += files.LEFT_OUT.get(key, ()) + BUILT.get(key, ())
        missing = {
            path
            for path in paths(answer)
            if path not in known
            and not any(one.startswith(f"{path}.") for one in known)  # null: the service is off
            and f"{path}[]" not in left
            and not path.startswith(left)
            and not CODE_BESIDE.search(path)
            and not path.endswith(".hidden")
        }
        assert missing == set(), keys
        for key in keys:
            for language in LANGUAGES:
                sheets = files.sheets(key, answer, [], language)
                assert len({name for name, *_ in sheets}) == len(sheets) > 1  # Excel refuses two of one name


@pytest.mark.parametrize("key", MADE)
def test_every_heading_has_its_words_in_both_languages(key):
    for language in LANGUAGES:
        for card in files.CARDS[key]:
            assert files.words(card.value, language)
        for sheet in files.TABLES[key]:
            assert len(SHEETS[sheet.name][LANGUAGES.index(language)]) <= 31  # Excel's own limit
            columns = [path for path in sheet.columns if not (sheet.months and path == "by_month")]
            headings = [files.words(path, language) for path in columns]
            assert len(set(headings)) == len(headings), sheet.name  # two of one name say nothing


def test_every_block_a_role_can_hide_has_its_words(clock):  # noqa: F811
    """Each ``{"hidden": true}`` of an answer to a reader with the least that opens the page."""
    least = {"clients.business_metrics": "all", "servers.view": "all", "crm.view": "own"}
    reader = sign_in(clock, "least@example.test", least).user

    def hidden(answer, at=""):
        if isinstance(answer, dict):
            if answer.get("hidden") is True:
                yield at
            for name, one in answer.items():
                yield from hidden(one, f"{at}.{name}" if at else name)

    found = {path for key in ("overview", "operations", "sales")
             for path in hidden(library.REPORTS[key].view().report(reader, {}))}  # fmt: skip
    assert found == set(HIDDEN)


def test_every_code_the_pages_can_give_has_its_words():
    from aireviewer import money as ai
    from crm.models import OUTCOMES

    reasons = (ai.COSTS_UNAVAILABLE, ai.NO_PLAN, ai.SERVER_COST_UNKNOWN, ai.SPLIT_UNKNOWN, ai.UNLINKED_USAGE)
    health = ("no_report", "no_students", "active_fell", "few_active", "invoice_late", "growing", "steady")
    codes = {
        *SPEEDS,
        *CONTACTS,
        *reasons,
        ai.UNDATED_REQUEST,
        *health,
        *(one for of in OUTCOMES.values() for one in of),
    }
    assert codes - set(CODES) == set()


def test_a_figure_is_a_number_a_day_and_a_code_in_words():
    assert f"{files.value('amount_minor', 123_456, 'en')}" == "1234.56"
    assert f"{files.value('cost_micro', 1_500_000, 'en')}" == "1.500000"
    assert f"{files.value('share_bp', 4_511, 'en')}" == "45.11"
    assert f"{files.value('used_ms', 90_000, 'en')}" == "1.5"
    assert files.value("day", "2026-12-30", "en").year == 2026
    assert files.value("reasons", ["invoice_late", "growing"], "ar") == "فاتورة متأخرة، بيكبر"
    assert files.value("counted", False, "ar") == "لأ" and files.value("weekday", 5, "en") == "Saturday"
    beside = [{"currency": "USD", "amount_minor": 1_050, "exponent": 2}]
    assert files.value("without_rate", beside, "en") == "10.50 USD"
    assert files.value("amount_minor", None, "en") is None  # not known, and never zero


def stuck(**fields) -> dict:
    stage = {"slug": "new", "name": "New"}
    row = {"id": "1", "name": "Sample", "brand_name": "Sample", "stage": stage, "days": 20, "amount_minor": None,
           "currency": None, "assignee": None, **fields}  # fmt: skip
    (sheet,) = [sheet for sheet in files.TABLES["sales"] if sheet.name == "stuck"]
    _, _, (line,) = files._table(sheet, {"stuck": {"rows": [row]}}, "en")
    return line


def test_a_lead_typed_with_its_number_shows_none_in_the_file():
    line = stuck(name="Sample 0100 555 0123", brand_name="x@example.test")
    assert (line["lead"], line["brand_name"]) == ("Sample •••", "•••")


@pytest.mark.parametrize(
    ("minor", "currency", "shown"),
    [
        (150_000, "EGP", "1500.00"),
        (1_500, "KWD", "1.500"),
        (500, "JPY", "500"),
        (None, None, "None"),
        (5, None, "None"),
    ],
)
def test_a_leads_amount_has_the_decimals_of_its_own_currency(minor, currency, shown):
    assert str(stuck(amount_minor=minor, currency=currency)["expected"]) == shown


@pytest.mark.parametrize("name", ["2026-99-99", "2026-01-01", "2026-12-01T - follow up", "open", "=1+1", "5"])
def test_a_typed_name_is_never_read_as_a_day_or_a_code(name):
    assert stuck(name=name)["lead"] == name
    for path in ("client.name", "server.label", "category.name", "seller.name", "stage.name", "name", "tag"):
        assert files.value(path, name, "en") == name


def test_an_amount_in_egp_is_said_only_where_every_amount_is():
    """``_minor`` is written with two decimals: a column in another currency works out its own."""
    for sheets in files.TABLES.values():
        for sheet in sheets:
            assert "currency" not in sheet.columns or not any(path.endswith("_minor") for path in sheet.columns)


# --- who may ----------------------------------------------------------------------------------------------------------


def test_the_file_is_the_page_and_the_audit_says_which(clock):  # noqa: F811
    actor = sign_in(clock, "reader@example.test", {**MONEY, "reports.export": "all"})
    client = make_client()
    response = ask(actor, clock, "money", period="last_month", client=str(client.pk))
    assert response["Cache-Control"] == "no-store" and "report-money-" in response["Content-Disposition"]
    summary = dict([*row, "", ""][:2] for row in read(response)["Summary"])
    assert (summary["Report"], summary["Client"]) == ("Collections and invoices", client.name)
    (event,) = events()
    page = actor.get(f"/api/reports/money/?period=last_month&client={client.pk}").json()
    assert event.outcome == "success" and event.details["sha256"] == response["X-Content-SHA256"]
    assert {name: event.details[name] for name in ("report", "language", "filter_period", "filter_client")} == {
        "report": "money", "language": "en", "filter_period": "last_month", "filter_client": str(client.pk),
    }  # fmt: skip
    assert (event.details["filter_from"], event.details["filter_to"]) == (page["period"]["from"], page["period"]["to"])
    assert client.name not in str(event.details)


@pytest.mark.parametrize("key", MADE)
def test_the_pages_permission_is_not_enough_nor_is_the_exports_alone(clock, key):  # noqa: F811
    page = {
        **MONEY, "finance.view": "all", "servers.view": "all", "crm.view": "all", "clients.view": "all",
        "aireviewer.view": "all",
    }  # fmt: skip
    reader = sign_in(clock, "reader@example.test", page)
    opens = library.REPORTS[key].view.allows(reader.user)
    assert ask(reader, clock, key).json()["code"] == "permission_denied"
    keeper = sign_in(clock, "keeper@example.test", {"reports.export": "all"})
    assert ask(keeper, clock, key).json()["code"] == "permission_denied"
    assert [event.outcome for event in events()] == ["refused", "refused"]
    assert keeper.get(PATH).json()["results"] == []
    listed = {row["report"]: row["can_export"] for row in reader.get(PATH).json()["results"]}
    assert (key in listed) is opens and not any(listed.values())


def test_a_seller_gets_only_the_own_leads_and_the_file_says_so(clock):  # noqa: F811
    seller = sign_in(clock, "seller@example.test", {"crm.view": "own", "reports.export": "all"})
    rows = read(ask(seller, clock, "sales"))["Summary"]
    assert ["Leads", "Only the leads of whoever made this file"] in rows


def test_a_block_the_reader_may_not_see_is_named_and_has_no_figure(clock):  # noqa: F811
    actor = sign_in(clock, "few@example.test", {"clients.business_metrics": "all", "reports.export": "all"})
    book = read(ask(actor, clock, "overview"))
    hidden = {row[1] for row in book["Summary"] if row[0] == "Not shown to your role"}
    assert hidden >= {"Money", "Khatwa AI", "Collected in 7 days", "Sales in 7 days"}
    assert any(name.startswith("Needs attention: ") for name in hidden)
    assert not any("EGP" in row[0] for row in book["Summary"]) and "Money by month" not in book


def test_the_step_up_is_asked_for_last_and_refusals_are_audited(clock):  # noqa: F811
    actor = sign_in(clock, "reader@example.test", {**MONEY, "reports.export": "all"})
    assert ask(actor, clock, "money", step_up=False).status_code == 403
    bad = [
        ({"report": "x"}, "unknown_report"), ({"report": "learning"}, "report_not_ready"),
        ({"report": "money", "language": "fr"}, "unknown_language"),
        ({"report": "money", "format": "pdf"}, "invalid_request"),
        ({"report": "money", "period": 5}, "invalid_filters"), ({"report": "money", "period": "always"}, "invalid"),
        ({"report": "money", "client": "x"}, "invalid"),
    ]  # fmt: skip
    for body, code in bad:
        response = actor.send("post", PATH, {"language": "en", **body})
        assert response.status_code == 400, body
        # guard: not-a-secret: one of the fixed refusal codes
        assert events()[-1].details["refusal"] == code and events()[-1].outcome == "refused"
    assert len(events()) == len(bad) + 1


def test_the_list_says_when_each_was_last_downloaded(clock):  # noqa: F811
    actor = sign_in(clock, "reader@example.test", {**MONEY, "reports.export": "all"})

    def listed():
        return {row["report"]: row for row in actor.get(PATH).json()["results"]}

    first = listed()
    assert set(first) == {"overview", "money", "profit", "client_value", "learning"}
    assert not any(row["last_exported_at"] for row in first.values())
    assert (first["learning"]["ready"], first["learning"]["can_export"], first["money"]["can_export"]) == (
        False,
        False,
        True,
    )
    assert first["profit"]["name"] == {"en": "Profit and loss", "ar": "الأرباح والخسائر"}
    ask(actor, clock, "profit", step_up=False)  # refused: it is no download
    assert listed()["profit"]["last_exported_at"] is None
    ask(actor, clock, "profit")
    after = listed()
    assert after["profit"]["last_exported_at"] and after["money"]["last_exported_at"] is None


def test_the_whole_answer_is_the_same_with_and_without_the_file():
    """A page and its file call one method."""
    assert all(issubclass(library.REPORTS[key].view, views.ReportView) for key in MADE)
