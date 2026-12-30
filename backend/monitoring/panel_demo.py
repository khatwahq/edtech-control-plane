"""The local demo of the whole panel (``manage.py seed_panel_demo``, docs/DEVELOPMENT.md, "Panel demo seed"): every
page and tab of a LOCAL panel filled with realistic, made-up data. Development only: the command refuses unless
``DEBUG`` is on and the settings are not the production ones, and nothing is written then.

**Who acts.** The demo Owner that already exists in the dev database (``DEMO_OWNER_EMAIL``, else the first active
Owner): no user's password or TOTP is created or changed. The apps' services ask for a live session of the person
acting and, for the sensitive writes, a fresh step-up proof. The seed opens ONE session for the Owner with
``accounts.services.create_session`` (its secret is never shown, so no browser can use it), writes each step-up proof
on that session just before the service that spends it (``Context.prove``: the one direct write on the sign-in path;
the code a person types is what the seed cannot have), and revokes the session at the end
(``accounts.services.revoke``).

**Through the apps' own services**, so every audit event, version and trigger is the one a person's action makes.
Direct writes only where no service can make the row, each named here:

- ``Context.prove``: the step-up proof (above);
- the status demo of ``monitoring.demo`` (samples, health, alerts, business numbers; its own docstring says why);
- releases (``_releases``): the poll's service also writes the poll's own state, a row the seed did not create; and
  the stored ``release.json`` pair of a seeded stable release (``_release_pair``), which only the mirror job writes
  (it needs GitHub): a made-up file and a FAKE signature, both marked, stored ``signature_unverified``, so the
  release pages show one. Only on the seed's own releases that have none yet;
- deployments (``_deployments``): a deployment through the service needs a release mirrored by skopeo from a registry
  and a dry-run over SSH. The demo writes finished deployments only (never an active one, so no worker picks one up);
- one release mirrored for one client (``_no_agent``): the mirror job copies images with skopeo, so the seed writes
  its own release's ``mirror_state`` and image rows, and the deploy dialog has a release to offer;
- one client's move from the owner's Mac key to the panel's key (``_mac_rotation``, GAP 7): only the signer (with
  ``SIGN_KEK``) signs a file and only the ssh-worker delivers one, so the seed writes a delivered move directly: a
  made-up rotation whose signature is a marked FAKE (it verifies nothing; the fingerprints are made up, no key exists),
  its paired file (made-up bytes, never sent) and one delivery whose answer was lost, all on a request whose reason is
  the mark;
- one pending client rebuild on that release (``_rebuild``, GAP 8b): only the mirror job records one, so the seed
  writes it, with a made-up rebuilt file (marked) and the FAKE signature;
- one finished look at a server's panel endpoints (``_endpoints``, GAP 15): the real one needs SSH, so the seed
  writes the ``show`` job's row with made-up values of another panel (reserved ``old-panel.example.test`` names), and
  the Server sheet shows its warning;
- the CRM's overdue follow-ups and the staff accounts' activation (their part commands say why);
- finance's issued invoices and its credit note, numbered from reserved numbers instead of the panel's counters (the
  finance part command says why).

**Only its own rows** (the Supervisor's ruling on demo seeds, APPROVALS "Platform #180"). Every row the seed makes
has a natural key with a reserved name (``Sample Client 01``, ``sample-srv-01``, ``demo-seed-staff1@...``) AND a mark
it sets itself: ``MARK`` in a ``notes``, ``description`` or ``note`` field, or, for a model without one, a reserved
form of its key (a release's URL under ``RELEASE_URL``, a deployment's reason, a contract's number on a marked client).
A row with the key but not the mark is never adopted, changed or reused: it is left alone and reported
(``Context.skipped``), and whatever would hang on it is not seeded. The demo Owner is only the actor: read, never
changed. Shared rows the seed did not create are not touched either: the finance Settings (one row for the panel), the
invoice and credit note counters (so none is numbered by the services) and the release poll's state (so releases are
written directly).

**Idempotent.** A row of the seed's own is left as it is, so a second run creates nothing new. The status demo replaces
its own rows with the same number of rows; the audit log grows by the session and the business-source events each run.

**Made up only.** Names ``Sample ...``, e-mail addresses ``@example.test``, phones ``+20 100 000 0xxx``, domains
``*.example.test``, addresses from the documentation ranges. Nothing is contacted.

The parts whose services live in another app are that app's own commands (``PARTS``), called here with this context:
an app reaches another only through its services and models.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management import call_command
from django.db import transaction
from django.test import RequestFactory
from django.utils import timezone

from accounts import services as accounts
from accounts.models import StaffUser, UserSession
from audit import services as audit
from deployments.models import DeployJob, Deployment, DeploymentStep, EndpointsJob, FeatureDelivery
from features import services as features
from features.models import ChosenPackage, FeatureFile, MacRotation, Package, SigningRequest
from fleet import services as fleet
from fleet.models import Client, ClientContact, Server
from notifications import services as alerts
from notifications.models import Alert
from rbac import services as rbac
from releases import services as releases
from releases.models import MirrorState, Release, ReleaseImage, ReleaseRebuild, SignatureState, rebuild_tag

from . import demo

OWNER_ENV = "DEMO_OWNER_EMAIL"
USER_AGENT = "seed_panel_demo (local demo seed)"
PARTS = (
    "seed_panel_demo_staff",
    "seed_panel_demo_crm",
    "seed_panel_demo_finance",
    "seed_panel_demo_onboarding",
    "seed_panel_demo_expenses",
)
# The seed's mark: in the notes, description or note of every row it makes that has such a field. Editing it away
# makes the row a stranger's: the seed then leaves it alone.
MARK = "seed_panel_demo: made-up data of the local demo. Edit this note and the demo seed leaves the row alone."
REQUEST_PREFIX = "demo-seed-"  # the request id of every audit event the seed writes (the log shows what it did)
RELEASE_URL = "https://github.com/demo-seed-invalid/sample-platform/releases/tag/"  # a release's mark (no notes field)
FOREIGN = object()  # ``Context.mine``: a row with the seed's key that the seed did not make


def allowed() -> bool:
    """The guard of ``seed_status_demo``, exactly: DEBUG on and not the production settings."""
    module = getattr(settings, "SETTINGS_MODULE", "") or ""
    return bool(settings.DEBUG) and not module.endswith(".prod")


class NoOwner(Exception):
    """No demo Owner to act as: the seed writes nothing."""


def find_owner() -> StaffUser:
    email = os.environ.get(OWNER_ENV, "").strip()
    owners = rbac.active_owners().filter(activated_at__isnull=False).order_by("created_at", "pk")
    owner = owners.filter(email__iexact=email).first() if email else owners.first()
    if owner is None:
        raise NoOwner(email)
    return owner


@dataclass
class Context:
    """What every part acts with: the Owner, a request carrying the seed's session, and today (Cairo)."""

    actor: StaffUser
    request: object
    session: UserSession
    today: date
    terms: dict = field(default_factory=dict)  # the finance part's commission terms (``TERMS``)
    fx: dict = field(default_factory=dict)  # the finance part's made-up exchange rate (``FX``)
    made: dict = field(default_factory=dict)  # area -> rows created this run
    skipped: list = field(default_factory=list)  # rows with a seed key that the seed did not make: left alone

    def mine(self, model, what: str, key: dict, marked):
        """The seed's own row with this natural key, None when there is none, or ``FOREIGN`` (reported, left alone)
        when a row has the key but not the mark (``marked(row)`` is false)."""
        row = model._base_manager.filter(**key).first()  # guard: unscoped-ok: the seed's own key, checked for its mark
        if row is None or marked(row):
            return row
        self.skipped.append(f"{what} ({', '.join(str(value) for value in key.values())})")
        return FOREIGN

    def prove(self, purpose: str) -> None:
        """A step-up proof for ``purpose`` on the seed's own session, spent by the next service that asks for it."""
        if purpose not in accounts.STEP_UP_PURPOSES:
            raise ValueError(f"unknown step-up purpose {purpose!r}")
        # guard: unscoped-ok: the seed's own session row (development only, refused otherwise)
        UserSession.objects.filter(pk=self.session.pk, revoked_at__isnull=True).update(
            step_up_at=timezone.now(), step_up_purpose=purpose
        )

    def count(self, area: str, number: int = 1) -> None:
        if number:
            self.made[area] = self.made.get(area, 0) + number


def open_context(owner: StaffUser) -> Context:
    request = RequestFactory().post("/", REMOTE_ADDR="127.0.0.1", HTTP_USER_AGENT=USER_AGENT)
    request.server_request_id = request.request_id = f"{REQUEST_PREFIX}{uuid.uuid4().hex}"
    session = accounts.create_session(owner, request, UserSession.Stage.FULL, mfa_at=timezone.now())
    request.user = owner
    return Context(owner, request, session, timezone.localdate(), TERMS, FX)


def close_context(context: Context) -> None:
    accounts.revoke(context.session, "demo_seed_done")


# Made-up commission terms of the demo's contracts, handed to the finance part: finance's own code holds no rate
# (design/finance.md §3.3, a static guard), so they live here, with the rest of the demo's made-up data.
_BANDS = [
    {"from_students": 1, "rate_bp": 600},
    {"from_students": 150, "rate_bp": 450},
    {"from_students": 600, "rate_bp": 300},
]
_BASE = {"base": "paid_orders", "currency": "EGP"}
TERMS = {
    "first": {"model": "student_band", "bands": _BANDS, **_BASE},
    "later": {"model": "student_band", "bands": [{"from_students": 1, "rate_bp": 550}, *_BANDS[1:]], **_BASE},
    "percent": {"model": "percent", "rate_bp": 800, **_BASE},
    "flat": {"model": "flat", "minimum_minor": 60_000, **_BASE},
}

# The demo's made-up exchange rate (the servers cost EUR, the contracts are in EGP), entered for each closed month of
# the dashboard but one, so it shows converted margins and, that month, "no rate". A string: never a float.
FX = {"from_currency": "EUR", "to_currency": "EGP", "rate": "50"}


# --- clients and servers ---------------------------------------------------------------------------------------------

CLIENTS = (
    # number, stage, archived at the end
    ("01", Client.Stage.LIVE, False),
    ("02", Client.Stage.LIVE, False),
    ("03", Client.Stage.UAT, False),
    ("04", Client.Stage.UAT, False),
    ("05", Client.Stage.LIVE, True),
)
SERVERS = (
    # number, client number (None: unassigned), plan, two costs (the second is the current one; None: no cost)
    ("01", "01", "VPS M", (Decimal("18.50"), Decimal("21.00"))),
    ("02", "02", "VPS L", (Decimal("32.00"), Decimal("29.90"))),
    ("03", "03", "VPS S", (Decimal("9.90"), Decimal("11.40"))),
    ("04", "04", "VPS S", (Decimal("9.90"), Decimal("9.90"))),
    ("05", None, "VPS M", (Decimal("18.50"), Decimal("16.00"))),
    ("06", None, "VPS XL", None),
    ("07", "04", "VPS S", None),  # PREPARE: planned, with an address, for "Prepare server" (GAP 4)
)


# Sample Client 01's support WhatsApp group link: made up (22 letters and digits; no such group). It goes into the
# features files the signer signs for that client (``support_whatsapp_url``), so the demo shows "Support link:
# included" on one client and "not included" on the others. Set when the seed creates the client, never on a row it
# did not make.
SUPPORT_LINK_CLIENT = "01"
SUPPORT_LINK = "https://chat.whatsapp.com/SampleDemoInvite000001"


def client_slug(number: str) -> str:
    return f"sample-client-{number}"


def _clients(context: Context) -> dict[str, Client]:
    found = {}
    for number, stage, _archived in CLIENTS:
        slug = client_slug(number)
        client = context.mine(Client, "client", {"slug": slug}, lambda row: row.notes == MARK)
        if client is None:
            client = context.mine(Client, "client", {"domain": f"{slug}.example.test"}, lambda row: False)
        if client is FOREIGN:
            continue
        if client is None:
            client = fleet.create_client(
                context.actor,
                data={
                    "name": f"Sample Client {number}",
                    "slug": slug,
                    "kind": Client.Kind.CUSTOMER,
                    "stage": stage,
                    "domain": f"{slug}.example.test",
                    "notes": MARK,
                    **({"support_whatsapp_url": SUPPORT_LINK} if number in (SUPPORT_LINK_CLIENT,) else {}),
                },
                request=context.request,
            )
            context.count("clients")
        # guard: unscoped-ok: the seed's own row, by its key
        if not ClientContact.objects.filter(client=client).exists() and client.status == Client.Status.ACTIVE:
            client.refresh_from_db()
            fleet.add_contact(
                context.actor,
                client,
                data={
                    "name": f"Sample Contact {number}",
                    "email": f"contact{number}@example.test",
                    "phone": f"+20 100 000 0{100 + int(number)}",
                    "role_label": "Operations",
                },
                version=client.version,
                request=context.request,
            )
            context.count("contacts")
        found[number] = client
    return found


# The day each live demo client went live, in days before the seed first ran: reports count a client from that day on.
# The clients in UAT and the internal one have none, so the demo also shows a client that no total counts.
LIVE_FOR = {
    f"{demo.PREFIX}northwind": 330,
    f"{demo.PREFIX}bluebird": 210,
    f"{demo.PREFIX}orchid": 120,
    f"{demo.PREFIX}foxglove": 60,
    client_slug("01"): 150,
    client_slug("02"): 90,
    client_slug("05"): 270,
}


def _go_live(context: Context) -> None:
    """Gives the seed's own live clients their day, once. Written here and not by the go-live service, which needs a
    signed-off UAT, backups and a step-up: these are made-up rows of a development panel (tests/guards,
    ``_LIVE_SEEDS``). A day already set is kept."""
    # guard: unscoped-ok: the seed's own rows, by their marks
    clients = Client.objects.filter(
        notes__in=[MARK, demo.MARK], slug__in=LIVE_FOR, stage=Client.Stage.LIVE, went_live_at__isnull=True
    )
    for client in clients:
        client.went_live_at = timezone.now() - timedelta(days=LIVE_FOR[client.slug])
        client.save(update_fields=["went_live_at", "updated_at"])
        context.count("go-live days")


def _archive(context: Context, clients: dict[str, Client]) -> None:
    for number, _stage, archived in CLIENTS:
        if number not in clients:
            continue
        client = Client.objects.get(pk=clients[number].pk)  # guard: unscoped-ok: the seed's own row
        if archived and client.status != Client.Status.ARCHIVED:
            fleet.archive_client(context.actor, client, version=client.version, request=context.request)
            context.count("clients archived")


def _servers(context: Context, clients: dict[str, Client]) -> dict[str, Server]:
    found = {}
    for number, owner, plan, costs in SERVERS:
        label = f"sample-srv-{number}"
        server = context.mine(Server, "server", {"label": label}, lambda row: row.notes == MARK)
        if server is FOREIGN or (owner is not None and owner not in clients):
            continue
        if server is None:
            data = {
                "label": label,
                "provider": "Sample Cloud",
                "region": "Frankfurt",
                "plan": plan,
                "os": "Ubuntu 24.04 LTS",
                "vcpu": {"VPS S": 2, "VPS M": 4, "VPS L": 6, "VPS XL": 8}[plan],
                "ram_mb": {"VPS S": 4096, "VPS M": 8192, "VPS L": 16384, "VPS XL": 32768}[plan],
                "disk_gb": {"VPS S": 80, "VPS M": 160, "VPS L": 320, "VPS XL": 640}[plan],
                "notes": MARK,
            }
            if owner is not None:
                data["client"] = clients[owner].pk
            server = fleet.create_server(context.actor, data=data, request=context.request)
            context.count("servers")
            for amount in costs or ():  # two changes: the server's cost history has an earlier and a current row
                server.refresh_from_db()
                fleet.set_cost(
                    context.actor,
                    server,
                    changes={"cost_amount": amount, "cost_currency": "EUR", "cost_period": Server.CostPeriod.MONTH},
                    version=server.version,
                    request=context.request,
                )
        found[number] = server
    return found


# GAP 4 (docs/design/prepare-server.md): one planned server of a client with an address and no host key yet, so the
# Servers sheet offers "Prepare server" to an Owner. The address is from a documentation range: nothing is contacted.
# The seed makes no SSH key (keys are made only by the ``ssh_key`` host command, with SSH_KEK), so the dialog opens on
# its first step: the provisioning key to make and add.
PREPARE = ("07", "192.0.2.77")  # server, address


def _prepare(context: Context, servers: dict) -> None:
    server_no, address = PREPARE
    server = servers.get(server_no)
    if server is None:
        return
    server = Server.objects.get(pk=server.pk)  # guard: unscoped-ok: the seed's own row
    if server.notes != MARK or server.address or server.status != Server.Status.PLANNED or server.archived_at:
        return  # someone set it already (or the row is not the seed's): left as it is
    context.prove(fleet.HOST_KEY_PURPOSE)
    fleet.set_host_key(
        context.actor, server, changes={"address": address}, version=server.version, request=context.request
    )
    context.count("servers to prepare")


# --- releases, packages and deployments ------------------------------------------------------------------------------

RELEASES = ("v1.6.0", "v1.7.0", "v1.8.0", demo.VERSION, "v1.9.0", "v2.0.0-rc.1")
WITHDRAWN = "v1.7.0"
PINNED = ("02", demo.VERSION)


def _sha(text: str) -> str:
    return hashlib.sha1(f"sample-platform {text}".encode(), usedforsecurity=False).hexdigest()


# A FAKE release signature, clearly marked: the armor of an SSH signature around a text that says what it is. It
# verifies nothing (releases.release_signature refuses it; a server would too).
FAKE_SIGNATURE_TEXT = b"seed_panel_demo: FAKE release.json.sig of made-up data. It verifies nothing.\n"


def _fake_signature() -> bytes:
    encoded = base64.b64encode(FAKE_SIGNATURE_TEXT).decode("ascii")
    lines = [encoded[i : i + 70] for i in range(0, len(encoded), 70)]
    return ("-----BEGIN SSH SIGNATURE-----\n" + "\n".join(lines) + "\n-----END SSH SIGNATURE-----\n").encode()


def _digest(name: str) -> str:
    return "sha256:" + hashlib.sha256(f"seed_panel_demo image {name}".encode()).hexdigest()


def _image(app: str, repository: str, tag: str) -> dict:
    digest = _digest(f"{repository}:{tag}")
    image = f"ghcr.io/demo-seed-invalid/{repository}"
    return {"app": app, "image": image, "tags": [tag], "digest": digest, "ref": f"{image}@{digest}"}


def _release_json(tag: str, clients: dict[str, Client]) -> bytes:
    """A made-up stable schema 1 release.json for ``tag``, laid out as the platform writes it, marked."""
    data = {
        "schema": 1,
        "version": tag,
        "stable": True,
        "git_sha": _sha(tag),
        "demo_seed": MARK,
        "images": {
            "backend": _image("backend", "edtech-backend", tag),
            "clients": {
                slug: {app: _image(app, f"edtech-{app}-{slug}", tag) for app in ("frontend", "dashboard")}
                for slug in sorted(client.slug for client in clients.values())
            },
        },
        "skipped_clients": [],
        "changelog_markdown": f"## {tag}\n\nMade-up notes of the local demo.\n",
    }
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode()


def _release_pair(release: Release, clients: dict[str, Client]) -> None:
    """The made-up pair of one of the seed's own stable releases, when it has none (module docstring)."""
    if release.prerelease or release.release_json is not None:
        return
    body = _release_json(release.tag, clients)
    # guard: unscoped-ok: development data only, on the seed's own release (module docstring)
    Release.objects.filter(pk=release.pk, release_json__isnull=True).update(
        release_json=body,
        release_json_sig=_fake_signature(),
        release_json_sha256=hashlib.sha256(body).hexdigest(),
        release_signature=SignatureState.UNVERIFIED,
    )


def _releases(context: Context, clients: dict[str, Client]) -> dict[str, Release]:
    """Written directly (module docstring), as a poll would record them; the withdrawal and the pin by the services."""
    start = datetime(2026, 6, 2, 9, 0, tzinfo=UTC)
    found = {}
    for index, tag in enumerate(RELEASES):
        release = context.mine(Release, "release", {"tag": tag}, lambda row: row.html_url.startswith(RELEASE_URL))
        if release is FOREIGN:
            continue
        if release is None:
            # guard: unscoped-ok: development data only (module docstring)
            release = Release.objects.create(
                tag=tag,
                commit_sha=_sha(tag),
                published_at=start + timedelta(days=28 * index),
                prerelease="-" in tag,
                html_url=RELEASE_URL + tag,
            )
            context.count("releases")
        _release_pair(release, clients)
        found[tag] = release
    withdrawn = found.get(WITHDRAWN)
    if withdrawn is not None and not withdrawn.withdrawn:
        releases.withdraw(context.actor, withdrawn, version=withdrawn.version, request=context.request)
    if PINNED[0] not in clients or PINNED[1] not in found:
        return found
    client = Client.objects.get(pk=clients[PINNED[0]].pk)  # guard: unscoped-ok: the seed's own row
    if client.pinned_release_id is None:
        fleet.set_pin(
            context.actor, client, release_id=found[PINNED[1]].pk, version=client.version, request=context.request
        )
    return found


PACKAGES = (
    ("Sample Starter", "Exams and reports for a small start.", ["exams", "reports"]),
    (
        "Sample Standard",
        "What most clients run.",
        ["interactive_questions", "exams", "online_sales", "student_tracking", "reports"],
    ),
    ("Sample Complete", "Every feature except the paid extras.", None),
    ("Sample Legacy", "An older offer, archived.", ["exams"]),
)
CHOICES = {"01": "Sample Standard", "02": "Sample Complete", "03": "Sample Starter", "04": "Sample Standard"}


def _packages(context: Context, clients: dict[str, Client]) -> None:
    every = [feature.key for feature in features.catalog.included()]
    for name, description, keys in PACKAGES:
        package = context.mine(Package, "package", {"name__iexact": name}, lambda row: row.description.endswith(MARK))
        if package is FOREIGN:
            continue
        if package is None:
            context.prove(features.PURPOSE)
            package = features.create_package(
                context.actor, name=name, description=f"{description} {MARK}", features=keys or every,
                request=context.request,
            )  # fmt: skip
            context.count("packages")
        if name == "Sample Legacy" and package.archived_at is None:
            context.prove(features.PURPOSE)
            features.archive_package(context.actor, package, version=package.version, request=context.request)
    for number, name in CHOICES.items():
        client = clients.get(number)
        # guard: unscoped-ok: the seed's own package, by its key and mark
        package = Package.objects.filter(name=name, description__endswith=MARK).first()
        if client is None or package is None:
            continue
        if ChosenPackage.objects.filter(client=client).exists():  # guard: unscoped-ok: the seed's own client's
            continue
        context.prove(features.PURPOSE)
        features.choose(
            context.actor, client, package_id=package.pk, reason="Chosen for the local demo.", version=0,
            request=context.request,
        )  # fmt: skip
        context.count("client packages")


DEPLOYMENTS = (
    # client, server, release, state, kind, from version, minutes ago
    ("01", "01", "v1.8.0", Deployment.State.VERIFIED, Deployment.Kind.FIRST, "", 60 * 24 * 40),
    ("02", "02", "v1.8.0", Deployment.State.VERIFIED, Deployment.Kind.FIRST, "", 60 * 24 * 38),
    ("02", "02", demo.VERSION, Deployment.State.VERIFIED, Deployment.Kind.UPDATE, "v1.8.0", 60 * 24 * 9),
    ("01", "01", demo.VERSION, Deployment.State.FAILED_NOTHING_CHANGED, Deployment.Kind.UPDATE, "v1.8.0", 60 * 24 * 6),
    ("03", "03", "v1.9.0", Deployment.State.DRY_RUN_FAILED, Deployment.Kind.FIRST, "", 60 * 24 * 3),
    ("04", "04", "v1.9.0", Deployment.State.CANCELLED, Deployment.Kind.FIRST, "", 60 * 26),
    ("03", "03", "v1.9.0", Deployment.State.EXPIRED, Deployment.Kind.FIRST, "", 60 * 5),
)
DONE_STEPS = ("preflight", "pull", "backup", "migrate", "switch", "verify")


# The engine's own dry-run codes (deployments.exitmap): a passed dry-run, and deploy.sh's failed preflight (exit 4)
DRY_RUN_OK, DRY_RUN_FAILED = "dry_run_ok", "preflight"


def _deployments(context: Context, clients: dict, servers: dict, found: dict[str, Release]) -> None:
    """Finished deployments, written directly (see the module docstring): a job each, done, with its steps."""
    now = timezone.now()
    for index, (client_no, server_no, tag, state, kind, from_version, minutes) in enumerate(DEPLOYMENTS, start=1):
        reason = f"Sample deployment {index:02d}: {tag}. {MARK}"
        if DeployJob.objects.filter(reason=reason).exists():  # guard: unscoped-ok: the seed's own row, by its mark
            continue
        at = now - timedelta(minutes=minutes)
        client, server, release = clients.get(client_no), servers.get(server_no), found.get(tag)
        if client is None or server is None or release is None:
            continue
        # guard: unscoped-ok: development data only (module docstring); a real job comes through the service
        job = DeployJob.objects.create(
            client=client, release=release, requested_by=context.actor, reason=reason, state=DeployJob.State.DONE
        )
        ran = state not in (Deployment.State.DRY_RUN_FAILED, Deployment.State.CANCELLED, Deployment.State.EXPIRED)
        # guard: unscoped-ok: development data only, as above
        row = Deployment.objects.create(
            job=job,
            client=client,
            server=server,
            release=release,
            kind=kind,
            stage=client.stage,
            state=state,
            approval_rule=Deployment.ApprovalRule.NOT_REQUIRED,
            confirmed_by=context.actor if ran else None,
            confirmed_at=at + timedelta(minutes=4) if ran else None,
            from_version=from_version,
            expected_version=tag if ran else "",
            dry_run_at=at + timedelta(minutes=2),
            dry_run_result=DRY_RUN_OK if state != Deployment.State.DRY_RUN_FAILED else DRY_RUN_FAILED,
            exit_status=(0 if state == Deployment.State.VERIFIED else 3) if ran else None,
            result=state if ran else "",
            running_version=tag if state == Deployment.State.VERIFIED else from_version,
            refusal="" if ran or state != Deployment.State.DRY_RUN_FAILED else DRY_RUN_FAILED,
            started_at=at + timedelta(minutes=5) if ran else None,
            finished_at=at + timedelta(minutes=12) if ran else None,
            settled_at=at + timedelta(minutes=12 if ran else 31),
        )
        steps = [(DeploymentStep.Phase.DRY_RUN, "preflight", "ok" if ran else "failed")]
        if ran:
            failed = state != Deployment.State.VERIFIED
            steps += [(DeploymentStep.Phase.RUN, name, "ok") for name in DONE_STEPS[: 3 if failed else None]]
            if failed:
                steps.append((DeploymentStep.Phase.RUN, "migrate", "failed"))
        for seq, (phase, name, status) in enumerate(steps, start=1):
            # guard: unscoped-ok: development data only, as above
            DeploymentStep.objects.create(
                deployment=row,
                phase=phase,
                seq=seq,
                step=name,
                status=status,
                exit_status=0 if status == "ok" else 1,
                duration_ms=1200 * seq,
            )
        context.count("deployments")
    # guard: unscoped-ok: the seed's own deployments, by their job's mark: the codes an earlier seed wrote by mistake
    own = Deployment.objects.filter(job__reason__endswith=MARK)
    own.filter(dry_run_result="ok").update(dry_run_result=DRY_RUN_OK)
    own.filter(dry_run_result="disk_low").update(dry_run_result=DRY_RUN_FAILED)
    own.filter(refusal="disk_low").update(refusal=DRY_RUN_FAILED)


# What runs on the seed's servers after their verified deployments (PR F7b: the client finance page's Servers and
# Releases tabs, and the fleet pages' version), recorded through the fleet service as a person records it.
INSTALLED = (("01", "v1.8.0"), ("02", demo.VERSION))  # server, release


def _installed(context: Context, servers: dict, found: dict[str, Release]) -> None:
    for server_no, tag in INSTALLED:
        server, release = servers.get(server_no), found.get(tag)
        if server is None or release is None:
            continue
        server = Server.objects.get(pk=server.pk)  # guard: unscoped-ok: the seed's own row
        if server.notes != MARK or server.installed_release_id is not None or server.archived_at is not None:
            continue  # someone recorded one already (or the row is not the seed's): left as it is
        fleet.set_installed(
            context.actor, server, release_id=release.pk, version=server.version, request=context.request
        )
        context.count("installed releases")


def _acknowledge(context: Context) -> None:
    """One open alert of a status-demo server acknowledged, so the alerts page shows both states."""
    # guard: unscoped-ok: the status demo's own servers, by their mark
    demo_servers = list(Server.objects.filter(notes=demo.MARK).values_list("pk", flat=True))
    # guard: unscoped-ok: the status demo's own alerts (development data)
    open_alerts = Alert.objects.filter(resolved_at__isnull=True, subject_id__in=demo_servers)
    alert = open_alerts.filter(acknowledged_at__isnull=True).order_by("opened_at", "id").first()
    if alert is not None and not open_alerts.exclude(acknowledged_at=None).exists():
        alerts.acknowledge(context.actor, alert, version=alert.version, request=context.request)


# A server without the monitoring agent (GAP 9): the seed's servers have no health row, so moved into service, this one
# shows the deploy dialog's warning (``backup_unverified_no_agent``) on its uat client, with this release to offer.
NO_AGENT = ("03", "03", "v1.9.0")  # client, server, release
DIGEST = "sha256:" + "0" * 63 + "1"  # a made-up digest, never pulled


def _no_agent(context: Context, clients: dict, servers: dict, found: dict[str, Release]) -> None:
    client_no, server_no, tag = NO_AGENT
    client, server, release = clients.get(client_no), servers.get(server_no), found.get(tag)
    if client is None or server is None or release is None:
        return
    server = Server.objects.get(pk=server.pk)  # guard: unscoped-ok: the seed's own row
    if server.status == Server.Status.PLANNED and server.archived_at is None:
        fleet.update_server(
            context.actor, server, changes={"status": Server.Status.PROVISIONED}, version=server.version,
            request=context.request,
        )  # fmt: skip
        context.count("servers in service")
    images = [("backend", None, "edtech/edtech-backend")] + [
        (app, client, f"edtech/edtech-{app}-{client.slug}") for app in ("frontend", "dashboard")
    ]
    for app, owner, repository in images:
        # guard: unscoped-ok: development data only (module docstring), on the seed's own release
        _, made = ReleaseImage.objects.get_or_create(
            release=release, repository=repository, defaults={"app": app, "client": owner, "digest": DIGEST}
        )
        context.count("release images", int(made))
    if release.mirror_state != MirrorState.MIRRORED:
        # guard: unscoped-ok: development data only, the seed's own release
        Release.objects.filter(pk=release.pk).update(mirror_state=MirrorState.MIRRORED, mirrored_at=timezone.now())


# One client part way through its move from the owner's Mac key to the panel's key (GAP 7): the rotation was sent with
# its paired file and the server's answer was lost, so the Features file tab shows the move "Being delivered". Made up:
# both fingerprints are digests of a phrase (no key exists for either), the signature is a marked FAKE.
MAC_ROTATION = ("04", "04")  # client, server
FAKE_ROTATION_SIGNATURE = b"seed_panel_demo: FAKE signature of a made-up rotation. It verifies nothing."
MAC_ROTATION_REASON = f"Deploy day: move to the panel's key. {MARK}"


def _made_up_fingerprint(phrase: str) -> str:
    return "sha256:" + hashlib.sha256(phrase.encode()).hexdigest()


def _envelope(fmt: str, payload: dict, signature: bytes) -> bytes:
    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    return (json.dumps({"format": fmt, "payload": b64(body), "signature": b64(signature)}, indent=2) + "\n").encode()


def _mac_rotation(context: Context, clients: dict, servers: dict) -> None:
    client_no, server_no = MAC_ROTATION
    client, server = clients.get(client_no), servers.get(server_no)
    if client is None or server is None:
        return
    # guard: unscoped-ok: the seed's own request, by its mark
    if SigningRequest.objects.filter(client=client, kind=SigningRequest.Kind.MAC_ROTATION).exists():
        return  # the seed's (a second run) or someone's: left as it is
    now = timezone.now().replace(microsecond=0)
    issued = now - timedelta(hours=3)
    old, new = _made_up_fingerprint("seed_panel_demo mac"), _made_up_fingerprint("seed_panel_demo panel")
    every = [feature.key for feature in features.catalog.included()]
    rotation = _envelope(
        "edtech-features-rotation/1",
        {"client": client.slug, "old_fingerprint": old, "new_fingerprint": new, "issued_at": int(issued.timestamp()),
         "not_before": int(issued.timestamp()), "expires_at": int((issued + timedelta(days=7)).timestamp())},
        FAKE_ROTATION_SIGNATURE,
    )  # fmt: skip
    version = int((now - timedelta(hours=1)).timestamp())
    paired = _envelope(
        "edtech-features/1",
        {"client": client.slug, "version": version, "issued_at": version, "expires_at": version + 30 * 86400,
         "enabled": every},
        FAKE_ROTATION_SIGNATURE,
    )  # fmt: skip
    # guard: unscoped-ok: development data only (module docstring): a decided request, never picked up by the signer
    request = SigningRequest.objects.create(
        client=client, kind=SigningRequest.Kind.MAC_ROTATION, features=every, reason=MAC_ROTATION_REASON,
        requested_by=context.actor, state=SigningRequest.State.SIGNED, risky=True,
        hold_started_at=now - timedelta(hours=2), decided_at=now - timedelta(hours=1),
    )  # fmt: skip
    # guard: unscoped-ok: development data only, on the seed's own request
    move = MacRotation.objects.create(
        client=client, request=request, uploaded_by=context.actor, old_fingerprint=old, new_fingerprint=new,
        issued_at=issued, not_before=issued, expires_at=issued + timedelta(days=7), content=rotation,
        sha256=hashlib.sha256(rotation).hexdigest(), state=MacRotation.State.DELIVERED,
    )  # fmt: skip
    # guard: unscoped-ok: development data only, on the seed's own request
    file = FeatureFile.objects.create(
        client=client, version=version, issued_at=datetime.fromtimestamp(version, UTC),
        expires_at=datetime.fromtimestamp(version + 30 * 86400, UTC), enabled=every, request=request, content=paired,
        sha256=hashlib.sha256(paired).hexdigest(), state=FeatureFile.State.DELIVERED, signer_fingerprint=new,
    )  # fmt: skip
    # guard: unscoped-ok: development data only: a finished delivery (its answer lost), never picked up by a worker
    FeatureDelivery.objects.create(
        file=file, client=client, server=server, mac_rotation=move, trigger=FeatureDelivery.Trigger.HOLD_RELEASE,
        state=FeatureDelivery.State.UNKNOWN, result="lost", lost=True, started_at=now - timedelta(minutes=50),
        finished_at=now - timedelta(minutes=47),
    )  # fmt: skip
    context.count("Mac key moves")


# GAP 15 (deployments.endpoints): the server in service (``NO_AGENT``'s) read once and found pointing at another
# panel, so its sheet shows "This server does not point at this panel". Only when the server is the seed's and has no
# panel-endpoints job yet. Made-up values under a reserved name; nothing is contacted.
ENDPOINTS = ("03", "registry.old-panel.example.test/edtech", "https://hooks.old-panel.example.test")


def _endpoints(context: Context, servers: dict) -> None:
    server_no, registry, hooks = ENDPOINTS
    server = servers.get(server_no)
    if server is None:
        return
    server = Server.objects.get(pk=server.pk)  # guard: unscoped-ok: the seed's own row
    if server.notes != MARK or server.client_id is None or server.archived_at is not None:
        return
    # guard: unscoped-ok: development data only (module docstring), on the seed's own server
    if EndpointsJob.objects.filter(server=server).exists():
        return  # read already (by the seed or a person): left as it is
    now = timezone.now()
    EndpointsJob.objects.create(  # guard: unscoped-ok: development data only, the seed's own server
        server=server,
        client_id=server.client_id,
        action=EndpointsJob.Action.SHOW,
        requested_by=context.actor,
        state=EndpointsJob.State.DONE,
        finished_at=now,
        exit_status=0,
        result_known=True,
        result_status="ok",
        result_exit_code=0,
        result_registry_host=registry,
        result_hooks_base_url=hooks,
        result_report_url=f"{hooks}/hooks/report/",
        result_monthly_url=f"{hooks}/hooks/monthly/",
        result_retagged=0,
        result_untagged=0,
        result_agent="not_run",
    )
    context.count("panel endpoints read")


def _rebuild(context: Context, clients: dict, found: dict[str, Release]) -> None:
    """GAP 8b: one PENDING rebuild of client 03's images on the release mirrored for it (``_no_agent``), so the
    release page shows the Owner's Accept action. The mirror job records a rebuild (it needs GitHub and the registry):
    written directly, on the seed's own release and client only, with a made-up rebuilt release.json (marked) and the
    seed's FAKE signature, which verifies nothing, so accepting it in the demo is refused (``not_verified``). Only when
    that release has its seeded pair and no rebuild of the client yet."""
    client_no, _, tag = NO_AGENT
    client, release = clients.get(client_no), found.get(tag)
    if client is None or release is None:
        return
    release = Release.objects.get(pk=release.pk)  # guard: unscoped-ok: the seed's own release
    if release.release_json is None or release.mirror_state != MirrorState.MIRRORED:
        return
    # guard: unscoped-ok: development data only (module docstring), the seed's own release and client
    if ReleaseRebuild.objects.filter(release=release, client=client).exists():
        return
    # guard: unscoped-ok: the image rows ``_no_agent`` wrote on the seed's own release
    recorded = dict(ReleaseImage.objects.filter(release=release, client=client).values_list("app", "digest"))
    if set(recorded) != {"frontend", "dashboard"}:
        return
    data = json.loads(bytes(release.release_json))
    entry = data.get("images", {}).get("clients", {}).get(client.slug)
    if not isinstance(entry, dict):
        return
    new = {}
    for app in ("frontend", "dashboard"):
        image = _image(app, f"edtech-{app}-{client.slug}", f"{tag}-rebuilt")
        entry[app], new[app] = image, image["digest"]
    body = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode()
    # guard: unscoped-ok: development data only (module docstring), the seed's own release and client
    ReleaseRebuild.objects.create(
        release=release,
        client=client,
        slug=client.slug,
        number=1,
        tag=rebuild_tag(release.tag, 1),
        old_frontend_digest=recorded["frontend"],
        old_dashboard_digest=recorded["dashboard"],
        new_frontend_digest=new["frontend"],
        new_dashboard_digest=new["dashboard"],
        base_sha256=release.release_json_sha256,
        release_json_sha256=hashlib.sha256(body).hexdigest(),
        release_json=body,
        release_json_sig=_fake_signature(),
    )
    context.count("client rebuilds")


# --- the whole seed --------------------------------------------------------------------------------------------------


def seed(stdout=None) -> Context:
    """Every area, in order. Raises ``NoOwner`` or ``demo.Unmarked`` before writing anything."""
    owner = find_owner()
    names = demo.unmarked()
    if names:
        raise demo.Unmarked(names)
    context = open_context(owner)
    try:
        with transaction.atomic(), audit.batch():  # each part whole or not at all (its events last)
            call_command(PARTS[0], context=context, stdout=stdout)  # roles and staff first: the CRM assigns to them
        demo.seed()  # the status pages and the business numbers (``seed_status_demo``'s own rows)
        clients = _clients(context)
        _go_live(context)
        servers = _servers(context, clients)
        _prepare(context, servers)
        found = _releases(context, clients)
        _packages(context, clients)
        _deployments(context, clients, servers, found)
        _installed(context, servers, found)
        _no_agent(context, clients, servers, found)
        _mac_rotation(context, clients, servers)
        _endpoints(context, servers)
        _rebuild(context, clients, found)
        _acknowledge(context)
        with transaction.atomic(), audit.batch():
            call_command(PARTS[1], context=context, stdout=stdout)
        with transaction.atomic(), audit.batch():
            call_command(PARTS[2], context=context, stdout=stdout)
        with transaction.atomic(), audit.batch():
            call_command(PARTS[3], context=context, stdout=stdout)
        with transaction.atomic(), audit.batch():
            call_command(PARTS[4], context=context, stdout=stdout)
        _archive(context, clients)
    finally:
        close_context(context)
    return context
