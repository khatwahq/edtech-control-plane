"""``seed_panel_demo``, the local demo of the whole panel (monitoring.panel_demo; docs/DEVELOPMENT.md, "Panel demo
seed"): refused outside development with nothing written, idempotent, made-up data only, and the seed coverage check:
after one run on an empty database, every read behind a page or tab of the panel's router returns at least one row.

The page map is ``tests/demo_coverage.json`` (one place). A route added to frontend/src/app/router.tsx without an entry
there fails ``test_every_route_of_the_router_is_in_the_map``: a new page ships with its seed, or with a written
exemption."""

from __future__ import annotations

import io
import json
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote

import pytest
from django.apps import apps
from django.core.management import CommandError, call_command

from monitoring import panel_demo
from tests.guards import scanners
from tests.rbac.conftest import sign_in

clock = __import__("tests.accounts.conftest", fromlist=["clock"]).clock  # the shared fixture

pytestmark = pytest.mark.django_db
MAP = json.loads((Path(__file__).parent / "demo_coverage.json").read_text())
ROUTER = scanners.FRONTEND_SRC / "app" / "router.tsx"
# Rows a run always adds, by design: its audit events, its own (revoked) session, the alerts' messages.
GROWING = {"audit.auditevent", "audit.auditchainhead", "accounts.usersession", "notifications.notification"}
# The demo servers' rolling monitoring window, cleared and drawn again each run up to "now" minus each server's silent
# minutes: how many rows it holds depends on the minute of the hour (or the day) the run happens at (a run at :13 and
# the next at :15 differ by one hour for a server silent 14 minutes). Their row counts are left out of "nothing new";
# unique constraints rule out duplicates in the summaries, and DUPLICATES below counts them in the raw samples, which
# have none.
ROLLING = {
    "monitoring.metrichour",
    "monitoring.metricday",
    "monitoring.routestathour",
    "monitoring.reportsample",
    "monitoring.probesample",
    "monitoring.backuprun",  # a failed night counts as failed for 30 hours; after that its offsite copy is drawn too
}
DUPLICATES = {"monitoring.reportsample": ("server", "sampled_at"), "monitoring.probesample": ("server", "at")}
FORBIDDEN = re.compile(
    r"academy|school|institut|college|universit|tamleha|mally|madrasa|akadem|captain|saeed|sa3id", re.I
)


def counts() -> dict:
    found = {
        model._meta.label_lower: model._base_manager.count()  # guard: unscoped-ok: test
        for model in apps.get_models()
        if model._meta.label_lower not in GROWING | ROLLING
    }
    for label, fields in DUPLICATES.items():  # a re-run that stopped clearing the samples would add a second copy
        rows = apps.get_model(label)._base_manager  # guard: unscoped-ok: test
        found[f"{label} duplicates"] = rows.count() - rows.values_list(*fields).distinct().count()
    return found


def run(command: str = "seed_panel_demo", **options) -> str:
    out = io.StringIO()
    call_command(command, stdout=out, **options)
    return out.getvalue()


# --- the guard -------------------------------------------------------------------------------------------------------


def test_it_refuses_without_debug_and_writes_nothing(settings, clock):
    sign_in(clock, "owner@example.test", owner=True)
    settings.DEBUG = False
    before = counts()
    with pytest.raises(CommandError, match="runs only in development"):
        run()
    assert counts() == before


def test_it_refuses_the_production_settings_even_with_debug(settings, clock):
    sign_in(clock, "owner@example.test", owner=True)
    settings.DEBUG = True
    settings.SETTINGS_MODULE = "config.settings.prod"
    before = counts()
    with pytest.raises(CommandError, match="runs only in development"):
        run()
    assert counts() == before


@pytest.mark.parametrize("part", panel_demo.PARTS)
def test_a_part_alone_is_refused(settings, part):
    settings.DEBUG = True
    before = counts()
    with pytest.raises(CommandError, match="Run seed_panel_demo"):
        run(part)
    assert counts() == before


# No override flag (the Supervisor's ruling, APPROVALS "Platform #180"): every option the command could be given, alone
# or together, still meets the guard. The command has none of its own, and refuses one it does not know.
FLAGS = [[], ["--force"], ["--allow-production"], ["--yes"], ["--no-input"], ["--context", "x"], ["--skip-checks"],
         ["--verbosity", "3"], ["--force", "--allow-production", "--skip-checks", "--verbosity", "0"]]  # fmt: skip
REFUSALS = [(False, "config.settings.dev"), (False, "config.settings.prod"), (True, "config.settings.prod")]


@pytest.mark.parametrize("flags", FLAGS, ids=lambda flags: " ".join(flags) or "none")
@pytest.mark.parametrize(("debug", "module"), REFUSALS, ids=["no-debug", "prod-no-debug", "prod-debug"])
def test_no_flag_gets_past_the_guard(settings, clock, flags, debug, module):
    sign_in(clock, "owner@example.test", owner=True)
    settings.DEBUG, settings.SETTINGS_MODULE = debug, module
    before = counts()
    with pytest.raises(CommandError):
        call_command("seed_panel_demo", *flags, stdout=io.StringIO())
    assert counts() == before


def test_the_command_has_no_option_of_its_own():
    from django.core.management.base import BaseCommand

    from monitoring.management.commands.seed_panel_demo import Command

    def options(command) -> set[str]:
        return {o for action in command.create_parser("manage.py", "x")._actions for o in action.option_strings}

    assert options(Command()) == options(BaseCommand())


def test_without_an_owner_it_says_what_to_do_and_writes_nothing(settings):
    settings.DEBUG = True
    before = counts()
    with pytest.raises(CommandError, match="create_owner"):
        run()
    assert counts() == before


def test_it_acts_as_the_owner_named_by_the_environment(settings, clock, monkeypatch):
    sign_in(clock, "first.owner@example.test", owner=True)
    named = sign_in(clock, "named.owner@example.test", owner=True)
    monkeypatch.setenv(panel_demo.OWNER_ENV, "named.owner@example.test")
    assert panel_demo.find_owner() == named.user
    monkeypatch.setenv(panel_demo.OWNER_ENV, "nobody@example.test")
    with pytest.raises(panel_demo.NoOwner):
        panel_demo.find_owner()


# --- one seeded database ---------------------------------------------------------------------------------------------


def snapshot(rows) -> list[dict]:
    """Every column of each row, as the database holds it."""
    return [type(row)._base_manager.filter(pk=row.pk).values().get() for row in rows]  # guard: unscoped-ok: test


def owner_state(user) -> tuple:
    from rbac.models import UserRole

    roles = list(UserRole.objects.filter(user=user).order_by("pk").values())  # guard: unscoped-ok: test
    return snapshot([user]), roles


@pytest.fixture
def seeded(settings, clock):
    settings.DEBUG = True
    owner = sign_in(clock, "owner@example.test", owner=True)
    before = owner_state(owner.user)
    run()
    assert owner_state(owner.user) == before  # the Owner is only the actor: no password, TOTP or role changed
    return owner


def test_one_marked_client_has_a_made_up_support_link_and_the_others_none(seeded):
    from fleet.models import Client
    from fleet.validators import validate_support_whatsapp_url

    links = dict(
        Client.objects.filter(notes=panel_demo.MARK).values_list("slug", "support_whatsapp_url")
    )  # guard: unscoped-ok: test
    assert {slug for slug, link in links.items() if link} == {panel_demo.client_slug(panel_demo.SUPPORT_LINK_CLIENT)}
    validate_support_whatsapp_url(panel_demo.SUPPORT_LINK)  # a valid link, so the signer includes it
    assert panel_demo.SUPPORT_LINK.startswith("https://chat.whatsapp.com/Sample")  # made up, and says so


def test_every_live_client_has_a_go_live_day_and_the_others_have_none(seeded):
    """Reports count a live customer from that day on: the demo needs some that count, and one that does not."""
    from fleet.models import Client

    # guard: unscoped-ok: test
    rows = Client.objects.filter(notes__in=[panel_demo.MARK, panel_demo.demo.MARK])
    days = {row.slug: row.went_live_at for row in rows if row.went_live_at}
    assert set(days) == set(panel_demo.LIVE_FOR) == {row.slug for row in rows if row.stage == "live"}
    assert len(rows) > len(days)
    assert all(day < datetime.now(UTC) - timedelta(days=59) for day in days.values())
    # rows of an older seed get their day, and one that is set stays
    first = min(days)
    Client.objects.filter(slug=first).update(went_live_at=None)  # guard: unscoped-ok: test
    assert "1 go-live days" in run()
    again = {row.slug: row.went_live_at for row in rows.all() if row.went_live_at}
    assert set(again) == set(days) and all(again[slug] == days[slug] for slug in days if slug != first)


def test_a_live_client_it_did_not_make_gets_no_go_live_day(settings, clock):
    from tests.fleet.conftest import make_client

    settings.DEBUG = True
    sign_in(clock, "owner@example.test", owner=True)
    theirs = make_client(slug="sample-client-01", stage="live", notes="Someone's real client.")
    run()
    theirs.refresh_from_db()
    assert theirs.went_live_at is None


def test_a_second_run_creates_nothing_new(seeded):
    before = counts()
    assert before["onboarding.onboarding"] == 1
    assert before["onboarding.onboardingasset"] == 2
    out = run()
    assert counts() == before
    assert "nothing new" in out


def test_the_seed_finishes_the_onboarding_brand(seeded):
    from onboarding import brand_rules, services
    from onboarding.management.commands.seed_panel_demo_onboarding import CLIENT_SLUG, MARK
    from onboarding.models import AssetRole, Onboarding, OnboardingAsset

    row = Onboarding.objects.get()  # guard: unscoped-ok: test
    assert row.client.slug == CLIENT_SLUG and row.created_by == seeded.user
    assert row.brand["legal_name"] == MARK
    assert row.brand_done_at is not None
    summary = _get(seeded, "onboarding/")["results"]
    assert len(summary) == 1 and summary[0]["brand_done"] is True
    # guard: unscoped-ok: test
    assets = dict(OnboardingAsset.objects.filter(onboarding=row).values_list("role", "suffix"))
    assert assets == {AssetRole.LOGO: ".png", AssetRole.FAVICON: ".svg"}
    brand, files = services.brand_files(row)
    checker = brand_rules.Checker(json.loads(brand_rules.SCHEMA_PATH.read_text(encoding="utf-8")))
    assert checker.errors(checker.root, brand) == []
    assert FORBIDDEN.search(json.dumps([row.brand, brand, *files])) is None
    assert all(FORBIDDEN.search(data.decode("latin-1")) is None for data in files.values())


def test_a_reopened_demo_brand_stays_reopened(seeded):
    from onboarding.models import Onboarding, OnboardingAsset

    row = Onboarding.objects.get()  # guard: unscoped-ok: test
    response = seeded.send(
        "put", f"/api/onboarding/{row.pk}/brand/", {"version": row.version, "values": {"name_accent": "Preview"}}
    )
    assert response.status_code == 200 and response.json()["brand_done"] is False
    assets = list(OnboardingAsset.objects.filter(onboarding=row))  # guard: unscoped-ok: test
    before = snapshot([row, *assets])
    out = run()
    assert "nothing new" in out and f"onboarding ({row.client.slug})" not in out
    assert snapshot([row, *assets]) == before


def test_a_strangers_onboarding_on_a_seed_client_is_kept_and_reported(settings, clock):
    from onboarding.management.commands.seed_panel_demo_onboarding import CLIENT_SLUG
    from onboarding.models import Onboarding, OnboardingAsset
    from tests.fleet.conftest import make_client

    settings.DEBUG = True
    owner = sign_in(clock, "owner@example.test", owner=True)
    client = make_client(
        name="Sample Client 03", slug=CLIENT_SLUG, domain=f"{CLIENT_SLUG}.example.test", notes=panel_demo.MARK
    )
    # guard: unscoped-ok: test setup
    row = Onboarding.objects.create(client=client, created_by=owner.user, brand={"name_primary": "Separate Draft"})
    before = snapshot([row])
    out = run()
    assert f"onboarding ({CLIENT_SLUG})" in out
    assert snapshot([row]) == before
    assert Onboarding.objects.count() == 1  # guard: unscoped-ok: test
    assert not OnboardingAsset.objects.exists()  # guard: unscoped-ok: test


def test_rows_it_did_not_make_stay_byte_unchanged_after_two_runs(settings, clock):
    """Rows with the seed's names or keys but not its mark: never adopted, changed or reused, and reported."""
    from accounts.models import StaffUser
    from crm.models import FollowUp, ProspectActivity, Source
    from features.models import Package
    from rbac.models import UserRole
    from tests.accounts.conftest import make_user
    from tests.crm.conftest import make_prospect
    from tests.fleet.conftest import make_client, make_release, make_server
    from tests.rbac.conftest import make_role

    settings.DEBUG = True
    owner = sign_in(clock, "owner@example.test", owner=True)
    strangers = [
        make_client(name="Sample Client 01", slug="sample-client-01", notes="Someone's real notes."),
        make_server(label="sample-srv-05", notes="Someone's server."),
        make_release("v1.9.0"),
        Package.objects.create(name="Sample Starter", features=[]),  # guard: unscoped-ok: test setup
        make_role({"clients.view": "all"}, name="Sample Sales"),
        make_user("demo-seed-staff3@example.test")[0],  # not the seed's name
        make_prospect(owner.user, name="Sample Prospect 03", notes="A real lead."),
        make_prospect(owner.user, name="Another Lead", phone="+20 100 000 0204"),  # the seed's lead 04's phone
        # guard: unscoped-ok: test setup
        Source.objects.create(slug="sample_partner_network_demo", name="Sample Partner Network (demo)", order=50),
    ]
    before = snapshot(strangers), owner_state(owner.user)
    first, second = run(), run()
    out = first + second
    assert (snapshot(strangers), owner_state(owner.user)) == before
    for what in ("client (sample-client-01)", "server (sample-srv-05)", "release (v1.9.0)", "package (Sample Starter)",
                 "role (Sample Sales)", "staff user (demo-seed-staff3@example.test)", "lead (Sample Prospect 03)",
                 "lead (Sample Prospect 04: another lead holds its contact)"):  # fmt: skip
        assert what in out
    # nothing hangs on them either
    client, role, staff3, lead = strangers[0], strangers[4], strangers[5], strangers[6]
    assert not client.servers.exists() and not client.contacts.exists()
    assert not UserRole.objects.filter(role=role).exists() and not UserRole.objects.filter(user=staff3).exists()
    assert (
        not ProspectActivity.objects.filter(prospect=lead).exists()
        and not FollowUp.objects.filter(prospect=lead).exists()
    )
    assert StaffUser.objects.filter(email__iexact="demo-seed-staff3@example.test").count() == 1
    assert "nothing new" in second  # the seed made its own rows around them, once


def test_invoices_and_payments_it_did_not_make_stay_byte_unchanged(seeded):
    """A person's draft and an issued invoice for a seed client and month, and a payment holding a seed reference: never
    issued, rewritten or adopted by a later run, and reported."""
    from django.utils import timezone

    from finance.models import Invoice, Payment

    # the two overdue ones (the issued and the void one of PR F7a are another month each)
    overdue = ("DEMO-SEED-0001", "DEMO-SEED-0002")
    ours = list(Invoice.objects.filter(number__in=overdue).order_by("number"))  # guard: unscoped-ok
    assert len(ours) == 2
    now = timezone.now()
    # the seed's two are set aside (void, as a person voids one), so the month is free for someone else's invoice
    for invoice in ours:
        invoice.status, invoice.voided_at, invoice.void_reason = "void", now, "test"
        invoice.save()
    shared = ("client", "contract_version", "period", "period_start", "period_end", "currency", "subtotal_minor",
              "total_minor")  # fmt: skip
    draft, issued = ours
    strangers = [
        Invoice.objects.create(**{f: getattr(draft, f) for f in shared}, built_at=now),  # guard: unscoped-ok: test
        Invoice.objects.create(  # guard: unscoped-ok: test setup
            **{f: getattr(issued, f) for f in shared},
            built_at=now,
            status="issued",
            number="INV-2026-0042",
            issued_on=issued.issued_on,
            due_on=issued.due_on,
            issued_at=now,
            snapshot="{}",
            snapshot_sha256="0" * 64,
        ),
        Payment.objects.create(  # guard: unscoped-ok: test setup
            client=draft.client,
            kind="payment",
            method="bank_transfer",
            amount_minor=100,
            currency="EGP",
            received_on=draft.period,
            reference="DEMO-SEED-PAY-0002",
            note="A real payment.",
            recorded_at=now,
            recorded_by=seeded.user,
        ),
    ]
    before = snapshot(strangers)
    out = run() + run()
    assert snapshot(strangers) == before
    for invoice in ours:
        assert f"invoice ({invoice.client.name}, {invoice.period:%Y-%m})" in out
    assert "payment (DEMO-SEED-PAY-0002)" in out


def test_a_person_voiding_the_seed_invoices_leaves_the_next_run_with_nothing_to_do(seeded, clock):
    """Every invoice the seed numbered, voided by a person: the next run neither builds the month again nor reuses the
    number (Invoice.number is unique), and leaves the void rows as they are."""
    from django.core.cache import cache
    from django.utils import timezone

    from finance.models import Invoice

    numbered = ("DEMO-SEED-0001", "DEMO-SEED-0002", "DEMO-SEED-0003", "DEMO-SEED-0005")
    for number in ("DEMO-SEED-0001", "DEMO-SEED-0002", "DEMO-SEED-0005"):  # through the service, as a person does
        invoice = Invoice.objects.get(number=number)  # guard: unscoped-ok: test
        cache.clear()  # the step-up throttle is tested in tests/accounts
        seeded.step_up(clock, "finance.invoice")
        body = {"version": invoice.version, "reason": "Sent to the wrong address", "reason_code": "issued_in_error"}
        response = seeded.send("post", f"/api/finance/invoices/{invoice.pk}/void/", body)
        assert response.status_code == 200, (number, response.content)
    # DEMO-SEED-0003 holds the seed's credit note, so the service refuses to void it: set aside as the void it would be
    credited = Invoice.objects.get(number="DEMO-SEED-0003")  # guard: unscoped-ok: test
    credited.status, credited.voided_at, credited.void_reason = "void", timezone.now(), "test"
    credited.save()
    voided = list(Invoice.objects.filter(number__in=numbered).order_by("number"))  # guard: unscoped-ok: test
    assert [invoice.status for invoice in voided] == ["void"] * 4
    before, rows = counts(), snapshot(voided)
    out = run() + run()  # no IntegrityError on a reused number
    assert snapshot(voided) == rows
    assert counts() == before
    assert "nothing new" in out


def test_seeded_stable_releases_carry_a_made_up_release_json_and_a_marked_fake_signature(seeded):
    """P10: the seed's own stable releases get a pair (the mirror job writes it for real ones), marked as made up, the
    signature a fake that verifies nothing, stored ``signature_unverified``; a second run leaves it as it is."""
    import hashlib

    from releases import release_signature
    from releases.models import Release
    from tests.releases.signing import TestKey

    ours = Release.objects.filter(html_url__startswith=panel_demo.RELEASE_URL)  # guard: unscoped-ok: test
    stable = [row for row in ours if not row.prerelease]
    assert stable and all(row.release_json is not None for row in stable)
    assert all(row.release_json is None for row in ours if row.prerelease)
    for row in stable:
        body, sig = bytes(row.release_json), bytes(row.release_json_sig)
        data = json.loads(body)
        assert data["version"] == row.tag and data["stable"] is True and data["demo_seed"] == panel_demo.MARK
        # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
        assert row.release_json_sha256 == hashlib.sha256(body).hexdigest()
        # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
        assert row.release_signature == "signature_unverified" and b"FAKE" in base64_body(sig)
        assert not release_signature.verify(TestKey().public, body, sig)
    before = snapshot(stable)
    run()
    assert snapshot(stable) == before


def base64_body(armored: bytes) -> bytes:
    import base64

    return base64.b64decode(b"".join(armored.splitlines()[1:-1]))


def test_the_seed_session_is_revoked_and_staff_cannot_sign_in(seeded):
    from accounts.models import StaffUser, UserSession

    sessions = UserSession.objects.filter(user_agent=panel_demo.USER_AGENT)  # guard: unscoped-ok: test
    assert sessions.exists() and not sessions.filter(revoked_at__isnull=True).exists()
    staff = StaffUser.objects.filter(email__endswith="@example.test").exclude(pk=seeded.user.pk)  # guard: unscoped-ok
    assert staff.count() == 5
    assert not any(user.has_usable_password() or user.totp_ciphertext for user in staff)


def _get(actor, path: str):
    response = actor.get("/api/" + path)
    assert response.status_code == 200, (path, response.status_code, response.content[:300])
    return response.json()


def _dig(value, dotted: str):
    for part in dotted.split("."):
        value = value.get(part) if isinstance(value, dict) else None
    return value


def _rows(body, checks: list[str] | None):
    if checks:
        return {name: _dig(body, name) for name in checks}
    if isinstance(body, dict) and "results" in body:
        return {"results": body["results"]}
    return {"body": body}


def _empty(value) -> bool:
    return value is None or value == 0 or value == "" or value in ([], {})


def _params(actor) -> dict[str, str]:
    found: dict[str, str] = {}
    for name, rule in MAP["params"].items():
        body = _get(actor, _fill(rule["from"], found))
        rows = body["results"] if isinstance(body, dict) and "results" in body else body
        assert rows, f"no row for the page parameter {name}: {rule['from']}"
        found[name] = str(_dig(rows[0], rule["field"]))
    return found


def _fill(text: str, params: dict[str, str]) -> str:
    return re.sub(r"\{(\w+)\}", lambda match: quote(params[match.group(1)], safe=""), text).replace(" ", "%20")


def _reads(entry: dict):
    yield from entry.get("api", [])
    for tab in entry.get("tabs", {}).values():
        yield from tab.get("api", [])


def test_every_page_and_tab_shows_data(seeded):
    params = _params(seeded)
    empty, texts = [], []
    for route, entry in MAP["routes"].items():
        for read in _reads(entry):
            path, checks = (read, None) if isinstance(read, str) else (read["path"], read.get("check"))
            body = _get(seeded, _fill(path, params))
            texts.append(json.dumps(body))
            empty += [f"{route}: {path} -> {name}" for name, value in _rows(body, checks).items() if _empty(value)]
    assert empty == []
    assert FORBIDDEN.search(" ".join(texts)) is None


def test_every_tab_of_the_contracts_page_has_a_contract(seeded):
    from django.utils import timezone

    today = timezone.localdate().isoformat()
    rows = _get(seeded, "finance/contracts/")["results"]
    ended = [row for row in rows if row["ends_on"] is not None]
    upcoming = [row for row in rows if row["ends_on"] is None and row["versions"][0]["starts_on"] > today]
    in_force = [row for row in rows if row["ends_on"] is None and row["versions"][0]["starts_on"] <= today]
    assert ended and upcoming and in_force
    assert any(len(row["versions"]) > 1 for row in in_force)


def test_the_client_finance_page_has_every_kind_of_invoice_and_payment(seeded):
    """PR F7a: the first client's Invoices tab has a draft, an issued, an overdue and a void invoice and a credit note;
    its Payments tab a payment, a refund, a reversal (of a reversed payment) and a confirmed duplicate."""
    params = _params(seeded)
    client = params["contract_client"]
    rows = _get(seeded, f"finance/invoices/?client={client}")["results"]
    assert {row["status"] for row in rows} == {"draft", "issued", "overdue", "void"}
    issued = [row for row in rows if row["status"] == "issued"]
    assert issued and issued[0]["days_overdue"] == 0 and issued[0]["due_on"] >= issued[0]["issued_on"]
    assert [note["number"] for row in rows for note in row["credit_notes"]] == ["DEMO-SEED-CN-0001"]
    void = next(row for row in rows if row["status"] == "void")
    assert void["number"] == "DEMO-SEED-0004" and void["void_reason_code"] == "issued_in_error"
    payments = _get(seeded, f"finance/clients/{client}/payments/")["results"]
    assert {row["kind"] for row in payments} == {"payment", "refund", "reversal"}
    assert any(row["duplicate_confirmed"] and row["duplicate_reason"] == "separate_payment" for row in payments)
    reversal = next(row for row in payments if row["kind"] == "reversal")
    reversed_row = next(row for row in payments if row["id"] == reversal["reverses"])
    assert reversed_row["reversed_by"] == reversal["id"] and reversed_row["reference"] == "DEMO-SEED-PAY-0003"


def test_one_history_invoice_is_paid_and_one_partly_paid(seeded):
    (paid,) = _get(seeded, "finance/invoices/?settlement=paid")["results"]
    assert paid["number"] == "DEMO-SEED-H01-06" and (paid["open_minor"], paid["days_overdue"]) == (0, 0)
    (part,) = _get(seeded, "finance/invoices/?settlement=partly_paid")["results"]
    assert part["number"] == "DEMO-SEED-H02-02" and part["paid_minor"] > 0 and part["open_minor"] > 0
    assert part["days_overdue"] > 0  # late, for what is open


def test_the_client_finance_pages_read_only_tabs_have_rows(seeded):
    """PR F7b: the first client's Plan tab has its two versions, the one in force first with its commission terms; its
    Servers and Releases tabs a server with the release recorded as running on it and a monthly cost; and its deploy
    history the seed's deployments."""
    params = _params(seeded)
    client = params["contract_client"]
    plan = _get(seeded, f"finance/clients/{client}/plan/")
    assert plan["commission"] == "shown" and len(plan["results"]) == 2
    assert plan["results"][0]["in_force"] and plan["results"][0]["commission_terms"]
    servers = _get(seeded, f"monitoring/fleet/?client={client}")["results"]
    assert servers and all(row["version"] for row in servers)
    assert all(row["monthly_cost"] for row in servers)
    assert _get(seeded, f"clients/{client}/deployments/")["results"]


def test_an_invoice_with_a_commission_line_shows_hidden_without_business_metrics(seeded, clock):
    """The fourth client's issued invoice carries a commission line (flat terms): its total and line are shown to the
    Owner, and hidden (``"commission": "hidden"``) from a ``finance.view`` holder without
    ``clients.business_metrics``."""
    from finance.models import Invoice

    invoice = Invoice.objects.get(number="DEMO-SEED-0005")  # guard: unscoped-ok: test
    assert invoice.status == Invoice.Status.ISSUED
    shown = _get(seeded, f"finance/invoices/{invoice.pk}/")
    assert shown["commission"] == "shown" and shown["total_minor"] and shown["snapshot"]
    reader = sign_in(clock, "finance.only@example.test", {"finance.view": "all"})
    hidden = _get(reader, f"finance/invoices/{invoice.pk}/")
    assert hidden["commission"] == "hidden" and hidden["total_minor"] is None and hidden["snapshot"] is None
    assert [line["amount_minor"] for line in hidden["lines"] if line["kind"] == "commission"] == [None]


def test_the_seed_credit_note_and_void_go_through_the_audit_and_stay_once(seeded):
    """The void went through ``invoices.void`` and the reversal through ``payments.reverse`` (their audit events); the
    credit note is the seed's reserved number, never the panel's counter; a second run adds none of them again."""
    from audit.models import AuditEvent
    from finance.models import CreditNote, DocumentCounter, Payment

    events = AuditEvent.objects.filter(outcome="success")  # guard: unscoped-ok: test
    assert events.filter(action="finance.invoice_voided").count() == 1
    assert events.filter(action="finance.payment_reversed").count() == 1
    assert not DocumentCounter.objects.exists()  # guard: unscoped-ok: test (no counter row is the seed's)
    run()
    assert CreditNote.objects.count() == 1  # guard: unscoped-ok: test
    assert Payment.objects.filter(kind="reversal").count() == 1  # guard: unscoped-ok: test


def test_the_owner_has_follow_ups_overdue_due_today_and_upcoming(seeded):
    tabs = _get(seeded, "crm/follow-ups/counts/")["tabs"]
    assert all(tabs[name] for name in ("overdue", "today", "upcoming")), tabs


def test_a_uat_client_has_a_server_without_the_agent_and_a_release_to_offer(seeded):
    """The deploy dialog's warning (GAP 9) shows in the demo: Sample Client 03 (uat) has a release it may receive and a
    server in service that the agent never reported from."""
    client = _get(seeded, "clients/?search=sample-client-03")["results"][0]
    body = _get(seeded, f"clients/{client['id']}/deployments/")
    server = _get(seeded, "servers/?search=sample-srv-03")["results"][0]
    assert [row["tag"] for row in body["eligible_releases"]] == ["v1.9.0"]
    assert body["server_warnings"] == {server["id"]: ["backup_unverified_no_agent"]}
    assert server["status"] == "provisioned"


def test_the_release_mirrored_for_a_uat_client_has_one_pending_rebuild_that_never_verifies(seeded):
    """GAP 8b: the release page shows a client's pending rebuild and the Owner's Accept action. The seeded pair is
    made up and marked, its signature the seed's FAKE one: accepting it is refused (``not_verified``)."""
    from releases.models import ReleaseRebuild

    release = _get(seeded, "releases/?search=v1.9.0")["results"][0]
    (row,) = _get(seeded, f"releases/{release['id']}/rebuilds/")
    assert (row["state"], row["tag"], row["slug"]) == ("pending", "v1.9.0-r1", "sample-client-03")
    rebuild = ReleaseRebuild.objects.get(pk=row["id"])  # guard: unscoped-ok: test
    assert panel_demo.MARK.encode() in bytes(rebuild.release_json)
    assert b"FAKE" in base64_body(bytes(rebuild.release_json_sig))
    response = seeded.send("post", f"/api/releases/{release['id']}/rebuilds/{row['id']}/accept/", {"version": 1})
    assert response.status_code == 409 and response.json()["code"] == "not_verified"


def test_the_seeded_dry_runs_carry_the_engine_own_codes(seeded):
    """A passed dry-run is ``dry_run_ok`` and a failed one an exit-map code: never a code the page would show as a
    refusal of its own (``Refused or stopped: ok``)."""
    rows = _get(seeded, "deployments/")["results"]
    results = {row["dry_run_result"] for row in rows}
    assert results == {"dry_run_ok", "preflight"}  # preflight: deploy.sh's exit 4 (deployments.exitmap)


def test_the_expenses_part_fills_the_vendor_list_with_made_up_vendors(seeded):
    """Every way of billing, each vendor with an owner and an expense, and the two cards over the list filled."""
    rows = _get(seeded, "finance/vendors/")["results"]
    assert {row["billing"] for row in rows} == {"subscription", "prepaid", "postpaid", "yearly"}
    assert all(row["name"].startswith("Sample ") and row["owner"] and row["last_expense"] for row in rows)
    assert all((row["next_due"] is None) == (row["billing"] == "prepaid") for row in rows)
    cards = _get(seeded, "finance/vendors/due/")
    assert cards["next_one"] and cards["subscriptions_due"]["count"] == 3
    assert {row["currency"] for row in cards["subscriptions_due"]["expected"]} == {"EUR", "USD"}


# --- the map follows the router --------------------------------------------------------------------------------------


def _alert_kinds(actor) -> set[str]:
    body = _get(actor, "alerts/?subject_type=client&page_size=200")
    return {row["kind"] for row in body["results"]}


def test_overdue_invoices_raise_the_warning_for_finance_and_the_proposal_for_owners_only(seeded, clock):
    """What the Alerts-page shots need (PR F6): the Owner sees a suspension proposal and the day-1 warning; a
    ``finance.view`` holder sees the warning, never the proposal; a non-Owner without finance sees neither."""
    from finance.models import Invoice
    from rbac.models import Role

    overdue = Invoice.objects.filter(
        status=Invoice.Status.OVERDUE, number__startswith="DEMO-SEED-"
    )  # guard: unscoped-ok
    assert overdue.count() == 2
    assert {"finance.suspension_proposal", "finance.invoice_overdue"} <= _alert_kinds(seeded)
    finance = sign_in(clock, "finance.reader@example.test", {"finance.view": "all"})
    assert "finance.invoice_overdue" in _alert_kinds(finance)
    assert "finance.suspension_proposal" not in _alert_kinds(finance)
    support = sign_in(clock, "support.reader@example.test", {"alerts.view": "all", "clients.view": "all"})
    assert not {"finance.suspension_proposal", "finance.invoice_overdue"} & _alert_kinds(support)
    # the seed's roles carry the same split, for the people the main session signs in for the shots
    roles = {role.name: set(role.grants.values_list("permission", flat=True)) for role in Role.objects.all()}
    assert "finance.view" in roles["Sample Finance"] and "finance.view" not in roles["Sample Support"]


def test_the_seed_records_one_send_of_its_own_issued_invoice_and_sends_no_email(seeded):
    """PR F9: the invoice overdue a day carries one recorded send to its client's seed contact; no email left."""
    from django.core import mail

    from finance.models import InvoiceSend

    (row,) = InvoiceSend.objects.all()  # guard: unscoped-ok: test
    assert row.invoice.number == "DEMO-SEED-0001" and row.outcome == "sent" and row.credit_note_id is None
    assert row.invoice.client.contacts.filter(pk=row.contact_id, name="Sample Contact 02").exists()
    assert mail.outbox == []
    detail = _get(seeded, f"finance/invoices/{row.invoice_id}/")
    assert [item["id"] for item in detail["sends"]] == [str(row.pk)]


def test_the_seed_names_the_seller_only_while_the_settings_have_no_name(seeded):
    """PR F9: the seed's own made-up company name, through the service (audited, with a step-up), set once."""
    from audit.models import AuditEvent
    from finance import finance_settings
    from finance.management.commands.seed_panel_demo_finance import COMPANY

    assert COMPANY == "Khatwa (demo)" and finance_settings.current().company_name == COMPANY
    assert _get(seeded, "finance/settings/")["company_name"] == COMPANY
    changed = AuditEvent.objects.filter(action="finance.settings_changed")  # guard: unscoped-ok: test
    assert [event.details for event in changed] == [{"fields": ["company_name"]}]
    run()
    assert changed.count() == 1


def test_a_company_name_someone_set_is_kept_and_reported(settings, clock):
    from finance import finance_settings

    settings.DEBUG = True
    sign_in(clock, "owner@example.test", owner=True)
    row = finance_settings.current()
    row.company_name = "Made-up Seller"
    row.save()
    out = run()
    assert "finance settings (company name)" in out
    assert finance_settings.current().company_name == "Made-up Seller"


def test_the_revenue_dashboard_has_twelve_months_of_revenue_and_cost_and_rates_but_one(seeded):
    """PR F8: issued history for the seed's clients, each seed server's cost per month, and a made-up rate (EUR to
    EGP) for each of the 12 closed months but one (``FX_GAP`` back): there the margin says "no rate", elsewhere it is
    converted. Only the seed's own rows."""
    from finance.management.commands.seed_panel_demo_finance import FX_GAP, FX_MARK
    from finance.models import FxRate, Invoice, ServerCostMonth
    from finance.revenue import shift
    from finance.server_costs import last_closed_month

    body = _get(seeded, "finance/revenue/")
    assert len(body["months"]) == 12 and body["columns"] == ["revenue", "cost", "margin"]
    rows = {row["client"]["name"]: row for row in body["clients"] if row["client"]}
    first, second = rows["Sample Client 01"], rows["Sample Client 02"]
    with_revenue = [cell for cell in first["months"] if cell["revenue"]]
    # Nine months from issued history and one from the overdue invoice. The dashboard groups by issue date.
    assert len(with_revenue) == 10 and all(a["currency"] == "EGP" for c in with_revenue for a in c["revenue"])
    assert all(cell["cost"] for cell in first["months"])
    last = last_closed_month()
    gap = f"{shift(last, 1 - FX_GAP):%Y-%m}"
    # revenue in EGP and cost in EUR: converted with the month's rate, but "no rate" in the gap month
    assert any(cell["month"] == gap for cell in with_revenue)
    for cell in with_revenue:
        if cell["month"] == gap:
            assert cell["margin"] == {"state": "no_rate", "currency": "EGP", "missing": ["EUR"]}
        else:
            assert cell["margin"]["state"] == "ok" and cell["margin"]["converted"] is True, cell
    (latest,) = [cell for cell in second["months"] if cell["month"] == f"{last:%Y-%m}"]
    assert latest["revenue"] and latest["margin"]["state"] == "ok" and latest["margin"]["converted"] is True
    assert any(row["client"] is None for row in body["clients"])  # the unassigned server's cost
    assert body["providers"] and body["payments_linked"] is False
    history = Invoice.objects.filter(number__startswith="DEMO-SEED-H")  # guard: unscoped-ok: test
    assert history.count() >= 20 and set(history.values_list("status", flat=True)) == {"issued"}
    rates = FxRate.objects.all()  # guard: unscoped-ok: test
    assert {(r.from_currency, r.to_currency, r.source_note, r.rate) for r in rates} == {
        ("EUR", "EGP", FX_MARK, Decimal(50))
    }
    wanted = {shift(last, -back) for back in range(12) if back != FX_GAP - 1}
    assert sorted(r.month for r in rates) == sorted(wanted) and len(wanted) == 11
    costs = ServerCostMonth.objects.all()  # guard: unscoped-ok: test
    assert costs.exists() and set(costs.values_list("server__notes", flat=True)) == {panel_demo.MARK}


@pytest.mark.parametrize(
    ("today", "gap"),
    [
        ("2026-01-01", "2025-08"),
        ("2026-03-31", "2025-10"),
        ("2026-07-01", "2026-02"),
        ("2026-09-24", "2026-04"),
        ("2026-12-17", "2026-07"),
        ("2026-12-18", "2026-07"),
    ],
)
def test_seeded_revenue_and_fx_gap_across_calendar_boundaries(settings, monkeypatch, today, gap):
    from django.utils import timezone

    from finance import revenue
    from tests.accounts.conftest import make_user

    now = datetime.fromisoformat(today).replace(hour=12, tzinfo=UTC)
    monkeypatch.setattr(timezone, "now", lambda: now)
    settings.DEBUG = True
    owner, _ = make_user("owner@example.test", owner=True, with_totp=False)
    run()

    body = revenue.dashboard(owner)
    first = next(row for row in body["clients"] if row["client"] and row["client"]["name"] == "Sample Client 01")
    assert len(first["months"]) == 12 and all(cell["cost"] for cell in first["months"])
    with_revenue = [cell for cell in first["months"] if cell["revenue"]]
    assert len(with_revenue) == 10
    assert [cell["month"] for cell in with_revenue if cell["margin"]["state"] == "no_rate"] == [gap]


def test_a_month_with_someones_rate_keeps_it_and_is_reported(settings, clock):
    """Someone's rate for the demo's pair is never replaced (rates are append-only and not the seed's): the month
    keeps it, the run says so, and every other month gets the seed's rate once."""
    from finance.management.commands.seed_panel_demo_finance import FX_GAP, FX_MARK
    from finance.models import FxRate
    from finance.revenue import shift
    from finance.server_costs import last_closed_month

    settings.DEBUG = True
    owner = sign_in(clock, "owner@example.test", owner=True)
    month = shift(last_closed_month(), -3)
    theirs = FxRate.objects.create(
        month=month, from_currency="EUR", to_currency="EGP", rate=Decimal("49.5"), source_note="Made-up sheet",
        entered_by=owner.user,
    )  # fmt: skip
    out = run()
    assert f"exchange rate ({month:%Y-%m}, EUR)" in out
    in_month = FxRate.objects.filter(month=month)  # guard: unscoped-ok: test
    assert list(in_month.values_list("pk", "rate")) == [(theirs.pk, Decimal("49.5"))]
    ours = FxRate.objects.filter(source_note=FX_MARK)  # guard: unscoped-ok: test
    assert ours.count() == 10 and month not in set(ours.values_list("month", flat=True))
    assert shift(last_closed_month(), 1 - FX_GAP) not in set(ours.values_list("month", flat=True))
    run()
    assert FxRate.objects.count() == 11  # guard: unscoped-ok: test


def router_paths(source: str) -> set[str]:
    paths = {"/" + match for match in re.findall(r'\bpath:\s*"([^"]+)"', source)}
    if re.search(r"\bindex:\s*true", source):
        paths.add("/")
    return {"*" if path == "/*" else path.replace("//", "/") for path in paths}


@pytest.mark.skipif(not ROUTER.is_file(), reason="the frontend is not mounted (dev container); CI checks it")
def test_every_route_of_the_router_is_in_the_map():
    routes = router_paths(ROUTER.read_text())
    assert routes - set(MAP["routes"]) == set(), "add the new page to tests/demo_coverage.json, with its seed"
    assert set(MAP["routes"]) - routes == set(), "tests/demo_coverage.json names a route the router no longer has"


def test_the_route_guard_reads_paths_and_the_index():
    source = '{ index: true, element: <A /> },\n{ path: "crm/leads/:id", element: <B /> },\n{ path: "*" }'
    assert router_paths(source) == {"/", "/crm/leads/:id", "*"}


def test_every_entry_has_reads_or_a_reason():
    for route, entry in MAP["routes"].items():
        assert entry.get("api") or entry.get("exempt"), route
        for tab, value in entry.get("tabs", {}).items():
            assert value.get("api") or value.get("exempt"), f"{route} tab {tab}"
