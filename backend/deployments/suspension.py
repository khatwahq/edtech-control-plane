"""A client's suspension state (design/phase-3.md §4.4; PR 3i): "suspension pending" until the servers have it.

The suspend and un-suspend actions are ``features.suspension``: they set ``Client.status`` and ask the signer for the
file, in one transaction. This module reads how far that file got, from the panel's own records and what each server
reports, and keeps the critical ``clients.suspension_pending`` alert open until it is done.

**Done** (``suspended``, or ``active`` after an un-suspension) only when:

1. the client's newest **confirmed** file (``deployments.delivery``: every server in service installed it, ``installed``
   or ``unchanged`` with its version and sha256) has ``suspended_mode`` exactly when the status is ``suspended``, and
   is not older than the file of the client's last suspend or un-suspend (that request was signed, and its file, or a
   newer one, confirmed);
2. no server in service last confirmed a file with the other ``suspended_mode`` (``delivery.on_the_other_mode``: it
   was out of service while the others confirmed, and came back); the delivery tick sends it the file;
3. for a suspended client, the last file every server in service confirmed is its own
   (``delivery.without_a_file``: a newly assigned one may go on with another client's, and a person sends the file); and
4. no server in service reports the opposite: the server's own ``suspended`` (§3.6 (2), ``reported_features``) is
   used when it is there and tolerated when it is absent (today no server sends it).

Otherwise the client shows ``suspension_pending`` (status ``suspended``) or ``unsuspension_pending`` (status
``active``): the request waits for the signer or its hold, was refused or cancelled, its file waits for a delivery,
was refused by a server (every server today answers 126: no installer), or a server reports the other state. The
delivery tick retries the file every hour (``delivery._due``); ``watch`` (the same tick) opens or keeps the alert while
pending and resolves it when done, recording ``client.suspension_confirmed`` with the file's version.

A client never suspended, with no suspended file, shows ``active`` and no state at all (``none``).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import timedelta

from django.db import transaction

from audit import services as audit
from features.models import FeatureFile, SigningRequest, hold_minutes
from fleet.models import Client
from notifications import services as alerts
from notifications.models import Severity, Subject

from . import delivery

logger = logging.getLogger(__name__)

PENDING_ALERT = "clients.suspension_pending"  # the same kind and dedupe as features.suspension
SUSPENDED_MODE = delivery.SUSPENDED_MODE
KINDS = delivery.SUSPENSION_KINDS
NONE, SUSPENDED, ACTIVE = "none", "suspended", "active"
SUSPENSION_PENDING, UNSUSPENSION_PENDING = "suspension_pending", "unsuspension_pending"
STATES = (NONE, SUSPENDED, ACTIVE, SUSPENSION_PENDING, UNSUSPENSION_PENDING)

# the file of the last suspend or un-suspend reached the servers in service then (a newer file may have followed)
DONE = (FeatureFile.State.CONFIRMED, FeatureFile.State.SUPERSEDED)


def pending_dedupe(client_id) -> str:
    return f"{PENDING_ALERT}:client:{client_id}"


@dataclass
class State:
    state: str
    request: SigningRequest | None = None
    file: FeatureFile | None = None
    confirmed_version: int | None = None
    servers: int = 0  # in service
    servers_installed: int = 0  # of those, the ones that confirmed the last suspend or un-suspend's file
    servers_disagreeing: list[str] = field(default_factory=list)  # labels of servers reporting the other state
    servers_behind: list[str] = field(default_factory=list)  # labels of servers that came back with the other file
    servers_unknown: list[str] = field(default_factory=list)  # labels of servers whose last file is not the client's
    servers_reporting: int = 0  # servers whose report carries ``suspended`` at all

    @property
    def pending(self) -> bool:
        return self.state in (SUSPENSION_PENDING, UNSUSPENSION_PENDING)


def last_request(client: Client) -> SigningRequest | None:
    # guard: unscoped-ok: the client's last suspend or un-suspend (a system read, for the state)
    return SigningRequest.objects.filter(client=client, kind__in=KINDS).order_by("-created_at", "-id").first()


def state_of(client: Client) -> State:
    """The client's suspension state now (the module's docstring)."""
    want = client.status == Client.Status.SUSPENDED
    request = last_request(client)
    # guard: unscoped-ok: the file signed for that request (a system read)
    file = FeatureFile.objects.filter(request=request).first() if request is not None else None
    # guard: unscoped-ok: the client's newest confirmed file (a system read)
    confirmed_files = FeatureFile.objects.filter(client=client, state=FeatureFile.State.CONFIRMED)
    confirmed = confirmed_files.order_by("-version").first()
    servers = list(delivery.in_service(client.pk).order_by("label").values_list("pk", "label"))
    disagreeing, reporting = [], 0
    for server_id, label in servers:
        reported = delivery.reported_features(server_id)
        if reported is None or reported.suspended is None:
            continue
        reporting += 1
        if reported.suspended != want:
            disagreeing.append(label)
    installed = 0
    if file is not None:
        # guard: unscoped-ok: the servers that confirmed the file (a system read)
        done = delivery._confirmed_on(file)
        installed = sum(1 for server_id, _ in servers if server_id in done)
    confirmed_suspended = confirmed is not None and SUSPENDED_MODE in confirmed.enabled
    behind = []
    if request is None or (file is not None and file.state in DONE):  # before that, no server has the new mode yet
        behind = [server.label for server in delivery.on_the_other_mode(client)]
    unknown = [server.label for server in delivery.without_a_file(client)]
    result = State(
        NONE,
        request,
        file,
        confirmed.version if confirmed is not None else None,
        len(servers),
        installed,
        disagreeing,
        behind,
        unknown,
        reporting,
    )
    if request is None and not want and not confirmed_suspended and not disagreeing and not behind:
        return result  # never suspended
    settled = (
        confirmed is not None
        and confirmed_suspended == want
        and (request is None or (file is not None and confirmed.version >= file.version))
        and not disagreeing
        and not behind
        and not (want and unknown)
    )
    if settled:
        result.state = SUSPENDED if want else ACTIVE
    else:
        result.state = SUSPENSION_PENDING if want else UNSUSPENSION_PENDING
    return result


def hold_ends_at(request: SigningRequest | None):
    """When the request's hold ends: its start plus its kind's length (``features.models.hold_minutes``: 15 minutes for
    a suspend). None when it was never held (an un-suspend never is)."""
    if request is None or request.hold_started_at is None:
        return None
    return request.hold_started_at + timedelta(minutes=hold_minutes(request.kind))


def _alert_text(client: Client, state: State) -> str:
    what = "Suspension" if state.state == SUSPENSION_PENDING else "Un-suspension"
    if state.request is None:
        why = "no suspend or un-suspend was asked for: the status and the client's file disagree"
    elif state.request.state in (SigningRequest.State.PENDING, SigningRequest.State.HELD):
        if state.request.kind in (SigningRequest.Kind.SUSPEND,):
            minutes = hold_minutes(state.request.kind)
            why = f"the features file waits for the signer and its {minutes}-minute hold (another Owner may approve it)"
        else:
            why = "the features file waits for the signer (an un-suspension has no hold)"
    elif state.request.state in (SigningRequest.State.REFUSED, SigningRequest.State.CANCELLED):
        why = f"the signing request was {state.request.state}; act again to settle it"
    elif state.servers == 0:
        why = "the client has no server in service to install the file"
    elif state.servers_behind and state.file is not None and state.file.state in DONE:
        why = f"server(s) {', '.join(state.servers_behind)} came back into service with the file from before it; "
        file, refusal = delivery.returned_file(client)
        if file is not None or refusal in ("newer_file_on_its_way",):
            why += "the panel sends the client's file, again every hour until it is installed"
        else:
            again = "suspend" if state.state == SUSPENSION_PENDING else "un-suspend"
            reason = "it has expired" if refusal in ("file_expired",) else refusal
            why += f"the client's file cannot be sent ({reason}): {again} the client again, so that a new one is signed"
    elif state.servers_unknown and state.file is not None and state.file.state in DONE:
        why = (
            f"server(s) {', '.join(state.servers_unknown)} did not last confirm a features file of this client, so "
            "nothing says whether they are suspended: send the client's newest features file"
        )
    elif state.servers_disagreeing:
        why = f"server(s) {', '.join(state.servers_disagreeing)} report the other state"
    else:
        why = f"{state.servers_installed} of {state.servers} server(s) in service installed the file; retried hourly"
    if state.file is not None and state.file.state in DONE:
        why += _what_helps(client, "suspend" if state.state == SUSPENSION_PENDING else "un-suspend")
    return f"{what} of {client.name} ({client.slug}) pending: {why}."


def _what_helps(client: Client, again: str) -> str:
    """For a server whose installer refused the client's file for a reason that sending it again never mends."""
    refused, more = delivery.installer_refusals(client), ""
    if older := refused.get("older_version"):
        more += (
            f". Server(s) {', '.join(older)} had a newer file and refuse this one: {again} the client again, so that "
            "a new one is signed"
        )
    if other := refused.get("wrong_client"):
        more += (
            f". Server(s) {', '.join(other)} are still set up for another client: correct CLIENT_SLUG in the server's "
            ".env first (RUNBOOK, a server moved to another client), then send the file"
        )
    return more


def watch(now=None) -> None:
    """The delivery tick, every minute: for each client with a suspension story (a suspend or un-suspend asked for, or
    status ``suspended``), the alert is opened (or seen again) while pending, and resolved when done, with
    ``client.suspension_confirmed``. An archived client's alert is resolved: nothing is delivered to it any more."""
    # guard: unscoped-ok: system sweep over the clients that were ever suspended or un-suspended
    asked = SigningRequest.objects.filter(kind__in=KINDS).values("client_id")
    # guard: unscoped-ok: the same system sweep
    clients = Client.objects.filter(pk__in=asked) | Client.objects.filter(status=Client.Status.SUSPENDED)
    for client in clients.distinct().order_by("pk"):
        try:
            with transaction.atomic(), audit.batch():
                _watch_one(client)
        except Exception:
            logger.exception("the suspension watch failed for client %s", client.pk)


def _watch_one(client: Client) -> None:
    dedupe = pending_dedupe(client.pk)
    if client.status == Client.Status.ARCHIVED:
        alerts.resolve_alert(dedupe)
        return
    state = state_of(client)
    if state.pending:
        # the file of the suspend is done and a server is not: the open alert, if any, says who asked and to wait
        done = state.file is not None and state.file.state in DONE
        alerts.open_alert(PENDING_ALERT, Severity.CRITICAL, subject_type=Subject.CLIENT, subject_id=client.pk,
                          text=_alert_text(client, state), dedupe=dedupe, retext=done)  # fmt: skip
        return
    resolved = alerts.resolve_alert(dedupe)
    if resolved is not None and state.request is not None and state.file is not None:
        audit.record(
            "client.suspension_confirmed",
            actor=audit.SYSTEM,
            target_type="client",
            target_id=client.pk,
            details={"request_id": str(state.request.pk), "kind": state.request.kind,
                     "file_version": state.file.version},
        )  # fmt: skip
