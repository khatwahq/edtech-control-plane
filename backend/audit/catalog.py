"""The audit action catalog: a FIXED list in code, like the permission catalog (rbac.catalog).

Each action names the fields its ``details`` may carry (a whitelist, enforced by ``audit.services.record``). A refused
event may also carry ``refusal`` (the stable code of the refusal). Nothing here may hold a secret: a detail field
whose name looks like one is refused when this module is imported, and ``record`` refuses it again at run time.

To add an event: add an ``Action`` here (key ``<area>.<event>``, its detail fields), call ``audit.services.record``
inside the transaction of the change it describes, and extend the scrub test (tests/audit). See DEVELOPMENT.md, "Audit
log".
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from django.core.exceptions import ImproperlyConfigured

SUCCESS, REFUSED = "success", "refused"
OUTCOMES = (SUCCESS, REFUSED)

# A detail field name containing one of the first group anywhere, or one of the second as a whole ``_``-separated
# word, is refused: secrets, one-time values, session and link identifiers and personal data never go into ``details``.
_FORBIDDEN_ANYWHERE = re.compile(r"pass|secret|token|cookie|otp|seed|hmac|nonce|cipher|signature", re.I)
_FORBIDDEN_WORDS = frozenset(
    {"code", "codes", "key", "keys", "session", "sessions", "sid", "link", "links", "url", "email", "phone", "mac"}
)
_KEY = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")


def forbidden_field(name: str) -> bool:
    """True if a details field with this name could carry a secret or personal data."""
    lowered = str(name).lower()
    return bool(_FORBIDDEN_ANYWHERE.search(lowered)) or bool(set(lowered.split("_")) & _FORBIDDEN_WORDS)


@dataclass(frozen=True)
class Action:
    key: str
    label: str
    details: frozenset[str]
    # A name no code records any more, kept so that old events still show their label and the log's filter still
    # finds them. ``record`` refuses it.
    legacy: bool = False


_actions: dict[str, Action] = {}


def _register(key: str, label: str, *details: str, legacy: bool = False) -> None:
    if not _KEY.match(key) or key in _actions:
        raise ImproperlyConfigured(f"audit action {key!r} is malformed or registered twice")
    bad = sorted(field for field in (*details, "refusal") if forbidden_field(field))
    if bad:
        raise ImproperlyConfigured(f"audit action {key!r}: forbidden detail field(s) {bad}")
    _actions[key] = Action(key, label, frozenset(details), legacy)


def get(key: str) -> Action:
    try:
        return _actions[key]
    except KeyError:
        raise KeyError(f"unknown audit action {key!r}") from None


def actions() -> list[Action]:
    return sorted(_actions.values(), key=lambda action: action.key)


# The parts of the panel an event belongs to, by the first word of its key: what the audit page's area filter offers.
AREAS: dict[str, frozenset[str]] = {
    "people": frozenset({"auth", "users", "roles", "grants", "host"}),
    "clients": frozenset({"client", "clients", "onboarding", "brand_edit"}),
    "leads": frozenset({"crm"}),
    "money": frozenset({"finance"}),
    "servers": frozenset(
        {"server", "servers", "remote", "report_token", "env_backup", "domain", "cloudflare", "catalogs", "provider"}
    ),
    "releases": frozenset({"deployment", "release", "releases", "panel"}),
    "features": frozenset({"features"}),
    "ai": frozenset({"aireviewer"}),
}
OTHER = "other"  # alerts, messages, exports, and any first word no area names


def area_of(key: str) -> str:
    first = key.partition(".")[0]
    return next((area for area, words in AREAS.items() if first in words), OTHER)


# Free text a person typed (a reason, a role name) is never stored: only whether a reason was given, ids and keys.
# ``auth.session_revoked``'s ``reason`` is a fixed code set by the code (logout, idle_timeout, totp_reset, ...).

# --- sign-in and sessions (accounts) ----------------------------------------------------------------------------------
_register("auth.signed_in", "Signed in (password and second factor, or a trusted device)", "via", "device_id")
_register("auth.signed_out", "Signed out")
_register("auth.device_trusted", "A device was trusted after a password and a code", "device_id", "label", "days")
_register("auth.device_revoked", "A trusted device was revoked", "device_id", "reason")
_register("auth.devices_revoked", "Every trusted device of an account was revoked", "reason", "count")
_register("auth.session_revoked", "Session(s) ended by the system or another action", "reason", "count")
_register("auth.session_ip_changed", "The session's network changed (a step-up is asked before the next write)")
_register("auth.lockout", "Sign-in locked for an address after repeated failures", "failures", "locked_seconds")
_register("auth.new_session_email_sent", "New sign-in notice handed to the mail backend")
_register("auth.recovery_code_used", "Signed in with a recovery code", "dangerous_suspended_until")
_register("auth.mfa_enrolled", "Authenticator (TOTP) enrolment confirmed", "after_recovery", "via_invitation")
_register("auth.recovery_codes_regenerated", "Recovery codes replaced")
_register("auth.step_up", "Step-up confirmation", "purpose")
_register("auth.password_reset_requested", "Password reset link made for an eligible account (emailed next)")
_register("auth.password_reset_completed", "Password changed through a single-use link", "via")
_register("auth.enrolment_started", "Enrolment link redeemed")
_register("auth.invitation_accepted", "Invitation accepted (password set)")

# --- staff users (accounts, rbac.staff) -------------------------------------------------------------------------------
_register("users.invited", "Staff user invited", "roles", "dangerous")
_register("users.invitation_resent", "Invitation sent again", "invitations_closed")
_register("users.invitation_cancelled", "Invitation cancelled", "revoked_count", "invitations_closed")
_register("users.deactivated", "Staff user deactivated", "revoked_count", "invitations_closed", "dangerous_held")
_register("users.reinvited", "Deactivated staff user invited again", "roles", "dangerous")
_register("users.preferences_changed", "Own language, theme or sidebar changed", "language", "theme", "sidebar")
_register("users.activated", "Invited staff user activated", "dangerous", "dangerous_effective_at")
_register("users.totp_reset", "Authenticator reset by an Owner", "reason_given", "dangerous_suspended_until")
_register(
    "users.dangerous_wait_cancelled", "Dangerous-permission wait cancelled", "reason_given", "suspended_until_before"
)
_register("users.dangerous_permissions_returned", "Dangerous permissions active again", "suspended_until")
_register(
    "users.roles_set",
    "Roles assigned",
    "roles_before",
    "roles_after",
    "permissions_before",
    "permissions_after",
    "dangerous_gained",
)

# --- roles and grants (rbac) ------------------------------------------------------------------------------------------
_register("roles.created", "Role created", "permissions_after")
_register(
    "roles.updated",
    "Role edited",
    "renamed",
    "description_changed",
    "permissions_before",
    "permissions_after",
)
_register("roles.deleted", "Role deleted", "permissions_before")
_register(
    "grants.dangerous_wait_started",
    "Dangerous permission granted (waits, or made immediate by an Owner)",
    "permissions",
    "effective_at",
    "immediate",
    "reason_given",
    "via_role",
)
_register("grants.became_effective", "A delayed grant became effective", "permission", "role", "effective_at")

# --- host commands (actor "host") -------------------------------------------------------------------------------------
_register("host.create_owner", "First Owner created on the host")
_register("host.recover_owner", "Owner recovered on the host", "sign_in_reset", "dangerous_suspended_until")
_register("host.make_owner", "Staff user made an Owner on the host", "roles_before")
_register("host.remove_owner", "Owner moved to another role on the host", "role_after")

# --- suspension (design/phase-3.md §4.4; PR 3i): ids, the status codes, the set's catalog keys and versions; never the
# reason's text (``reason_given``: the reason stays on the signing request and in the Owners' notice). The file version
# is known once the signer signed it after its hold: ``client.suspension_confirmed`` names it, with the request, when
# every server in service installed it (``features.file_signed`` carries it too, with the same request id).
_register(
    "client.suspended",
    "Client suspended: a features file with suspended mode asked for",
    "request_id",
    "previous_status",
    "restores_agreement",
    "features",
    "reason_given",
)
_register(
    "client.unsuspended",
    "Client un-suspended: a features file without suspended mode asked for",
    "request_id",
    "previous_status",
    "restores_agreement",
    "features",
    "reason_given",
)
_register(
    "client.suspension_confirmed",
    "Client's suspension or un-suspension confirmed by every server in service",
    "request_id",
    "kind",
    "file_version",
)

# --- fleet: clients, contacts and servers (data only) ----------------------------------------------------------------
# Only ids and the NAMES of changed fields: never a value, a name, contact details, a host name, an address or notes.
# support_whatsapp: "set" or "cleared" only. The link itself is a join credential and never in the audit log.
_register("clients.created", "Client created", "fields", "support_whatsapp")
_register("clients.updated", "Client edited", "fields", "support_whatsapp")
_register("clients.archived", "Client archived")
_register("clients.restored", "Client restored from the archive")
_register(
    "client.went_live", "Client moved from UAT to Live (typed, step-up)", "gate", "signed_off_on", "offsite_backup",
    "reason_given", "server_ids", "deployment_ids", "purge_id",
)  # fmt: skip
_register(
    "client.golive_recorded", "Go-live done by hand recorded afterwards (Owner, typed, step-up)", "went_live_on",
    "signed_off_on", "offsite_backup", "server_ids",
)  # fmt: skip
_register(
    "client.site_settings_read",
    "Contact and payment values read from a client's servers",
    "server_ids",
)
_register(
    "client.site_settings_change_requested", "Change of a site's contact or payment values asked for (step-up)",
    "job_ids", "server_ids", "fields", "endings", "accept_open_exams", "finishes",
)  # fmt: skip
_register(
    "server.site_settings_finished", "Change of a site's contact or payment values ended", "job_id", "state", "result",
    "failure", "field", "fields", "endings",
)  # fmt: skip
_register(
    "client.golive_requested", "Go-live asked for: the demo data purge started (typed, step-up)", "purge_id",
    "server_ids", "reason_given",
)  # fmt: skip
_register(
    "client.demo_purge_dry_run", "Demo data purge planned on a server", "purge_id", "server_id", "counts", "kept",
    "plan_sha256",
)  # fmt: skip
_register(
    "client.demo_purge_applied", "Demo data removed from a server after a database backup", "purge_id", "server_id",
    "counts", "kept", "backup_id",
)  # fmt: skip
_register(
    "client.golive_servers_checked", "The client's servers were asked whether they can be marked Live", "server_ids",
)  # fmt: skip
_register(
    "client.demo_purge_verified", "A server confirmed that no demo data is left", "purge_id", "server_id", "left",
    "kept",
)  # fmt: skip
_register(
    "client.demo_purge_unconfirmed", "Demo data may have been removed from a server: its answer did not arrive or "
    "could not be read", "purge_id", "server_id", "counts", "reason", "backup_id",
)  # fmt: skip
_register(
    "client.demo_purge_failed", "Go-live stopped: the demo data purge did not finish", "purge_id", "server_id",
    "reason",
)  # fmt: skip
_register("client.server_marked_live", "A server was marked Live after its demo data removal", "purge_id", "server_id")
_register("clients.contact_added", "Client contact added", "contact_id")
_register("clients.contact_updated", "Client contact edited", "contact_id", "fields")
_register("clients.contact_removed", "Client contact removed", "contact_id")
_register("servers.created", "Server created", "fields")
_register("servers.updated", "Server edited", "fields")
_register("servers.assigned", "Server assigned to a client", "client_id", "previous_client_id")
_register("servers.unassigned", "Server taken off its client", "previous_client_id")
_register("servers.archived", "Server archived")
_register("servers.restored", "Server restored from the archive")
# Before PR 3e: replaced by server.host_key_set (which adds the hold). Kept for the events written before it.
_register("servers.host_key_changed", "Server address or SSH host-key fingerprint changed", "fields", legacy=True)
# phase 3 PR 3e, the SSH channel (design/phase-3.md §2.4): fingerprints are public; never an address, a private key,
# stdin or a password. ``hold_until``: the end of the 1-hour hold (null after a revert).
_register(
    "server.host_key_set",
    "Server address or SSH host key changed (a 1-hour hold), or reverted by an Owner",
    "fields",
    "old_fingerprint",
    "new_fingerprint",
    "hold_until",
    "reverted",
)
# the people who may log in to client servers (O4): the public fingerprint and how many servers have the key, no name
_register("server_access.added", "SSH key added to the server access list", "fingerprint", "servers")
_register("server_access.removed", "SSH key removed from the server access list", "fingerprint", "servers")
_register(
    "server.host_key_mismatch",
    "SSH refused: the server's host key is unknown or not the pinned one (critical alert)",
    "expected_fingerprint",
    "presented_fingerprint",
    "reason",
    "command",
)
_register("server.ssh_keys_requested", "Server SSH keys requested", "request_id", "replace")
_register("server.ssh_key_generated", "Server SSH key generated", "credential_id", "kind", "fingerprint", "expires_at")
_register(
    "server.ssh_key_rotated",
    "Server SSH key rotated (host)",
    "credential_id",
    "kind",
    "fingerprint",
    "previous_fingerprint",
)
_register("server.ssh_key_destroyed", "Server SSH key destroyed", "credential_id", "kind", "fingerprint", "reason")
_register(
    "remote.command_run",
    "Fixed command run on a server over SSH (deploy, dry-run, features, endpoints or demo purge)",
    "command",
    "version",
    "exit_status",
    "lost",
    "duration_ms",
)
_register(
    "remote.bootstrap_run",
    "Bootstrap step run on a server as root with the one-time key (all Owners told)",
    "mode",
    "exit_status",
    "lost",
    "duration_ms",
    "bootstrap_closed",
)
# GAP 4, "prepare a new server" (docs/design/prepare-server.md): ids, the tag, fixed codes and the result line's typed
# fields only; never the session's output, the result line's free text, a key, stdin or an address.
_PREP = ("prepare_id", "tag")
_register("server.prepare_requested", "Prepare a new server requested (Owner, label typed, step-up)", *_PREP)
_register(
    "server.prepare_host_key_confirmed", "Host key of a server being prepared confirmed and pinned (Owner)", *_PREP,
    "fingerprint",
)  # fmt: skip
_register("server.prepare_started", "Setup of a server being prepared asked for (Owner, label typed, step-up)", *_PREP)
_register("server.prepare_key_removal_requested", "Removal of the panel's root key asked for again (Owner)", *_PREP)
_register("server.prepare_cancelled", "Prepare of a server cancelled before its setup ran (Owner)", *_PREP)
_register(
    "remote.prepare_run",
    "Prepare step run on a server over SSH (host-key scan, or as root: baseline, setup, key removal)",
    "prepare_id", "step", "exit_status", "lost", "duration_ms",
)  # fmt: skip
_register(
    "server.prepare_finished", "Prepare of a server finished (ok or failed; a failure opens an alert)", *_PREP, "state",
    "failure", "result_status", "result_exit", "changed", "floor", "release_pin", "root_line_removed",
    "baseline_status", "baseline_exit", "baseline_changed",
    "app_status", "app_exit", "app_changed", "env_status", "env_exit",
    "env_changed", "sites_status", "sites_exit", "sites_changed",
    "harden_status", "harden_exit", "harden_changed", "report_signer", "report_signer_fingerprint",
)  # fmt: skip
_register(
    "server.prepare_key_left", "A prepared server still accepts the panel's root key (critical alert)", *_PREP, "cause"
)
# GAP 15, panel endpoints (deployments.endpoints): ids, fixed codes and the result line's typed fields only; never a
# value the server sent back, its backup path, stdin or an address.
_register(
    "server.endpoints_requested", "Panel endpoints of a server looked at or updated (Owner; an update: step-up)",
    "job_id", "action", "batch_id", "scope",
)  # fmt: skip
_register(
    "server.endpoints_finished", "Panel endpoints job finished (a failed update opens an alert)", "job_id", "action",
    "batch_id", "state", "failure", "result_status", "result_exit", "retagged", "untagged", "agent",
)  # fmt: skip
_register("servers.cost_updated", "Server cost edited", "fields")
_register("servers.maintenance_started", "Server put in maintenance", "window_id", "planned_end", "owner_reentry")
# the business source (observability O5): ids only; ``automatic`` when a server edit set or cleared it
_register(
    "client.business_source_changed",
    "Client's business source server changed (by hand, or with a server edit)",
    "server_id",
    "previous_server_id",
    "automatic",
)
_register("servers.maintenance_ended", "Server maintenance ended (by hand, or expired)", "window_id", "expired")
# report tokens (observability O2): the server and the tokens' public ids (their key ids) only, never a token
_register("report_token.issued", "Report token issued (shown once to an Owner)", "public_id")
_register("report_token.rotated", "Report token rotation started (the new token shown once)", "public_id", "replaces")
_register("report_token.revoked", "Report token revoked (by a person, or by the system)", "public_ids", "reason")
# alert limits (observability O3): the rule, the server for an override, and the limit values (numbers only)
_LIMIT_FIELDS = [f"{name}_{when}" for name in ("warning", "critical", "sustained") for when in ("before", "after")]
_register(
    "alert_rule.updated",
    "Alert limit changed (fleet value or a server's override)",
    "rule",
    "server_id",
    *_LIMIT_FIELDS,
)
_register(
    "alert_rule.cleared", "Alert limit override removed (the fleet value applies)", "rule", "server_id", *_LIMIT_FIELDS
)
# release links (phase 2 PR 2d): ids only, never a tag or a URL
_register("clients.pin_set", "Client pinned to a release", "release_id", "previous_release_id")
_register("clients.pin_cleared", "Client's release pin cleared", "previous_release_id")
_register("servers.ready_after_deploy", "Server moved to ready by a verified deployment", "deployment_id")
_register("servers.installed_set", "Installed release recorded on a server", "release_id", "previous_release_id")
_register("servers.installed_cleared", "Server's installed release cleared", "previous_release_id")

# --- feature packages (phase 3 PR 3d, the package part; record only: nothing is signed or delivered) ---------------
# Ids, versions, changed field names and catalog key lists; never a package's name or description, or a reason's text.
_register("features.package_created", "Feature package created", "version", "features")
_register(
    "features.package_changed",
    "Feature package edited (nobody is re-signed)",
    "version",
    "fields",
    "features_before",
    "features_after",
)
_register("features.package_archived", "Feature package archived", "version")
_register("features.package_restored", "Feature package restored", "version")
_register(
    "features.client_package_set",
    "Client's chosen package recorded (not delivered: no file is signed or sent)",
    "package_id",
    "package_version",
    "custom",
    "features",
    "previous_package_id",
    "previous_package_version",
    "previous_features",
    "reapplied",
    "reason_given",
    "delivered",
)

# --- the features signer (decision 36, design/signer.md §4): web records the request and the cancel; the worker chains
# the signer's own events (features.SignEvent). Ids, versions, key lists, fingerprints and the file's sha256; never a
# signature, a private key, a whole file or a reason's text. ``features.file_signed``'s ``support_whatsapp`` is what
# became of the client's support link ("included", "not_set" or "omitted_invalid"), and ``support_whatsapp_changed``
# whether that differs from the client's previous signed file (true or false); never the link (a join credential).
_register(
    "features.sign_requested",
    "Signing of a client's features set requested",
    "request_id",
    "kind",
    "features",
    "package_id",
    "package_version",
    "reason_given",
)
# The client's "Powered by Khatwa" switch (on the client; the signer writes it into the next file only when it is off).
_register(
    "features.powered_by_set",
    "Client's Powered by Khatwa signature switched",
    "powered_by_khatwa",
    "reason_given",
)
_register("features.sign_cancelled", "Features signing request cancelled (Owner)", "request_id", "kind")
_register(
    "features.file_signed",
    "Features file signed by the panel's signer",
    "request_id",
    "kind",
    "file_id",
    "version",
    "features",
    "expires_at",
    "package_id",
    "package_version",
    "fingerprint",
    "sha256",
    "risky",
    "support_whatsapp",
    "support_whatsapp_changed",
    "powered_by_khatwa",
    "approver_id",
)
_register("features.sign_refused", "Features signing refused by the signer", "request_id", "kind")
# A suspend's early approval (owner, 17 Dec; design/signer.md §5): a second Owner, never the requester, with a step-up
# (purpose features.suspend_approve). Web records it; the signer verifies it again before it signs early, and records
# one that does not verify (dropped; the hold runs on). Ids and the hold's start; never the approver's note.
_register(
    "features.suspend_approved",
    "Held suspension approved now by a second Owner",
    "request_id",
    "kind",
    "requester_id",
    "approver_id",
    "hold_started_at",
    "reason_given",
)
_register(
    "features.hold_approval_refused",
    "Early approval of a held suspension dropped by the signer (did not verify)",
    "request_id",
    "kind",
)
_register(
    "features.hold_started",
    "Risky features file held before signing (every Owner told)",
    "request_id",
    "kind",
    "features",
    "removed",
    "hold_minutes",
)
# the support link changed while a file was held: every Owner told; the hold keeps its end. Never the link.
_register(
    "features.hold_link_changed",
    "Support link changed in a held features file (every Owner told)",
    "request_id",
    "kind",
)
_register("features.client_hold_set", "Client put on features hold (host)", "reason")
_register("features.key_generated", "Features signing key generated (host)", "fingerprint", "state")
_register("features.key_retired", "Features signing key retired (host)", "fingerprint", "previous_state")
_register("features.key_external_added", "Verify-only features key added (host)", "fingerprint")
# P-ROT: the signed key-rotation file (design/signer.md §6.1, §6.2). Fingerprints and ids; never a key or a file.
_register(
    "features.rotation_requested",
    "Features key rotation requested for a client (host)",
    "request_id",
    "new_fingerprint",
)
_register(
    "features.rotation_signed",
    "Features key rotation file signed (active key), with its paired file (next key)",
    "request_id",
    "rotation_id",
    "file_id",
    "old_fingerprint",
    "new_fingerprint",
    "expires_at",
    "sha256",
)
_register("features.rotation_delivered", "Features key rotation file delivered", "rotation_id")
_register(
    "features.rotation_confirmed", "Features key rotation confirmed by the server", "rotation_id", "new_fingerprint"
)
_register("features.rotation_failed", "Features key rotation failed", "rotation_id", "file_id")
_register(
    "features.rotation_finished",
    "Features key rotation finished: the next key is active, the old one retired",
    "old_fingerprint",
    "new_fingerprint",
    "clients",
)

# features delivery (PR 3h; design/phase-3.md §3.6, §3.7): ids, versions, the file's sha256, the installer's parsed
# result (status, version, reason code); never the file, stdin or the installer's raw output.
_DLV = ("delivery_id", "file_id", "server_id", "version")
# GAP 7: a delivery of a Mac rotation's pair (``features rotate``) also names the rotation and the new key the
# installer reported trusting (a fingerprint).
_register("features.delivery_requested", "Features file delivery requested", *_DLV, "trigger", "rotation_id")
_register(
    "features.file_delivered", "Features file sent to a server (features install), with the installer's result", *_DLV,
    "sha256", "trigger", "state", "result", "installer_reason", "reported_status", "reported_version", "exit_status",
    "lost", "rotation_id", "reported_fingerprint",
)  # fmt: skip
_register("features.file_confirmed", "Features file confirmed by a server", *_DLV, "via", "file_state", "rotation_id")
_register(
    "features.file_mismatch", "Features file not confirmed: the server reported another file (critical)", *_DLV,
    "sha256", "reported_version", "reported_sha256", "rotation_id", "reported_fingerprint",
)  # fmt: skip
_register("features.file_renewed", "Features file renewed and confirmed (system)", *_DLV, "expires_at")
_register(
    "features.file_expired_unconfirmed", "Features file expired before it was confirmed: failed (system)", "file_id",
    "version", "expires_at",
)  # fmt: skip
_register("features.renewal_failed", "Features renewal delivery not confirmed (retried hourly)", *_DLV, "result")
_register(
    "features.renewal_requested", "Features renewal asked for from the host (features_renew)", "request_id", "via"
)
_register("features.mac_key_retired", "The owner's old (Mac) features key recorded as destroyed (host)", "fingerprint")
# GAP 7 (design/signer.md §6.6): an Owner uploads a Mac-signed rotation; every server of the client confirms it.
_register(
    "features.mac_rotation_checked",
    "Owner checked a Mac-signed key rotation before asking for the move (nothing stored)",
    "sha256",
    "old_fingerprint",
    "new_fingerprint",
)
_register(
    "features.mac_rotation_requested",
    "Owner uploaded a Mac-signed key rotation to move a client to the panel's key",
    "request_id",
    "rotation_id",
    "old_fingerprint",
    "new_fingerprint",
    "sha256",
    "expires_at",
    "features",
    "reason_given",
)
_register(
    "features.mac_rotation_confirmed",
    "Every server of the client confirmed the move to the panel's key",
    "rotation_id",
    "file_id",
    "new_fingerprint",
    "servers",
)
_register(
    "features.mac_rotation_failed",
    "Move to the panel's key failed: refused on every server, or expired before every server confirmed it",
    "rotation_id",
    "file_id",
    "cause",
    "servers_confirmed",
)

# --- releases: read from GitHub by polling, record only (decision 18) -----------------------------------------------
# Only ids, counts and field names: never a tag, a URL, error text or the token.
_register("release.poll", "Releases polled from GitHub", "new", "unchanged", "ignored", "alerts")
_register(
    "release.tag_moved", "A release tag now points at another commit (kept the first; alert)", "release_id", "fields"
)
_register("release.withdraw", "Release withdrawn", "release_id")
_register("release.restore", "Release restored", "release_id")
# The GHCR mirror (decision 34; releases.mirroring). The tag, the panel's registry paths and the digests are public
# facts of the release; never a credential, a URL, a response or skopeo's output.
_register("release.mirror_requested", "Mirror of a release into the registry requested", "release_id", "tag")
_register(
    "release.mirrored",
    "Release images mirrored into the registry by digest",
    "release_id",
    "tag",
    "repositories",
    "digests",
    "copied",
    "present",
    "skipped_clients",
    "verification",
)
# P10: a re-published release.json the mirror accepted (the platform's build-client changed ONE client, and the new
# pair verified with the pinned release key), and a new signature of the same release.json. Hashes and digests only.
_register(
    "releases.release_json_changed",
    "A re-published release.json accepted: one client added or replaced (signed with the release key)",
    "release_id",
    "tag",
    "old_sha256",
    "new_sha256",
    "slug",
    "change",
    "old_digests",
    "new_digests",
)
_register(
    "releases.release_json_resigned",
    "The same release.json with a new signature that verified with the release key",
    "release_id",
    "tag",
    "change",
    "old_sig_sha256",
    "new_sig_sha256",
)
# GAP 8b: a client's images rebuilt under the same version, mirrored under a derived tag and accepted by an Owner.
# Hashes, digests, the slug and the tags only; never the pair itself.
_register(
    "releases.client_rebuild_mirrored",
    "A client's rebuilt images mirrored under a derived tag, pending an Owner's acceptance",
    "release_id",
    "tag",
    "slug",
    "rebuild_id",
    "number",
    "derived_tag",
    "old_sha256",
    "new_sha256",
    "repositories",
    "old_digests",
    "new_digests",
)
_register(
    "releases.client_rebuild_accepted",
    "A client's rebuild accepted by an Owner: deploys send its release.json and pull the new digests",
    "release_id",
    "tag",
    "slug",
    "rebuild_id",
    "number",
    "derived_tag",
    "old_sha256",
    "new_sha256",
    "old_digests",
    "new_digests",
)
_register(
    "releases.client_rebuild_superseded",
    "A pending client rebuild superseded (a newer rebuild, or GitHub no longer serves its release.json)",
    "release_id",
    "tag",
    "slug",
    "rebuild_id",
    "number",
    "derived_tag",
)
_register(
    "release.mirror_refused",
    "Mirror of a release refused or failed (integrity: refused by a mirror rule; critical alert)",
    "release_id",
    "tag",
    "integrity",
    "repository",
    "digest",
)

# --- alerts and their messages (notifications, phase 3 PR 3a) --------------------------------------------------------
# The kind, severity and subject of an alert, and the channel, event and fixed error code of a message: never a text,
# a body, a recipient's address, the Telegram token or chat.
_register("alert.opened", "Alert opened", "kind", "severity", "subject_type", "subject_id")
_register("alert.escalated", "Open alert raised to a higher severity", "kind", "severity", "subject_type", "subject_id")
_register("alert.acknowledged", "Alert acknowledged", "kind", "severity")
_register("alert.resolved", "Alert resolved (its condition cleared)", "kind", "severity", "subject_type", "subject_id")
_register(
    "notification.failed", "Alert message not delivered after every attempt", "channel", "event", "attempts", "error"
)
_register("notification.told", "Inbox message written: work finished well", "kind", "subject_type", "subject_id")
_register("audit.anchor_queued", "Audit chain head queued for Telegram (the daily anchor)", "seq")
_register(
    "notification.test_queued", "Test message queued on each channel (host command send_test_messages)", "channels"
)

# --- the deploy engine (phase 3 PR 3f; design/phase-3.md §5.4) ------------------------------------------------------
# Ids, the tag, fixed codes and versions only: never the reason's text (``reason_given``), a step's output, stdin or
# the registry password. The ssh-worker's events come through deployments.DeployEvent, recorded by the default worker.
_D = ("job_id", "server_id", "tag")
_register(
    "deployment.requested", "Deployment requested (pre-checks passed; a dry-run follows)", *_D, "kind", "stage",
    "reason_given",
)  # fmt: skip
_register(
    "deployment.dry_run_finished", "Deployment dry-run finished", *_D, "state", "result", "exit_status", "lost",
    "recover", "unchanged", "changed_services",
)  # fmt: skip
_register("deployment.approved", "Deployment confirmed by its requester (typed, step-up)", *_D, "approval_rule")
_register(
    "deployment.second_approved",
    "Live deployment approved by a second person (typed, step-up)",
    *_D,
    "approval_rule",
    "dry_run_digest",
)
_register("deployment.run_requested", "Deployment run asked for", *_D)
_register("deployment.cancelled", "Deployment cancelled before its run", *_D, "previous_state")
_register("deployment.started", "Deployment run started on the server", *_D, "backup_unverified_no_agent")
_register(
    "deployment.finished", "Deployment run finished (or ended without a run)", *_D, "state", "result", "exit_status",
    "lost", "running_version", "changed_services",
)  # fmt: skip
_register(
    "deployment.pull_password_revoked", "Per-deploy registry pull password revoked (never the password)", *_D,
    "confirmed", "confirmed_by_deployment_id",
)  # fmt: skip
_register("deployment.verified", "Deployment verified against the reported version", *_D, "state", "expected",
          "reported")  # fmt: skip
_register("deployment.reconcile_requested", "Reconcile re-run of a lost or unclear deployment requested", *_D,
          "reconciles_id")  # fmt: skip
_register("deployment.reconciled", "Lost or unclear deployment settled from the reported version", *_D, "state",
          "result", "reported")  # fmt: skip
# GAP 11b (docs/design/first-gated-deploy.md): an Owner's first deploy of a fresh server with the client's features
# file. Ids, the file's version and sha256 only: never the file's bytes, its signature or a token.
_register(
    "deployment.first_gated_requested", "First deploy of a fresh server with its features file requested (Owner)", *_D,
    "file_id", "version", "sha256",
)  # fmt: skip
_register(
    "deployment.first_gated_finished", "Features file install after a first gated deploy finished", *_D, "file_id",
    "version", "sha256", "delivery_id", "state", "result", "file_state",
)  # fmt: skip

# --- crm: prospects (phase 4 PR C1; docs/design/crm.md §4.3) --------------------------------------------------------
# Ids, slugs and field NAMES only: never a prospect's name, a phone number, an email address, notes or a description.
# A refused reveal or duplicate check (the contact throttle) is recorded as refused with ``refusal`` "throttled".
_register(
    "crm.prospect_created", "Lead created", "assignee_id", "source", "stage", "contacts", "fields",
)  # fmt: skip
_register("crm.prospect_updated", "Lead edited", "fields")
_register(
    "crm.prospect_assigned", "Lead assigned, reassigned or unassigned", "assignee_id", "previous_assignee_id",
    "bulk", "followups_moved",
)  # fmt: skip
_register("crm.stage_changed", "Lead moved to another stage", "from_stage", "to_stage")
_register("crm.prospect_lost", "Lead marked lost", "reason", "from_stage", "description_given")
_register("crm.prospect_reopened", "Lost lead reopened", "to_stage")
_register("crm.contact_revealed", "Lead contact shown in clear (the field only)", "field")
# PR C6: the conversion to a client (§3). The client's id, whether the contact was copied and the stage it left; the
# client's own events (``clients.created``, ``clients.contact_added``) are recorded by fleet in the same transaction.
_register("crm.prospect_converted", "Lead converted to a client", "client_id", "contact_copied", "from_stage")
# PR C2: activities and follow-ups (§2.3, §2.4). Ids, kinds and flags only: never an activity's text or a follow-up's
# title. The target is the prospect.
_register("crm.activity_logged", "Activity or note logged on a lead", "activity_id", "kind")
_register("crm.followup_set", "Follow-up set on a lead", "followup_id", "assignee_id", "kind")
_register("crm.followup_done", "Follow-up done", "followup_id", "activity_id")
_register("crm.followup_rescheduled", "Follow-up rescheduled", "followup_id", "timed")
_register("crm.followup_cancelled", "Follow-up cancelled (automatic: the lead was marked lost)", "followup_id",
          "automatic")  # fmt: skip
# PR C7: the pipeline's settings (§4.3, pipeline.configure). One event per row changed (added, renamed, recoloured,
# (de)activated or moved): its slug, the NAMES of the fields changed and whether it was created; never a name. The
# target is the row (``stage``, ``lost_reason``, ``source``). §4.3 calls the slug ``key``, a detail name refused here.
_register("crm.stage_saved", "Pipeline stage added or edited", "slug", "fields", "created")
_register("crm.lost_reason_saved", "Lost reason added or edited", "slug", "fields", "created")
_register("crm.source_saved", "Lead source added or edited", "slug", "fields", "created")
# --- catalogs: the providers, regions and server plans a form offers (§6.2zk) ----------------------------------------
# One event per entry changed (a moved default is two): the list it is in and the NAMES of the fields changed; never an
# entry's name or a plan's price.
_register(
    "catalogs.entry_saved", "Catalog entry saved (provider, region, server plan, OS image or currency)",
    "list", "fields", "created",
)  # fmt: skip
# --- finance (design/finance.md §7.3; PR F1) ------------------------------------------------------------------------
# Ids, version numbers, a model name and whether a rate is set: NEVER an amount, a rate or a contract's free text
# (``audit.view`` holders are not finance readers). The end's reason stays on the contract (``reason_given``).
_register("finance.contract_created", "Contract recorded for a client", "client_id", "client_dates_changed")
_register(
    "finance.contract_version_created", "Contract version recorded (append-only)", "client_id", "contract_id", "version"
)
_register(
    "finance.commission_terms_set", "Commission terms recorded on a contract version", "version_id", "model",
    "has_rate", "from_settings",
)  # fmt: skip
_register("finance.contract_ended", "Contract end recorded", "client_id", "reason_given", "client_dates_changed")

# --- finance: the signed monthly report (design/finance.md §2, §7.3; PR F2) -------------------------------------------
# Ids, a period, a version, a hash, a fingerprint and a mark: NEVER an amount or a count from a report.
_register(
    "finance.monthly_report_accepted", "Monthly report accepted (signed by the server's trusted key)", "client_id",
    "server_id", "report_id", "period", "version", "supersedes_version", "payload_sha256", "check", "late",
    "candidate_id",
)  # fmt: skip
_register("finance.monthly_report_refused", "Monthly report refused (nothing of it kept)", "server_id", "period")
# a conflicting report of a held version (FQ12, decision 44): kept as a candidate until a person resolves the conflict
_register(
    "finance.monthly_report_candidate_kept", "Conflicting monthly report kept for a person to resolve", "client_id",
    "server_id", "candidate_id", "period", "version", "payload_sha256", "kept_payload_sha256",
)  # fmt: skip
_register(
    "finance.monthly_report_conflict_resolved", "Monthly report conflict resolved by a person", "client_id", "period",
    "version", "chosen", "report_id", "kept_payload_sha256", "candidate_payload_sha256", "chosen_payload_sha256",
    "invoiced",
)  # fmt: skip
# the platform's signed sales events (edtech-sales/1): only a key refusal and a conflict; ids, a seq and hashes, NEVER
# an amount. Ordinary accepted events are not audited: the sales table is their own append-only log.
_register("finance.sales_key_refused", "Sales events refused: the signing key is not trusted", "server_id")
_register(
    "finance.sales_candidate_kept", "Conflicting sales event kept for a person to resolve", "client_id", "server_id",
    "candidate_id", "seq", "event_id", "clash", "content_sha256", "kept_content_sha256",
)  # fmt: skip
_register(
    "finance.sales_totals_conflict", "Second sales totals report with the same time and other content: not kept",
    "client_id", "server_id", "period", "payload_sha256", "kept_payload_sha256",
)  # fmt: skip
# the daily learning documents (edtech-learning/1): ids, a day, a number and hashes, never a figure
_register("learning.key_refused", "Learning report refused: the signing key is not trusted", "server_id")
_register(
    "learning.conflict", "Second learning report with the same number and other content: not kept",
    "client_id", "server_id", "day", "revision", "content_sha256", "kept_content_sha256",
)  # fmt: skip
_register("learning.collection_changed", "Collecting a client's learning reports turned on or off", "enabled")
_register(
    "finance.report_key_presented", "Monthly report key presented by a server (stored pending)", "server_id",
    "fingerprint", "rotation",
)  # fmt: skip
_register(
    "finance.report_key_trusted",
    "Monthly report key trusted (by a person, or by the system from the server's own prepare)", "server_id",
    "fingerprint", "retired_fingerprints", "reason", "prepare_id",
)  # fmt: skip
_register("finance.report_key_retired", "Monthly report key retired", "server_id", "fingerprint")
_register(
    "finance.report_key_revoked", "Monthly report key revoked (its reports marked)", "server_id", "fingerprint",
    "reports_marked",
)  # fmt: skip
# server cost per month (PR F3): the month and how many rows were written, never an amount
_register("finance.cost_months_computed", "Server cost per month computed (beat or host command)", "month", "rows")

# --- finance: payments (design/finance.md §1.3, §7.3, §9.3; PR F4) ---------------------------------------------------
# Ids, the kind, the method and flags: NEVER an amount, a bank reference or a free text (the note and a reversal's
# reason stay on the payment). A confirmed possible duplicate is audited as a flag and a reason code.
_register(
    "finance.payment_recorded", "Payment recorded for a client", "payment_id", "client_id", "kind", "method",
    "has_reference", "duplicate_confirmed", "duplicate_reason", "purpose", "service", "has_fx_rate",
)  # fmt: skip
_register(
    "finance.refund_recorded", "Refund recorded for a client", "payment_id", "client_id", "kind", "method",
    "has_reference", "duplicate_confirmed", "duplicate_reason", "purpose", "service", "has_fx_rate",
)  # fmt: skip
_register(
    "finance.payment_reversed", "Payment reversed (a reversal row names it)", "payment_id", "reversed_payment_id",
    "client_id", "kind", "reversed_kind", "method", "reason_given", "purpose",
)  # fmt: skip
_register(
    "finance.payment_service_tagged", "The service a payment is for was said or corrected", "payment_id", "client_id",
    "service", "previous_service", "version",
)  # fmt: skip
_register(
    "finance.payment_purpose_tagged", "What a payment is for was classified or corrected", "payment_id", "client_id",
    "purpose", "previous_purpose", "version",
)  # fmt: skip
_register(
    "finance.payment_allocated", "Payment linked to an invoice it pays", "allocation_id", "payment_id", "invoice_id",
    "client_id", "number", "settled",
)  # fmt: skip
_register(
    "finance.payment_allocation_cancelled", "Link of a payment to an invoice cancelled (a new row names it)",
    "allocation_id", "cancelled_allocation_id", "payment_id", "invoice_id", "client_id", "number", "reason_given",
)  # fmt: skip

# --- expenses: the ledger, the vendor register and categories (ids and field names; never an amount, name or text) ----
_register(
    "finance.expense_recorded",
    "Company expense recorded",
    "expense_id",
    "vendor_id",
    "category_id",
    "month",
    "recurring",
    "lines",
)
_register(
    "finance.expense_reversed",
    "Company expense reversed (a reversal row names it)",
    "expense_id",
    "reversed_expense_id",
    "vendor_id",
    "category_id",
    "month",
    "recurring",
    "lines",
    "reason_given",
)
_register(
    "finance.expense_receipt_added",
    "Receipt added to a company expense",
    "expense_id",
    "receipt_id",
    "file_type",
    "size",
)
_register(
    "finance.expense_receipt_withdrawn",
    "Receipt of a company expense marked withdrawn (it is kept)",
    "expense_id",
    "receipt_id",
    "reason_given",
)
_register(
    "finance.payment_receipt_added",
    "Receipt added to a client's payment or refund",
    "payment_id",
    "client_id",
    "receipt_id",
    "file_type",
    "size",
)
_register(
    "finance.payment_receipt_withdrawn",
    "Receipt of a client's payment or refund marked withdrawn (it is kept)",
    "payment_id",
    "client_id",
    "receipt_id",
    "reason_given",
)
_register("finance.vendor_saved", "Vendor added or changed", "vendor_id", "created", "fields")
_register(
    "finance.expense_category_saved", "Expense category added or changed", "expense_category_id", "created", "fields"
)

# --- expenses: the partners (ids, field names, kinds, days; never an amount, a share, a name or a text) ---------------
_register("finance.partner_saved", "Partner added or changed", "partner_id", "created", "fields")
_register("finance.partner_shares_recorded", "Partners' default shares recorded", "partner_ids", "starts_on")
_register(
    "finance.partner_entry_recorded",
    "Partner contribution, loan or repayment recorded",
    "entry_id",
    "partner_id",
    "kind",
    "month",
)
_register(
    "finance.partner_entry_reversed",
    "Partner contribution, loan or repayment reversed (a reversal row names it)",
    "entry_id",
    "reversed_entry_id",
    "partner_id",
    "kind",
    "month",
    "reason_given",
)

# --- finance: Settings, invoices and credit notes (design/finance.md §1.2, §4, §7.3, §11; PR F5a) --------------------
# Ids, numbers, periods, hashes, codes and flags: NEVER an amount, a rate, a band or a free text (a void's reason, an
# adjustment's and a credit note's stay on their rows). The Settings change lists the changed field NAMES only.
_register("finance.settings_changed", "Finance settings changed (the field names only)", "fields")
_register(
    "finance.invoice_drafted", "Invoice draft built or rebuilt", "invoice_id", "client_id", "period", "rebuilt",
    "commission_line", "commission_notes",
)  # fmt: skip
_register(
    "finance.adjustment_added",
    "Adjustment added to an invoice draft",
    "adjustment_id",
    "client_id",
    "invoice_id",
    "service",
)
_register(
    "finance.invoice_issued", "Invoice issued (numbered; its snapshot's hash)", "invoice_id", "client_id", "number",
    "period", "snapshot_sha256", "report_id", "report_version", "confirmed_missing",
)  # fmt: skip
_register(
    "finance.invoice_voided", "Invoice voided (its number kept)", "invoice_id", "client_id", "number", "reason_kind"
)
_register(
    "finance.invoice_correction_found", "The month's newer numbers differ, or no longer differ, from an issued invoice",
    "correction_id", "invoice_id", "client_id", "number", "period", "differs", "report_id", "report_version",
    "sales_totals_id",
)  # fmt: skip
_register(
    "finance.invoice_correction_closed", "Correction of an issued invoice settled or dismissed", "correction_id",
    "closing_id", "invoice_id", "client_id", "number", "period", "outcome",
    "reason_given",
)  # fmt: skip
_register(
    "finance.credit_note_issued", "Credit note issued against an invoice", "credit_note_id", "number", "invoice_id",
    "invoice_number", "snapshot_sha256",
)  # fmt: skip
_register("finance.invoice_overdue", "Invoice overdue (its due date passed)", "invoice_id", "client_id", "number")

# a service charge (design/finance.md §4.6): ids and codes, NEVER its amount, its quantity, the source's reference or
# the reversal's reason (it stays on its row)
_register(
    "finance.charge_recorded", "Service charge recorded for a client's next invoice", "charge_id", "client_id",
    "service", "kind", "source",
)  # fmt: skip
_register(
    "finance.charge_reversed", "Service charge reversed before it was invoiced", "charge_id", "reversal_id",
    "client_id", "service", "kind", "reason_given",
)  # fmt: skip

# --- finance: invoice delivery by email (design/finance.md §4.4, §7.3; PR F9) -----------------------------------------
# The number and the contact's id: NEVER the address (a client contact is personal data, decision 20), never an amount.
# Recorded as two events, as a deployment is: the record written before the email goes out, then how it went.
_F9 = ("send_id", "invoice_id", "client_id", "number", "credit_note_number", "contact_id")
_register("finance.invoice_send_started", "Invoice or credit note email started (recorded before it goes out)", *_F9)
_register("finance.invoice_sent", "Invoice or credit note emailed to a client contact (or failed)", *_F9, "result")
# --- finance: the monthly exchange rates (design/finance.md §1.7, §6.3, §7.3; PR F8) ---------------------------------

_register(
    "finance.fx_rate_set",
    "Exchange rate entered for a month (never the rate)",
    "fx_rate_id",
    "replaced_id",
    "month",
    "from_currency",
    "to_currency",
)

# --- finance: the suspension proposal (design/finance.md §5, §7.3; PR F6) ---------------------------------------------
# Ids, the number and day counts: NEVER an amount, and never the dismissal's reason (free text, kept on its row).
_register(
    "finance.suspension_proposal_opened", "Suspension proposal raised to the Owners (an invoice long overdue)",
    "invoice_id", "client_id", "number", "days_overdue", "alert_id",
)  # fmt: skip
_register(
    "finance.suspension_proposal_dismissed", "Suspension proposal dismissed by an Owner", "invoice_id", "client_id",
    "number", "alert_id", "dismissal_id", "returns_on",
)  # fmt: skip

# --- a client's domain on Cloudflare (decision 50) -------------------------------------------------------------------

_register("domain.requested", "Cloudflare step requested", "client_id", "domain", "step")
_register("domain.zone_added", "Domain added to (or found on) Cloudflare", "client_id", "domain", "created")
_register(
    "domain.record_written", "DNS record written", "client_id", "domain", "record", "record_type", "proxied", "change"
)
_register("domain.ssl_strict", "SSL mode set to Full (strict)", "client_id", "domain")
_register("domain.real_ip_confirmed", "Server's real-IP setup confirmed", "client_id", "domain", "server_id")
_register("domain.failed", "Cloudflare step failed", "client_id", "domain", "step", "error")
# the connection test (Owners): its result is a fixed code, never Cloudflare's words
_register("cloudflare.test_requested", "Cloudflare connection test requested")
_register("cloudflare.tested", "Cloudflare connection tested", "result")

# --- onboarding wizard (W-1) ---------------------------------------------------------------------------------------
# Ids, the step name and field NAMES only: never a typed value, a colour, a name or an uploaded file's bytes.
_register("onboarding.started", "Onboarding wizard started for a client", "client_id")
_register("onboarding.step_kept", "Onboarding wizard left at a step", "step")
_register("onboarding.brand_saved", "Brand step saved", "step", "fields", "problem_fields")
_register("onboarding.brand_completed", "Brand step finished", "step")
_register("onboarding.asset_uploaded", "Logo or icon uploaded", "step", "role", "suffix", "size")
_register("onboarding.asset_removed", "Logo or icon removed", "step", "role")
_register("onboarding.brand_downloaded", "Brand files downloaded", "step")

# --- the sealed env backup vault (R27) ------------------------------------------------------------------------------
# Ids, the version number, the ciphertext's sha256 and size: never any part of a file.
_ENV_COPY = ("copy_id", "client_id", "server_id", "number", "sha256", "size")
_register("env_backup.uploaded", "Sealed env recovery copy uploaded", *_ENV_COPY)
_register("server.env_copy_fetched", "Sealed env recovery copy fetched by the panel", *_ENV_COPY)
_register("env_backup.downloaded", "Sealed env recovery copy downloaded", *_ENV_COPY)
_register("env_backup.drill_recorded", "Restore drill result recorded", *_ENV_COPY, "result", "performed_on")

# --- a client's brand edit (W-2) ------------------------------------------------------------------------------------
# Ids, field NAMES, picture roles, git shas, the branch, the PR number and the guard's status line: never a brand
# value, a name, a colour or a file's bytes.
_register("brand_edit.requested", "Brand edit asked for a client", "client_id")
_register("brand_edit.base_read", "Client's current brand read from the platform", "base", "roles")
_register("brand_edit.saved", "Brand edit saved", "fields", "problem_fields")
_register("brand_edit.asset_uploaded", "Replacement logo or icon uploaded", "role", "suffix", "size")
_register("brand_edit.asset_reverted", "Replacement logo or icon dropped", "role")
_register("brand_edit.previewed", "Brand edit's before and after shown", "fields", "roles", "files")
_register("brand_edit.confirmed", "Brand edit confirmed (step-up)", "fields", "files")
_register("brand_edit.cancelled", "Brand edit cancelled")
_register("brand_edit.pushed", "Brand edit pushed to the platform (one commit)", "branch", "commit", "base", "files")
_register("brand_edit.pr_opened", "Brand edit's pull request opened", "pr")
_register("brand_edit.status_seen", "Platform guard's status seen", "pr", "head", "state", "description", "creator")
_register(
    "brand_edit.rebuilt", "Brand edit rebuilt on the platform's new main", "old_pr", "pr", "branch", "commit", "base"
)
_register("brand_edit.merged", "Brand edit merged", "pr", "merge", "head", "by_person")
_register("brand_edit.refused", "Brand edit stopped or refused", "reason", "stage", "pr", "branch", "error", "closed")

# --- the provider, read only (decision 49): a person asked for a fresh read; no detail at all -------------------------
_register("provider.refresh_requested", "Fresh read of the Contabo servers requested")
# aireviewer (decision 52): each write is recorded as started, then done or failed. Never a key or its value: a client
# key is named by the service's id of it (credential_ref). Targets are the panel's client.
_register(
    "aireviewer.tenant_linked",
    "Client set up on the AI Speaking Reviewer",
    "phase",
    "remote_ref",
    "adopted",
    "pool_minutes",
    "default_student_minutes",
    "cycle_day",
)
_register(
    "aireviewer.tenant_updated",
    "AI Speaking Reviewer plan changed",
    "phase",
    "remote_ref",
    "pool_minutes",
    "default_student_minutes",
    "cycle_day",
    "status",
    "previous_pool_ms",
    "previous_student_ms",
    "previous_cycle_day",
    "previous_status",
    "prosody_enabled",
    "previous_prosody",
)
_register("aireviewer.key_issued", "AI Speaking Reviewer credential issued", "phase", "remote_ref", "credential_ref")
_register("aireviewer.key_revoked", "AI Speaking Reviewer credential revoked", "phase", "remote_ref", "credential_ref")
_register(
    "aireviewer.extra_decided",
    "Extra speaking minutes approved or rejected",
    "phase",
    "remote_ref",
    "request_ref",
    "decision",
    "duration_ms",
)
# A plan or a list of packs carries prices: the event says that it changed, never an amount.
_register(
    "aireviewer.plan_recorded",
    "AI Speaking Reviewer subscription recorded",
    "phase",
    "remote_ref",
    "kind",
    "pool_minutes",
    "starts_on",
    "minutes_set",
    "cycle_day",
)
_register(
    "aireviewer.packs_replaced",
    "Extra-minute packs of a client changed",
    "phase",
    "remote_ref",
    "from_version",
    "pack_count",
)
# The Money tab's numbers, the standard plan and the default pack (decision 57): which of them changed, never an amount.
_register("aireviewer.settings_changed", "Khatwa AI report settings changed", "version", "starts_on", "changed")
# the providers behind it (decision 57): never a budget's amount, a key or the service's words
_register("aireviewer.budget_set", "AI provider budget changed", "provider", "budget_version", "cleared")
# a prepaid provider's wallet: never an amount or the note (the expense names the vendor and the month)
_register("aireviewer.wallet_topped_up", "AI provider topped up", "provider", "wallet_version", "expense_id")
_register("aireviewer.wallet_reconciled", "AI provider balance reconciled", "provider", "wallet_version", "differs")
# the service's own runtime settings: which of them changed, never a value (some are prices)
_register(
    "aireviewer.service_settings_changed",
    "Khatwa AI service settings changed",
    "phase",
    "from_version",
    "settings_version",
    "changed",
)
_register("aireviewer.provider_tested", "AI provider connection tested", "provider", "phase", "works")

# --- video billing (video): ids, versions and the kind of plan, never a price, a markup or a limit --------------------
_register("video.library_linked", "Video library linked to a client", "library_ref", "version")
_register("video.library_unlinked", "Video library unlinked from a client", "library_ref", "version")
_register("video.library_job_requested", "Video library asked for at the video service", "job_id", "action")
_register(
    "video.library_job_finished",
    "Video library request answered (an unsure result opens an alert)",
    "job_id",
    "action",
    "state",
    "failure",
    "library_ref",
    "differed_before",
    "differs",
)
_register(
    "video.plan_recorded",
    "Client's video plan recorded",
    "version",
    "mode",
    "drm_tier",
    "gpu_allowed",
    "starts_on",
    "reason",  # why a plan has no margin: a code of a closed list (video.models.NoMarginReason), never the note
)
_register("video.extra_usage_recorded", "Client's GPU minutes typed for a month", "month", "version")
_register("video.rates_recorded", "Video service cost list recorded", "version", "starts_on")
_register(
    "video.prices_recorded", "Video selling price list recorded", "version", "starts_on", "reason", "no_margin_items",
)  # fmt: skip

# --- panel self-update (R1, decision 53) ----------------------------------------------------------------------------
# Commits, the rule, ids and the host's own result word. Never the written reason, a log line or a setting's name.
_UPDATE = ("from_commit", "to_commit", "rule")
_register("panel.update_preview_requested", "Panel update: check asked for", "to_commit")
_register("panel.update_preview_finished", "Panel update: check answered", "to_commit", "from_commit", "host_result")
_register("panel.update_requested", "Panel update asked for (step-up)", *_UPDATE, "reason_given")
_register("panel.update_approved", "Panel update approved by a second Owner", *_UPDATE, "requester_id", "approver_id")
_register("panel.update_cancelled", "Panel update cancelled", *_UPDATE)
_register("panel.update_expired", "Panel update expired", *_UPDATE)
_register("panel.update_dispatched", "Panel update handed to the server", *_UPDATE)
_register("panel.update_finished", "Panel update run by the server", *_UPDATE, "host_result", "dispatcher_sha256")
_register("panel.update_refused", "Panel update refused or unanswered", *_UPDATE, "host_result", "dispatcher_sha256")

# --- data export (decision 56) ----------------------------------------------------------------------------------------
# every attempt, refused ones too: the dataset, the filters as codes and ids, the row count and the file's sha256,
# NEVER a value from a row
_register(
    "reports.exported",
    "A report downloaded as an Excel file, or refused",
    "report",
    "language",
    "filter_period",
    "filter_from",
    "filter_to",
    "filter_client",
    "sheets",
    "sha256",
)
_register(
    "exports.created",
    "A data file exported, or an export refused",
    "dataset",
    "format",
    "language",
    "filter_client",
    "filter_period",
    "filter_status",
    "filter_stage",
    "filter_kind",
    "filter_include_archived",
    "filter_from",
    "filter_to",
    "filter_vendor",
    "filter_category",
    "filter_service",
    "filter_recurring",
    "filter_paid_from",
    "filter_names",  # of a dataset whose filters may hold a person's own text: which were given, never a value
    "row_count",
    "sha256",
)
