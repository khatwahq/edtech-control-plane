"""Feature packages, the package a client is meant to have (design/phase-3.md §3.4), and the features signer's rows
(decision 36, design/signer.md): the signing keys, signing requests, signed files, holds and the signer's outbox.

``Package``: a named set of catalog keys. Never deleted: archived, so what a client was meant to have stays
explainable. ``version`` starts at 1 and goes up by one on every change (an edit, an archive, a restore); every write
names the version it was made on (409 ``stale_version`` otherwise).

``ChosenPackage``: the package (and the version of it) a client is **meant** to have, or a custom set. It is **not**
the set installed on any server: nothing signs or delivers it yet (PRs 3d and 3h). ``features`` is a copy of the keys
chosen at that moment, so a later edit of the package shows the client as being on an older version instead of
changing what was chosen. A client has at most one row; the first choice is made on version 0 (no row yet).

``SigningKey``, ``SigningRequest``, ``FeatureFile``, ``RotationFile``, ``MacRotation``, ``FeaturesHold`` and
``SignEvent``: the signer
(design/signer.md).
``SigningKey`` is the one model of this app the credential guard allows by name: its private part is stored only
encrypted with ``SIGN_KEK`` (``features.signer``, the only module that reads ``SIGN_KEK``).

Field names avoid ``key``/``keys``: the credential-name guard reads them as secrets (tests/guards).
"""

from __future__ import annotations

import base64
import binascii
import json

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet
from fleet.models import DELIVERY_STATUSES, Client

from . import catalog

PERMISSION = "features.manage"
SIGN = "features.sign"  # decision 36 (S1): turn a client's chosen set into a signed file
SUSPEND = "clients.suspend"  # design/phase-3.md §4 (PR 3i): a suspend or un-suspend request
# the step-up purpose of a second Owner's early approval of a held suspend (owner, 17 Dec): its own, so a proof taken
# to suspend or to cancel never approves
APPROVE_PURPOSE = "features.suspend_approve"
READERS = (PERMISSION, SIGN)  # who may read requests and files (with a client reader)


def hold_minutes(kind: str) -> int:
    """How long the signer holds a risky request of this kind (design/signer.md §5): a suspend
    ``FEATURES_SUSPEND_HOLD_MINUTES`` (15; owner, 17 Dec), every other held kind (a removal, a rotation, a Mac
    rotation) ``FEATURES_HOLD_MINUTES`` (60). An un-suspend is never held (``features.signer``), so it has no length
    of its own. The signer times holds with it, and web shows their end with it."""
    if kind in ("suspend",):
        return int(settings.FEATURES_SUSPEND_HOLD_MINUTES)
    return int(settings.FEATURES_HOLD_MINUTES)


class PackageQuerySet(ScopedQuerySet):
    scope_permissions = frozenset({PERMISSION})


class ChosenPackageQuerySet(ScopedQuerySet):
    # features.sign reads the chosen set it is asked to sign (and its version, which the request names)
    scope_permissions = frozenset({PERMISSION, SIGN})


class Package(BaseModel):
    name = models.CharField(max_length=100, unique=True)
    description = models.CharField(max_length=500, blank=True, default="")
    # Catalog keys, in catalog order (features.catalog); checked by the service on every write.
    features = models.JSONField(default=list)
    archived_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    objects = ScopedManager.from_queryset(PackageQuerySet)()

    class Meta:
        ordering = ["name", "id"]

    def __str__(self) -> str:
        return self.name


class ChosenPackage(BaseModel):
    """What a client is meant to have. Not delivered: signing and delivery come in PRs 3d and 3h."""

    client = models.OneToOneField(Client, on_delete=models.PROTECT, related_name="+")
    package = models.ForeignKey(Package, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    # The package's version when it was chosen (or last re-applied); null for a custom set.
    package_version = models.PositiveIntegerField(null=True, blank=True)
    features = models.JSONField(default=list)  # the chosen keys, copied at that moment
    reason = models.CharField(max_length=500)  # the written reason of the last choice (§3.3); never audited as text
    chosen_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    chosen_at = models.DateTimeField()
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(ChosenPackageQuerySet)()

    class Meta:
        ordering = ["client_id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(package__isnull=True, package_version__isnull=True)
                | Q(package__isnull=False, package_version__isnull=False),
                name="features_chosen_package_version_with_package",
            ),
        ]


# --- the signer (decision 36, design/signer.md) -----------------------------------------------------------------------


class SignerQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(READERS)


class SigningKey(BaseModel):
    """The panel's features signing key (design/signer.md §3, §6). ``private_ciphertext`` is the raw 32-byte Ed25519
    private key encrypted with AES-256-GCM under ``SIGN_KEK`` (12-byte ``private_nonce``; the associated data is this
    row's id and the purpose, ``features.signer.KEY_PURPOSE``). It is written and read only by ``features.signer``, in
    the signer container. ``external`` is a verify-only public key with no private part (the owner's old key, §5,
    §6.4). The signer signs with the one ``active`` key only; it verifies with ``active``, ``next``, ``retired`` and
    ``external`` keys, never with a ``revoked`` one."""

    class State(models.TextChoices):
        ACTIVE = "active"
        NEXT = "next"
        RETIRED = "retired"
        REVOKED = "revoked"
        EXTERNAL = "external"

    state = models.CharField(max_length=8, choices=State.choices)
    public_key = models.CharField(max_length=43, unique=True)  # 32 raw bytes, base64url without padding: public
    fingerprint = models.CharField(max_length=71, unique=True)  # "sha256:" + hex of the raw public key
    private_nonce = models.BinaryField(max_length=12, null=True, blank=True)
    private_ciphertext = models.BinaryField(max_length=64, null=True, blank=True)
    retired_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(SignerQuerySet)()

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["state"], condition=Q(state="active"), name="features_one_active_key"),
            models.UniqueConstraint(fields=["state"], condition=Q(state="next"), name="features_one_next_key"),
            models.CheckConstraint(
                condition=Q(state="external", private_ciphertext__isnull=True, private_nonce__isnull=True)
                | (~Q(state="external") & Q(private_ciphertext__isnull=False, private_nonce__isnull=False)),
                name="features_key_private_part_unless_external",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.state} {self.fingerprint}"


class SigningRequest(BaseModel):
    """A request to sign a features file for a client (design/signer.md §4). ``web`` writes it (a person's ``sign``,
    after a fresh step-up checked at that moment); the system writes ``renewal``; the host command ``features_key
    rotate`` writes ``rotation`` (P-ROT, design/signer.md §6.2); ``suspend`` and ``unsuspend`` are written by the
    suspension (``features.suspension``, PR 3i), with the client's status, in one transaction. The Celery argument is
    its id only. The signer re-reads it, re-checks everything (``features.signer``) and alone writes
    ``hold_started_at``, ``risky``, the outcome and the file. ``web`` writes only ``cancelled`` (an Owner, with a
    step-up) and a suspend's early approval (a second Owner, with a step-up), which the signer verifies again."""

    class Kind(models.TextChoices):
        SIGN = "sign"
        RENEWAL = "renewal"
        ROTATION = "rotation"
        SUSPEND = "suspend"
        UNSUSPEND = "unsuspend"
        # GAP 7: the paired file of a Mac-signed rotation an Owner uploaded (``MacRotation``): every released module
        # ON, signed by the active key after the hold, delivered with the rotation by ``features rotate``
        MAC_ROTATION = "mac_rotation"

    class State(models.TextChoices):
        PENDING = "pending"  # queued; the signer has not decided yet
        HELD = "held"  # risky: waiting for the signer's own hold to end (design/signer.md §5)
        SIGNED = "signed"
        REFUSED = "refused"
        CANCELLED = "cancelled"

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    features = models.JSONField(default=list)  # the set asked for (catalog keys; a renewal's comes from its base)
    package = models.ForeignKey(Package, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    package_version = models.PositiveIntegerField(null=True, blank=True)
    reason = models.CharField(max_length=500, blank=True)  # the requester's written reason; never audited as text
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # the step-up the request was made with: the session that held it and when it was taken (checked by the signer:
    # fresh at request time, not at signing time, which may be after a hold)
    step_up_session_ref = models.UUIDField(null=True, blank=True)
    step_up_at = models.DateTimeField(null=True, blank=True)
    state = models.CharField(max_length=10, choices=State.choices, default=State.PENDING)
    risky = models.BooleanField(null=True, blank=True)  # decided by the signer
    hold_started_at = models.DateTimeField(null=True, blank=True)  # written by the signer only, from its own clock
    # a MAC of the hold's start under a key derived from SIGN_KEK (features.signer): a start web writes has none
    hold_seal = models.CharField(max_length=64, blank=True)
    # a MAC under SIGN_KEK of the support link the held file would carry, as the Owners were last told (features.signer
    # ._hold_link_seal): a change only sends a notice, it never restarts the hold
    hold_link_seal = models.CharField(max_length=64, blank=True)
    # a rotation's mark from the host command, a MAC under SIGN_KEK (web cannot write a rotation the signer accepts)
    origin_seal = models.CharField(max_length=64, blank=True)
    refusal = models.CharField(max_length=40, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # A suspend's early approval by a second Owner (owner, 17 Dec; ``features.suspension.approve``): who, when, the
    # step-up it was made with (its time), the hold it approves (a copy of ``hold_seal`` when it was given), and the
    # approver's optional note (never audited as text). Written by web; the signer re-checks all of it under its locks
    # before it signs early, and clears it when it does not verify or when the hold starts again.
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    approve_step_up_at = models.DateTimeField(null=True, blank=True)
    approved_hold_seal = models.CharField(max_length=64, blank=True)
    approval_reason = models.CharField(max_length=500, blank=True)

    objects = ScopedManager.from_queryset(SignerQuerySet)()

    class Meta:
        ordering = ["-created_at", "id"]
        indexes = [models.Index(fields=["state", "created_at"], name="features_request_state")]


class FeatureFile(BaseModel):
    """A signed features file (design/phase-3.md §3.5): the exact bytes the platform verifies (``content``: signed,
    not secret), their sha256 and what they say. Written by the signer only, with its ``SignEvent``, in one
    transaction. ``version`` is unique per client and always increases. ``signed`` until it is delivered
    (``deployments.delivery``, PR 3h): ``delivered`` once an installer saw it, ``confirmed`` once every server of the
    client in service confirmed it (older files ``superseded``), ``failed`` when an installer refused it."""

    class State(models.TextChoices):
        SIGNED = "signed"
        DELIVERED = "delivered"
        CONFIRMED = "confirmed"
        SUPERSEDED = "superseded"
        FAILED = "failed"

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    version = models.BigIntegerField()
    issued_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    enabled = models.JSONField(default=list)  # the payload's enabled keys, in the payload's order
    package = models.ForeignKey(Package, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    package_version = models.PositiveIntegerField(null=True, blank=True)
    reason = models.CharField(max_length=500, blank=True)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    request = models.OneToOneField(SigningRequest, on_delete=models.PROTECT, related_name="file")
    content = models.BinaryField(max_length=65536)
    sha256 = models.CharField(max_length=64)
    state = models.CharField(max_length=10, choices=State.choices, default=State.SIGNED)
    signer_fingerprint = models.CharField(max_length=71)  # the fingerprint of the key that signed it

    objects = ScopedManager.from_queryset(SignerQuerySet)()

    class Meta:
        ordering = ["-version", "id"]
        constraints = [models.UniqueConstraint(fields=["client", "version"], name="features_file_version_unique")]

    @property
    def support_link_included(self) -> bool:
        """Whether the signed payload carries the client's support WhatsApp link (``support_whatsapp_url``), read from
        the file's own bytes, for the Features file screen. Only yes or no: the link is a join credential and is never
        shown here. Display only: no signature is checked (the signer checked its own output before keeping it)."""
        try:
            text = json.loads(bytes(self.content).decode("utf-8"))["payload"]
            payload = json.loads(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)).decode("utf-8"))
        except (KeyError, TypeError, ValueError, RecursionError, binascii.Error):
            return False
        return isinstance(payload, dict) and isinstance(payload.get("support_whatsapp_url"), str)


# A feature and the screen flags of the agent's report (``release.ui``) it needs: the whole table. AI speaking has no
# screens while the student's or the staff's new ones are off (``features.screens`` refuses; ``monitoring`` alerts).
SCREEN_NAMES = {"student_v2": "the new student screens", "staff_v2": "the new staff screens"}
NEEDS_SCREENS: dict[str, tuple[str, ...]] = {"ai_speaking": ("student_v2", "staff_v2")}


def held_file(client_id) -> FeatureFile | None:
    """The newest features file a server of the client may hold: one that can still be delivered (the client's newest
    file, signed or delivered, not expired), or one that a server of the client in service took, or may have taken
    (``FeatureDelivery.may_hold``). A failed file no server took (all refused it, or it expired undelivered) is a
    choice that never happened; one that expired after some servers took it is still on those. A confirmed file whose
    servers all left service is on none of the client's any more: a replacement server starts without it. Its state is
    the panel's word: the signer also verifies its bytes."""
    states = FeatureFile.State
    # guard: unscoped-ok: a system read of one client's files, for the screens rule and its alert
    files = FeatureFile.objects.filter(client_id=client_id).exclude(state=states.SUPERSEDED).order_by("-version")
    for place, file in enumerate(files.defer("content")):
        deliverable = file.state in (states.SIGNED, states.DELIVERED) and file.expires_at > timezone.now()
        if (place == 0 and deliverable) or _on_a_server(file):
            return file
    return None


def _on_a_server(file: FeatureFile) -> bool:
    from deployments.models import FeatureDelivery  # here: deployments imports this app's models

    # guard: unscoped-ok: the servers of the client in service that the file was sent to (a system read)
    sent = FeatureDelivery.objects.filter(
        file=file, server__client_id=file.client_id, server__status__in=DELIVERY_STATUSES,
        server__archived_at__isnull=True,
    )  # fmt: skip
    servers = sent.order_by().values_list("server_id", flat=True).distinct()
    return any(FeatureDelivery.may_hold(file.pk, server_id) for server_id in servers)


def held_features(client_id) -> list[str]:
    """What the newest file a server of the client may hold (``held_file``) turns on; empty when there is none."""
    file = held_file(client_id)
    return list(file.enabled) if file is not None else []


def had_features(client_id) -> set[str]:
    """What a suspend or un-suspend re-signs without asking, as a renewal does: the client's newest confirmed file,
    even when no server in service holds it now (its server may come back), and what a server may hold
    (``held_features``). The signer reads the same from its verified files (``signer.plan``)."""
    # guard: unscoped-ok: a system read of one client's newest confirmed file, for its suspension
    confirmed = FeatureFile.objects.filter(client_id=client_id, state=FeatureFile.State.CONFIRMED)
    enabled = confirmed.order_by("-version").values_list("enabled", flat=True).first()
    return {*(enabled or []), *held_features(client_id)}


def features_on(server) -> set[str]:
    """What ``server`` may have on now: the features of the newest file of its client it confirmed, and of every newer
    one it may have taken (its answer is not known yet, ``FeatureDelivery.may_hold``). A file it refused, or was not
    sent yet, changes nothing on it, whatever the client's other servers did."""
    from deployments.models import FeatureDelivery  # here: deployments imports this app's models

    # guard: unscoped-ok: the deliveries of one server's client's files to it (a system read, for its alert)
    sent = FeatureDelivery.objects.filter(server_id=server.pk, file__client_id=server.client_id)
    confirmed = set(sent.filter(state=FeatureDelivery.State.CONFIRMED).values_list("file_id", flat=True))
    found: set[str] = set()
    # guard: unscoped-ok: the same system read
    files = FeatureFile.objects.filter(pk__in=sent.order_by().values("file_id")).order_by("-version")
    for file_id, enabled in files.values_list("pk", "enabled").iterator():
        if FeatureDelivery.may_hold(file_id, server.pk):
            found.update(enabled)
            if file_id in confirmed:
                break
    return found


def screens_needed(server) -> dict[str, list[str]]:
    """The screens that what ``server`` may have on (``features_on``) needs: ``{flag: labels of the features that need
    it}``; empty when it has no such feature."""
    labels = {key: feature.label for key, feature in catalog.by_key().items()}
    keys = sorted(key for key in features_on(server) if key in NEEDS_SCREENS)
    needed = {flag: [labels[key] for key in keys if flag in NEEDS_SCREENS[key]] for flag in SCREEN_NAMES}
    return {flag: found for flag, found in needed.items() if found}


class RotationFile(BaseModel):
    """A signed key-rotation file (P-ROT, ``edtech-features-rotation/1``; design/signer.md §6.1, §6.2): the exact bytes
    a server's installer verifies with the key it trusts now (``content``: signed, public, not secret), their sha256,
    and what they say. A separate model, not a kind of ``FeatureFile``: it has no version, no ``enabled`` set and no
    renewal, and every query that reads features files (the base, the pending rule, versions, renewals) must never
    see one.

    Signed by the ``active`` key, in the same signer transaction as its ``paired_file``: the client's current set
    re-signed by the ``next`` key (only version, issued_at and expires_at change), delivered with it in one install
    (Q7, Supervisor 16:40). Both are linked to the one ``rotation`` request. ``signed`` until 3h delivers it;
    ``confirmed`` once the server's health answer reports ``new_fingerprint`` as its trusted key."""

    class State(models.TextChoices):
        SIGNED = "signed"
        DELIVERED = "delivered"
        CONFIRMED = "confirmed"
        FAILED = "failed"

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    request = models.OneToOneField(SigningRequest, on_delete=models.PROTECT, related_name="rotation_file")
    paired_file = models.OneToOneField(FeatureFile, on_delete=models.PROTECT, related_name="rotation_file")
    old_fingerprint = models.CharField(max_length=71)  # the active key that signed it: what the server trusts now
    new_fingerprint = models.CharField(max_length=71)  # the next key: what the server trusts after installing it
    issued_at = models.DateTimeField()
    not_before = models.DateTimeField()
    expires_at = models.DateTimeField()  # at most 7 days after issued_at (design/signer.md §6.1)
    content = models.BinaryField(max_length=65536)
    sha256 = models.CharField(max_length=64)
    state = models.CharField(max_length=10, choices=State.choices, default=State.SIGNED)
    confirmed_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(SignerQuerySet)()

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(old_fingerprint=models.F("new_fingerprint")), name="features_rotation_new_key_differs"
            ),
            models.CheckConstraint(
                condition=Q(issued_at__lte=models.F("not_before")) & Q(not_before__lt=models.F("expires_at")),
                name="features_rotation_times_in_order",
            ),
        ]


class MacRotation(BaseModel):
    """GAP 7 (design/signer.md §6.4, §6.6): a key rotation the owner signed **on his Mac** with his old key (the
    platform's ``features_sign.py sign --rotation=<the panel's active public key>``), moving one client's servers from
    the Mac key to the panel's ``active`` key. An Owner uploads it on the client's Features file screen (the one screen
    exception, owner answer Q1): ``web`` verifies it before it is stored (``features.signer.verify_mac_rotation``:
    signed by the stored ``external`` key, its new key the panel's active key, this client, not expired, never stored
    before) and stores it byte for byte with its ``request``, a ``mac_rotation`` signing request. After the request's
    hold the signer verifies the bytes again and signs the paired file (every released module ON) with the active key;
    the delivery engine then sends both on one stdin with ``features rotate`` to every server of the client
    (``deployments.delivery``), so the features never go OFF between the new trust and the first new-key file.

    The content is public (a signature, never a key). ``state`` is ``held`` until the signer decides, ``signed`` (the
    paired file exists), ``delivered`` once an installer saw the pair, ``confirmed`` once every server of the client in
    service confirmed it (the client's servers then trust the panel's key), ``partial`` (it expired after some servers
    confirmed it: those trust the panel's key and their file is renewed as usual; the others keep the Mac key and need
    a new rotation, ``deployments.delivery.on_mac_key``), ``failed`` (refused everywhere, or expired before any server
    confirmed it), ``refused`` (the signer refused the request) or ``cancelled`` (an Owner cancelled
    the request during its hold)."""

    class State(models.TextChoices):
        HELD = "held"
        SIGNED = "signed"
        DELIVERED = "delivered"
        CONFIRMED = "confirmed"
        PARTIAL = "partial"
        FAILED = "failed"
        REFUSED = "refused"
        CANCELLED = "cancelled"

    OPEN = (State.HELD, State.SIGNED, State.DELIVERED)
    # a row in these states keeps its bytes from being stored again (the reuse rule): only a cancelled or refused upload
    # (nothing was ever sent) may be uploaded again
    USED = (State.HELD, State.SIGNED, State.DELIVERED, State.CONFIRMED, State.PARTIAL, State.FAILED)

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    request = models.OneToOneField(SigningRequest, on_delete=models.PROTECT, related_name="mac_rotation")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    old_fingerprint = models.CharField(max_length=71)  # the Mac key that signed it (an ``external`` key)
    new_fingerprint = models.CharField(max_length=71)  # the panel's active key when it was uploaded
    issued_at = models.DateTimeField()
    not_before = models.DateTimeField()
    expires_at = models.DateTimeField()  # at most 7 days after issued_at
    content = models.BinaryField(max_length=65536)
    sha256 = models.CharField(max_length=64)
    state = models.CharField(max_length=10, choices=State.choices, default=State.HELD)
    confirmed_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(SignerQuerySet)()

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["client"],
                condition=Q(state__in=["held", "signed", "delivered"]),
                name="features_one_open_mac_rotation",
            ),
            models.UniqueConstraint(
                fields=["sha256"],
                condition=Q(state__in=["held", "signed", "delivered", "confirmed", "partial", "failed"]),
                name="features_mac_rotation_used_once",
            ),
            models.CheckConstraint(
                condition=~Q(old_fingerprint=models.F("new_fingerprint")), name="features_mac_rotation_new_key_differs"
            ),
        ]


class FeaturesHold(BaseModel):
    """A client on hold (design/phase-3.md §3.5): nothing but an explicit suspend or un-suspend is signed for it. Set
    by the host command ``features_hold`` (``--all`` after a panel restore, RESTORE.md step 8a) and, with 3h's health
    read, automatically. Releasing it needs that health read (3h): not built."""

    class Reason(models.TextChoices):
        RESTORE = "restore"
        MANUAL = "manual"
        VERSION_AHEAD = "version_ahead"  # 3h: the server reports a higher version than the panel's newest

    client = models.OneToOneField(Client, on_delete=models.PROTECT, related_name="+")
    reason = models.CharField(max_length=16, choices=Reason.choices)

    objects = ScopedManager.from_queryset(SignerQuerySet)()


class SignEvent(BaseModel):
    """What the signer (or a features host command) did or refused, waiting for the default ``worker`` to record it,
    like ``fleet.SshEvent``: the signer has no ``DATA_KEK``, SMTP or Telegram. ``chain_sign_events`` turns each row
    into one audit event and, where the row says so, a critical alert and a notice to every Owner, in one transaction.
    ``details`` are checked against the audit catalog when the row is written: ids, versions, key lists, fingerprints;
    never a signature, a private key or a file."""

    class Action(models.TextChoices):
        FILE_SIGNED = "features.file_signed"
        SIGN_REFUSED = "features.sign_refused"
        HOLD_STARTED = "features.hold_started"
        HOLD_LINK_CHANGED = "features.hold_link_changed"  # the support link changed during a hold: a notice only
        # a suspend's early approval that did not verify: dropped, the hold runs to its end (critical alert)
        HOLD_APPROVAL_REFUSED = "features.hold_approval_refused"
        CLIENT_HOLD_SET = "features.client_hold_set"
        KEY_GENERATED = "features.key_generated"
        KEY_RETIRED = "features.key_retired"
        KEY_EXTERNAL_ADDED = "features.key_external_added"
        ROTATION_REQUESTED = "features.rotation_requested"
        ROTATION_SIGNED = "features.rotation_signed"
        ROTATION_DELIVERED = "features.rotation_delivered"
        ROTATION_CONFIRMED = "features.rotation_confirmed"
        ROTATION_FAILED = "features.rotation_failed"
        ROTATION_FINISHED = "features.rotation_finished"
        RENEWAL_REQUESTED = "features.renewal_requested"  # the host command features_renew (PR 3h)
        MAC_KEY_RETIRED = "features.mac_key_retired"  # features_key mac-retired (design/signer.md §6.4 step 4)

    class Actor(models.TextChoices):
        HOST = "host"
        SYSTEM = "system"

    class Outcome(models.TextChoices):
        SUCCESS = "success"
        REFUSED = "refused"

    action = models.CharField(max_length=32, choices=Action.choices)
    actor = models.CharField(max_length=8, choices=Actor.choices)
    target_type = models.CharField(max_length=16)  # "client" or "signing_key"
    target_ref = models.UUIDField()
    outcome = models.CharField(max_length=8, choices=Outcome.choices, default=Outcome.SUCCESS)
    details = models.JSONField(default=dict, blank=True)
    alert_kind = models.CharField(max_length=64, blank=True)  # non-empty: open this critical alert with alert_text
    alert_text = models.TextField(blank=True)
    alert_dedupe = models.CharField(max_length=200, blank=True)
    owners_subject = models.CharField(max_length=200, blank=True)  # non-empty: tell every Owner (in-app and email)
    owners_body = models.TextField(blank=True)
    chained_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(SignerQuerySet)()

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["created_at"], condition=Q(chained_at__isnull=True), name="features_signevent_pending")
        ]
