"""The preview builds brand.json in the browser from the typed values (frontend ``buildBrandJson.ts``), a port of
``brand_form.build``. Both sides are pinned to one checked-in file: this test fails if the server's output changes (or
the file is edited by hand), and the frontend test fails if the port differs from the file. Regenerate on purpose with
``UPDATE_PARITY=1 pytest tests/onboarding/test_brand_json_parity.py``."""

import json
import os
from pathlib import Path

from onboarding import brand_form

from .conftest import good_values

FIXTURE = (
    Path(__file__).resolve().parents[3] / "frontend" / "src" / "features" / "onboarding" / "fixtures"
    / "brand-json-parity.json"
)  # fmt: skip
SLUG = "example-co"
ODD = {**good_values(), "lang": "en", "font_body": 'Bad"Font', "font_display": "IBM Plex Sans Arabic"}
SAMPLES = {
    "all fields, logo and favicon uploaded": (good_values(), {"logo": "logo.png", "favicon": "favicon.ico"}),
    "english, odd font, no uploads, year not a number": ({**ODD, "rights_year": "n/a"}, {}),
    "padded values, small mark only": (
        {**good_values(), "name_primary": "  Padded  ", "facebook": ""},
        {"iconmark": "iconmark.svg"},
    ),
}


def current() -> dict:
    return {
        label: {"slug": SLUG, "values": values, "names": names, "brand": brand_form.build(SLUG, values, names)}
        for label, (values, names) in SAMPLES.items()
    }


def test_the_frontend_port_has_the_servers_exact_output_to_match():
    if os.environ.get("UPDATE_PARITY"):
        FIXTURE.write_text(json.dumps(current(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    assert json.loads(FIXTURE.read_text(encoding="utf-8")) == json.loads(json.dumps(current()))
