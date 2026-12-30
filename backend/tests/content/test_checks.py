"""The rules of a content document and of the catalog, without a database."""

from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import pytest

from content import catalog, checks, documents
from tests.content.kit import CATALOG, LANDING, VECTOR

RAW = json.loads((VECTOR / "content-catalog.json").read_bytes())
LOGO, HERO = "a" * 64, "b" * 64
ARABIC_DIGITS = "+" + chr(0x661) + chr(0x660) * 10


def row(sha256: str, file_type: str = "png", size: int = 100, width: int = 10, height: int = 10):
    return SimpleNamespace(sha256=sha256, file_type=file_type, size=size, width=width, height=height)


def found(patch: dict, pictures=()) -> dict[str, str]:
    document, wrong = documents.merged(documents.empty(), patch)
    rows = checks.problems(document, CATALOG, {picture.sha256: picture for picture in pictures})
    return {problem["key"]: problem["code"] for problem in [*wrong, *rows]}


# --- plain text -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "أهلاً بيك في المنصة",
        "Lessons & exams, 100% online: 5 * 3 = 15",
        "a_b - c",
        "مع \u200fEnglish\u200e و\u200cنص",  # direction marks and a joiner
        "Family \U0001f468\u200d\U0001f469\u200d\U0001f467",
        "AT&T",
    ],
)
def test_plain_text_is_taken(text):
    assert checks.text_problem(text, 80) is None


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        (5, "not_text"),
        (None, "not_text"),
        ("", "empty"),
        (" \u00a0 ", "empty"),
        ("a" * 81, "too_long"),
        ("<b>bold</b>", "html"),
        ("a < b", "html"),
        ("&lt;script&gt;", "html"),
        ("&#60;", "html"),
        ("&#x3c;", "html"),
        ("**bold**", "markdown"),
        ("__bold__", "markdown"),
        ("`code`", "markdown"),
        ("[here](https://site.example)", "markdown"),
        ("# Title", "markdown"),
        ("- item", "markdown"),
        ("a\nb", "hidden_characters"),
        ("a\tb", "hidden_characters"),
        ("a\x00b", "hidden_characters"),
        ("a\x9bb", "hidden_characters"),
        ("a\ud800b", "hidden_characters"),
        ("a\u2028b", "hidden_characters"),
        *((f"a{chr(point)}b", "hidden_characters") for point in (*range(0x202A, 0x202F), *range(0x2066, 0x206A))),
        *((f"a{char}b", "hidden_characters") for char in ("\u200b", "\u2060", "\ufeff", "\u00ad", "\U000e0041")),
        ("Hello {{name}}", "placeholders"),
        ("Hello {{", "placeholders"),
        ("$t(home.title)", "placeholders"),
    ],
)
def test_anything_else_is_refused(text, problem):
    assert checks.text_problem(text, 80) == problem


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("Hi {{name}}", None),
        ("{{ name }}, hi {{name}}", None),
        ("Hi", "placeholders"),
        ("Hi {{user}}", "placeholders"),
        ("Hi {{name}} {{user}}", "placeholders"),
        ("Hi {{- name}}", "placeholders"),  # the library would then not escape the value
        ("Hi {{name}} {{", "placeholders"),
    ],
)
def test_the_placeholders_are_those_of_the_built_in_text(text, problem):
    assert checks.text_problem(text, 80, "Hello {{name}}") == problem


# --- links and contacts ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "link",
    [
        "https://site.example",
        "https://www.site.example/a/b?x=1&y=2#top",
        "https://xn--4gbrim.example/%D8%A3",
        "/",
        "/courses/12?tab=all#top",
        "/a.b/c",
    ],
)
def test_a_link_is_https_or_a_page_of_the_site(link):
    assert checks.link_problem(link) is None


@pytest.mark.parametrize(
    "link",
    [
        "",
        "http://site.example",
        "HTTPS://site.example",
        "javascript:alert(1)",
        "data:text/html,x",
        "//site.example",
        "/\\site.example",
        "https:/site.example",
        "https://user@site.example",
        "https://site.example:8443/",
        "https://site.example\\@other.example",
        "https://203.0.113.7/",
        "https://localhost/",
        "https://site.example/a b",
        'https://site.example/"x',
        "https://site.example/'x",
        "https://site.example/<x>",
        "https://site.example/%zz",
        "https://site.example\n",
        "/a/../b",
        "/%2e%2e/b",
        "/./b",
        "courses",
        "https://مثال.example/",
    ],
)
def test_any_other_link_is_refused(link):
    assert checks.link_problem(link) == "link"
    assert checks.link_problem(7) == "not_text" and checks.link_problem("/" + "a" * 500) == "too_long"


@pytest.mark.parametrize(
    ("name", "good", "bad"),
    [
        ("phone", ["+10000000000"], ["10000000000", "+1 000 000 0000", "+0100000000", ARABIC_DIGITS, "+1000", "x", ""]),
        ("whatsapp", ["+10000000000"], ["https://chat.example/x", "+1000000000000000"]),
        (
            "email",
            ["a.b+c@academy.example"],
            [
                "a@b",
                "a b@academy.example",
                "a..b@academy.example",
                ".a@academy.example",
                "<a@academy.example>",
                "a@academy.example\n",
                "a@@academy.example",
            ],
        ),
        ("address", ["12 Example Street, 3rd floor"], ["<i>x</i>", "a\u202eb", "{{name}}"]),
        (
            "facebook",
            ["https://www.facebook.com/example"],
            ["https://facebook.com.site.example/x", "https://site.example/", "/facebook", "http://facebook.com/x"],
        ),
        ("telegram", ["https://t.me/example"], ["https://telegram.example/x"]),
    ],
)
def test_contacts_have_strict_formats(name, good, bad):
    assert name in checks.CONTACT_FIELDS
    assert [value for value in good if checks.contact_problem(name, value) is not None] == []
    assert [value for value in [*bad, 5, ["+10000000000"]] if checks.contact_problem(name, value) is None] == []


# --- the document ---------------------------------------------------------------------------------------------------


def test_only_keys_the_release_offers():
    patch = {
        "strings": {"ar": {"home.title": "أهلاً", "payment.instructions": "x"}, "fr": {"home.title": "x"}, "en": "x"},
        "contacts": {"fax": "+10000000000"},
        "page": {"en": {"keywords": "x", "title": "a" * 121}},
        "landing": {"template": "custom"},
        "assets": {"banner": LOGO, "logo": LOGO, "landing.hero": 5},
    }
    assert found(patch) == {
        "strings.ar.payment.instructions": "unknown_key",
        "strings.fr": "unknown_key",
        "strings.en": "not_an_object",
        "contacts.fax": "unknown_key",
        "page.en.keywords": "unknown_key",
        "page.en.title": "too_long",
        "landing.template": "unknown_template",
        "assets.banner": "unknown_key",
        "assets.logo": "unknown_picture",
        "assets.landing.hero": "unknown_picture",
    }


def test_a_made_up_name_is_not_repeated():
    patch = {"contacts": {"<img src=x>": "x", "call me on 0100": "x"}, "strings": {"en": {"a" * 121: "x"}}}
    assert found(patch) == {"contacts.?": "unknown_key", "strings.en.?": "unknown_key"}


def test_a_picture_fits_its_slot():
    assert found({"assets": {"logo": LOGO, "landing.hero": HERO}}, [row(LOGO), row(HERO, "jpeg", width=2560)]) == {}
    assert found({"assets": {"logo": LOGO}}, [row(LOGO, "jpeg")]) == {"assets.logo": "picture_type"}
    assert found({"assets": {"logo": LOGO}}, [row(LOGO, height=1025)]) == {"assets.logo": "picture_dimensions"}


def test_the_pictures_of_a_draft_weigh_25_mb_at_most():
    assets = {"logo": LOGO, "landing.hero": HERO}
    half = checks.MAX_PICTURES_BYTES // 2
    assert found({"assets": assets}, [row(LOGO, size=half), row(HERO, size=half)]) == {}
    assert found({"assets": assets}, [row(LOGO, size=half), row(HERO, size=half + 1)]) == {"assets": "too_big"}
    # one picture in two slots is sent twice
    assert found({"assets": dict.fromkeys(assets, LOGO)}, [row(LOGO, size=half + 1)]) == {"assets": "too_big"}


def test_a_landing_follows_its_templates_schema():
    assert found({"landing": LANDING}) == {} and found({"landing": None}) == {}
    wrong = copy.deepcopy(LANDING)
    wrong["headline"] = {"ar": "عنوان"}
    wrong["accent"] = "red; background: url(x)"
    wrong["showPrices"] = 1
    wrong["layout"] = "tall"
    wrong["action"] = {"label": {"ar": "<b>", "en": "Go"}, "link": "javascript:x", "html": "x"}
    wrong["steps"] = [{"text": {"ar": "س", "en": "s"}}, {}, "x"]
    assert found({"landing": wrong}) == {
        "landing.headline": "both_languages",
        "landing.accent": "color",
        "landing.showPrices": "flag",
        "landing.layout": "choice",
        "landing.action.label.ar": "html",
        "landing.action.link": "link",
        "landing.action.html": "unknown_key",
        "landing.steps.1.text": "required",
        "landing.steps.2": "not_an_object",
    }
    assert found({"landing": {"template": "a"}}) == {"landing.headline": "required"}
    assert found({"landing": {**LANDING, "steps": LANDING["steps"] * 4}}) == {"landing.steps": "too_many"}
    assert found({"landing": {**LANDING, "steps": {}}}) == {"landing.steps": "not_a_list"}


def test_the_list_of_problems_is_bounded():
    words = {f"no.such.k{n}": "x" for n in range(200)}
    assert len(found({"strings": {"en": words}})) == checks.MAX_PROBLEMS


def test_the_lowest_release_is_that_of_the_newest_key_used():
    def lowest(patch):
        return documents.min_platform(documents.merged(documents.empty(), patch)[0], CATALOG)

    assert lowest({}) == "v9.1.0"
    assert lowest({"strings": {"en": {"home.title": "x", "home.newBadge": "x"}}}) == "v9.2.0"
    assert lowest({"landing": LANDING}) == "v9.3.0"
    assert catalog.release_order("v9.10.0") > catalog.release_order("v9.9.0")


# --- the catalog ----------------------------------------------------------------------------------------------------


def _with(where: list, value) -> bytes:
    data = copy.deepcopy(RAW)
    node = data
    for name in where[:-1]:
        node = node[name]
    node[where[-1]] = value
    return json.dumps(data).encode()


@pytest.mark.parametrize(
    ("where", "value"),
    [
        (["format"], "edtech-content-catalog/2"),
        (["new"], {}),
        (["since"], "9.1"),
        (["strings"], []),
        (["strings", "home title"], RAW["strings"]["home.title"]),
        (["strings", "home.title", "max"], 0),
        (["strings", "home.title", "max"], True),
        (["strings", "home.title", "ar"], None),
        (["strings", "home.title", "legal"], False),
        (["slots", "logo", "types"], ["svg"]),
        (["slots", "logo", "types"], []),
        (["slots", "logo", "max_width"], 4097),
        (["templates", "a", "fields"], {}),
        (["templates", "a", "fields", "template"], {"kind": "flag"}),
        (["templates", "a", "fields", "x"], {"kind": "html"}),
        (["templates", "a", "fields", "x"], {"kind": "text"}),
        (["templates", "a", "fields", "x"], {"kind": "flag", "required": 1}),
        (["templates", "a", "fields", "x"], {"kind": "choice", "options": ["a", "a"]}),
        (["templates", "a", "fields", "steps", "item", "required"], True),
    ],
)
def test_a_catalog_of_another_shape_is_refused_whole(where, value):
    with pytest.raises(catalog.BadCatalog):
        catalog.parse(_with(where, value))


@pytest.mark.parametrize("raw", [b"", b"[]", b"\xff", b'{"format": 1, "format": 1}', b"[" * 100_000, b" " * 1_048_577])
def test_a_file_that_is_no_catalog_is_refused(raw):
    with pytest.raises(catalog.BadCatalog):
        catalog.parse(raw)


def test_a_schema_that_never_ends_is_refused():
    spec = {"kind": "flag"}
    for _ in range(8):
        spec = {"kind": "object", "fields": {"x": spec}}
    with pytest.raises(catalog.BadCatalog):
        catalog.parse(_with(["templates", "a", "fields", "x"], spec))
