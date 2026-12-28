"""``POST /hooks/learning/``: a server sends its day's document (docs/design/DATA_LAYER.md §13.5 and §13.8).

The checks, in order: the panel's switch, the server's report token and address, the requests of the hour, the client's
switch, the body, the server's trusted key, the signature, the document itself, then who may write. A refusal keeps
nothing of the body. What a stored day says is never changed: a correction is a higher revision."""

from __future__ import annotations

import hashlib
import zlib
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from audit import services as audit
from core.security import constant_time_equals
from finance.services import signed_channel
from fleet.models import Client, Server
from monitoring import services as monitoring
from notifications import services as alerts
from notifications.models import Severity, Subject

from . import document
from .models import LearningCollection, LearningDocument

PATH = "learning"
MAX_SENT = 256 * 1024  # the body as sent, compressed or not (the edge refuses more too)
MAX_ENVELOPE = 700 * 1024  # unpacked: 512 KB of payload in base64, and the envelope around it
CLOCK_SKEW = timedelta(minutes=5)
MANY_REVISIONS = 31  # one for the day and one for each of the 30 nights after it: more is worth a look
MAX_REVISIONS = 100  # of one day: a fault at the sender

CONFLICT = "learning.conflict"
MANY = "learning.many_revisions"
OTHER_SERVER = "learning.other_server"


@dataclass(frozen=True)
class Answer:
    status: int
    code: str = ""
    highest_revision: int | None = None


def receive(request) -> Answer:
    if not settings.LEARNING_RECEIVER_ENABLED:
        return Answer(410, "learning_disabled")
    now = timezone.now()
    token, refusal = monitoring.report_sender(request, now, PATH)
    if refusal is not None:
        return Answer(refusal.status, refusal.code)
    server = token.server
    if (
        signed_channel.count_request(f"{PATH}:server:{server.pk}:{int(now.timestamp() // 3600)}")
        > settings.LEARNING_DOCUMENTS_PER_HOUR
    ):
        return Answer(429, "too_many")
    if not _collected(server.client_id):
        return Answer(410, "client_off")
    problem = monitoring.report_body_problem(request, MAX_SENT, encodings=("identity", "gzip"))
    if problem is not None:
        return Answer(problem.status, problem.code)
    body, refused = _unpacked(request)
    if refused is not None:
        return refused
    try:
        envelope = signed_channel.parse_envelope(body)
    except signed_channel.Invalid as exc:
        return Answer(422, exc.code)
    prefix = signed_channel.LEARNING_PREFIX
    signer, refused = signed_channel.trusted_key(server, envelope, now, _refuse, prefix)
    if refused is not None:
        return refused
    if not signed_channel.verify(bytes(signer.public_bytes), envelope["signature"], envelope["payload"], prefix):
        return Answer(422, "bad_signature")
    try:
        data = document.parse(envelope["payload"])
    except document.Invalid as exc:
        return Answer(422, exc.code)
    if data["generated_at"] > now + CLOCK_SKEW:
        return Answer(422, "future_time")
    return _accept(server, signer, envelope, data)


def _unpacked(request) -> tuple[bytes, Answer | None]:
    """The body, unpacked when it was sent as gzip: never more than ``MAX_ENVELOPE`` is unpacked, whatever it holds."""
    body = request.body
    if request.META.get("HTTP_CONTENT_ENCODING", "identity").strip().lower() == "gzip":
        unpacker = zlib.decompressobj(wbits=31)  # gzip only
        try:
            body = unpacker.decompress(body, MAX_ENVELOPE + 1)
        except zlib.error:
            return b"", Answer(422, "bad_encoding")
        if len(body) <= MAX_ENVELOPE and (not unpacker.eof or unpacker.unused_data):  # cut short, or something after it
            return b"", Answer(422, "bad_encoding")
    if len(body) > MAX_ENVELOPE:
        return b"", Answer(413, "too_large")
    return body, None


def _collected(client_id) -> bool:
    # guard: unscoped-ok: the ingest, only whether the reporting server's own client is switched on
    return LearningCollection.objects.filter(client_id=client_id, enabled=True).exists()


def _accept(token_server: Server, signer, envelope: dict, data: dict) -> Answer:
    with transaction.atomic(), audit.batch():
        # guard: unscoped-ok: re-reads the token's own server's client id, to lock the client first
        client_id = Server.objects.filter(pk=token_server.pk).values_list("client_id", flat=True).first()
        # guard: unscoped-ok: the client of the token's server, locked: documents of one client take turns
        client = Client.objects.select_for_update(no_key=True).filter(pk=client_id).first()
        # guard: unscoped-ok: the token's own server, locked
        server = Server.objects.select_for_update(no_key=True).get(pk=token_server.pk)
        if data["server"] != str(server.pk):
            return Answer(422, "wrong_server")
        if server.client_id != client_id:  # moved between the read and the lock: the sender backs off and resends
            return Answer(429, "busy")
        if client is None or data["client"] != client.slug:
            return Answer(422, "wrong_client")
        if not _collected(client.pk):  # turned off while the body was read
            return Answer(410, "client_off")
        if not signed_channel.may_write(server, client):
            _other_server(server, client)
            return Answer(403, "not_business_source")
        return _store(server, client, signer, envelope, data)


def _store(server: Server, client: Client, signer, envelope: dict, data: dict) -> Answer:
    day, revision = data["day"], data["revision"]
    # guard: unscoped-ok: the ingest, only the reporting client's rows of the day, under the client's lock
    held = LearningDocument.objects.filter(client=client, day=day)
    same = held.filter(revision=revision).first()
    if same is not None:
        if constant_time_equals(same.content_sha256, data["content_sha256"]):
            return Answer(204)
        highest = held.order_by("-revision").values_list("revision", flat=True).first()
        _conflict(server, client, same, data["content_sha256"])
        return Answer(409, "conflict", highest)
    # guard: unscoped-ok: the same rows
    if data["state"] is not None and held.filter(has_state=True).exists():
        # A past night cannot be counted again (§13.2): a second state of a day would be the state of another day.
        return Answer(422, "state_twice")
    count = held.count()
    if count >= MANY_REVISIONS:
        _many(server, client, day)
    if count >= MAX_REVISIONS:
        return Answer(422, "too_many_revisions")
    # guard: unscoped-ok: system write by the ingest
    LearningDocument.objects.create(
        client=client,
        server=server,
        signer=signer,
        day=day,
        revision=revision,
        generated_at=data["generated_at"],
        has_state=data["state"] is not None,
        content_sha256=data["content_sha256"],
        payload=envelope["payload"],
        payload_sha256=hashlib.sha256(envelope["payload"]).hexdigest(),
        signature=envelope["signature"],
        received_at=timezone.now(),
    )
    return Answer(204)


# --- what a person has to hear about ----------------------------------------------------------------------------------


def _conflict(server: Server, client: Client, kept: LearningDocument, digest: str) -> None:
    audit.record(
        "learning.conflict",
        actor=audit.SYSTEM,
        target_type="client",
        target_id=client.pk,
        outcome=audit.REFUSED,
        details={
            "client_id": str(client.pk),
            "server_id": str(server.pk),
            "day": f"{kept.day}",
            "revision": kept.revision,
            "content_sha256": digest,
            "kept_content_sha256": kept.content_sha256,
        },
    )
    alerts.open_alert(
        CONFLICT,
        Severity.WARNING,
        subject_type=Subject.CLIENT,
        subject_id=client.pk,
        dedupe=f"{CONFLICT}:{kept.pk}",
        text=f"Two different learning reports of client {client.name} for {kept.day} carry the same number "
        f"({kept.revision}): the first one stays. Expected once after server {server.label} was restored from a "
        "backup; otherwise check the server.",
    )


def _many(server: Server, client: Client, day) -> None:
    alerts.open_alert(
        MANY,
        Severity.WARNING,
        subject_type=Subject.CLIENT,
        subject_id=client.pk,
        dedupe=f"{MANY}:{client.pk}:{day}",
        text=f"Server {server.label} sent the learning report of client {client.name} for {day} more than "
        f"{MANY_REVISIONS} times with changes. After {MAX_REVISIONS} the panel stops taking that day.",
    )


def _other_server(server: Server, client: Client) -> None:
    alerts.open_alert(
        OTHER_SERVER,
        Severity.WARNING,
        subject_type=Subject.CLIENT,
        subject_id=client.pk,
        dedupe=f"{OTHER_SERVER}:{server.pk}",
        text=f"Server {server.label} sends learning reports of client {client.name} but is not its business source: "
        "nothing from it is kept. If it is the client's server now, choose it as the business source.",
    )


def _refuse(server: Server, code: str, now: datetime) -> Answer:
    """A refusal keeps only the code. A key refusal is audited, since a person may have to act."""
    if code in signed_channel.KEY_REFUSALS:
        with transaction.atomic(), audit.batch():
            audit.record(
                "learning.key_refused",
                actor=audit.SYSTEM,
                target_type="server",
                target_id=server.pk,
                outcome=audit.REFUSED,
                details={"server_id": str(server.pk), "refusal": code},
            )
    return Answer(422, code)
