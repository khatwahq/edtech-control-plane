"""The routes whose request body may pass 1 MB: the receipt upload of an expense and of a payment. Static
checks of the committed proxy files and of the runbook's edit of a live nginx site;
the limits themselves are measured with real requests through the
real files in deploy/smoke/smoke-edge-proxy.sh (CI job "edge (proxy mode hop check)")."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
from django.urls import resolve

from core.receipt_files import MAX_BYTES

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
ROUTE = "^/api/finance/(expenses|payments)/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}/receipts/$"
UPLOAD = "/api/finance/expenses/00000000-0000-4000-8000-000000000042/receipts/"
OF_A_PAYMENT = UPLOAD.replace("expenses", "payments")

pytestmark = pytest.mark.skipif(not (DEPLOY / "nginx").is_dir(), reason="only backend/ is mounted here")


def directives(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


def block(lines: list[str], opening: str) -> list[str]:
    start = lines.index(opening) + 1
    return lines[start : lines.index("}", start)]


def template() -> str:
    return (DEPLOY / "nginx" / "panel.conf.template").read_text()


def test_the_pattern_is_the_two_upload_routes_and_no_other():
    assert re.search(ROUTE, UPLOAD) and resolve(UPLOAD).url_name == "expense-receipts"
    assert re.search(ROUTE, OF_A_PAYMENT) and resolve(OF_A_PAYMENT).url_name == "payment-receipts"
    for path in (UPLOAD, OF_A_PAYMENT):
        for other in (f"{path}{path[23:59]}/", path[:-1], f"/x{path}", path[:22], path.replace("finance", "clients")):
            assert not re.search(ROUTE, other), other
    assert not re.search(ROUTE, UPLOAD.replace("expenses", "invoices"))


@pytest.mark.parametrize("name", ["Caddyfile", "Caddyfile.proxy"])
def test_the_edge_gives_six_megabytes_to_the_upload_only(name):
    lines = directives((DEPLOY / "edge" / name).read_text())
    upload = block(lines, "@receipt_upload {")
    assert upload[:2] == ["method POST", f"path_regexp {ROUTE}"]
    assert upload[2:] == (["not host {$HOOKS_DOMAIN} {$REGISTRY_DOMAIN}"] if name.endswith("proxy") else [])
    assert block(lines, "@other_body not {") == upload  # exact opposites: every request meets one limit, once
    assert block(lines, "request_body @receipt_upload {") == ["max_size 6MB"]
    assert block(lines, "request_body @other_body {") == ["max_size 1MB"]
    assert lines.count("max_size 6MB") == 1 and MAX_BYTES < 6_000_000


def test_the_host_nginx_upload_location_repeats_every_line_of_the_main_one():
    lines = directives(template())
    main, upload = block(lines, "location / {"), block(lines, f'location ~ "{ROUTE}" {{')
    assert upload == ["client_max_body_size 6m;", *main] and any(line.startswith("proxy_pass ") for line in main)
    assert [line for line in lines if line.startswith("client_max_body_size")] == [
        "client_max_body_size 1m;",
        "client_max_body_size 6m;",
    ]


@pytest.mark.skipif(shutil.which("awk") is None, reason="awk is needed to run the runbook's edit")
def test_the_runbook_edit_turns_an_installed_site_into_the_template(tmp_path):
    runbook = (DEPLOY / "RUNBOOK-shared-server.md").read_text()
    section = runbook[runbook.index("### Receipts above 1 MB on an installed panel") :]
    program = re.search(r"&& awk '\n(.*?)' \"\$B\"", section, re.S).group(1)
    text = template()
    start, end = text.index("    location ~ "), text.index("    location / {")
    installed = tmp_path / "site.conf"  # as rendered before this route, with a redirect server block as certbot adds
    redirect = "server {\n    listen 80;\n    return 404;\n}\n"
    installed.write_text(text[:start] + text[end:] + redirect)
    done = subprocess.run([shutil.which("awk"), program, str(installed)], capture_output=True, text=True, check=True)
    assert directives(done.stdout) == directives(text + redirect)


@pytest.mark.skipif(shutil.which("sed") is None, reason="sed is needed to run the runbook's edit")
def test_the_runbook_widens_a_site_that_has_the_expenses_route_only(tmp_path):
    runbook = (DEPLOY / "RUNBOOK-shared-server.md").read_text()
    section = runbook[runbook.index("### Receipts above 1 MB on an installed panel") :]
    program = re.search(r"&& sed '(.*?)' \"\$B\"", section).group(1)
    installed = tmp_path / "site.conf"
    installed.write_text(template().replace("(expenses|payments)", "expenses"))
    done = subprocess.run([shutil.which("sed"), program, str(installed)], capture_output=True, text=True, check=True)
    assert done.stdout == template()
