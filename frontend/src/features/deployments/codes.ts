import type { Severity } from "@/components/ui/severity";
import { translate, type Language, type MessageKey } from "@/i18n/core";
import { deployCodeAr, FIRST_NO_AGENT_AR, STATE_AR, STEP_AR, STEP_STATUS_AR, WARNING_AR } from "@/i18n/deployCodes";
import { en } from "@/i18n/en";

/**
 * Every code the deploy engine can answer or record, in plain words: one map, read by the deploy screen only. A test
 * (codes.test.ts) reads backend/deployments/prechecks.py, exitmap.py and services.py, and the ssh-worker's refusals in
 * backend/remote/, and fails when a code there has no sentence here.
 */

/**
 * The pre-checks' warnings (backend deployments.prechecks WARNINGS): a deployment with one goes ahead, and the deploy
 * dialog shows it on the server it concerns (the client's deployments answer, `server_warnings`).
 */
export const WARNING_TEXT: Record<string, string> = {
  backup_unverified_no_agent:
    "This server has no monitoring agent yet, so the panel cannot see its nightly backups. deploy.sh takes its own " +
    "backup before it changes anything.",
  prepare_unfinished:
    "Preparing this server stopped after the setup, so the app folder, its env files or its sites may be missing. " +
    "Run Prepare again first, unless someone finished it by hand.",
};

/** Why a deployment was refused or stopped before anything ran on the server (or why a request was not accepted). */
export const REFUSAL_TEXT: Record<string, string> = {
  // the client (decision 23)
  client_archived: "The client is archived: it gets no deployments.",
  client_suspended: "The client is suspended: it gets no deployments until it is active again.",
  support_ended_policy_stop: "The client's support has ended and its contract says to stop updates.",
  // the person
  permission_denied: "You do not hold the deploy permission for this client's stage.",
  reader_required: "You also need to be able to see clients and servers to deploy.",
  // a live client: the signed release and the second approval (decision 55)
  release_not_signed: "A live client only receives a release whose signed release.json the panel verified.",
  server_release_unverified:
    "The server did not confirm that it checked the signed release: pin the release key on it before deploying to a live client.",
  self_approval: "You asked for this deployment. Another person must approve it.",
  dry_run_mismatch: "The plan you approve is not this deployment's dry-run.",
  approver_required: "Another person who can approve deployments must approve this; only an Owner may deploy alone.",
  approver_not_eligible: "The approver can no longer approve this deployment.",
  live_gate_closed:
    "This client is marked live but has no go-live record, so it cannot be deployed to. Nothing is confirmed or run.",
  reconcile_needs_live_deploy:
    "This deployment started before the client went live and had no live approval, so it cannot be re-run. Finish it " +
    "by hand and request a new live deployment.",
  // the go-live transition (UAT to Live)
  already_live: "This client is already live.",
  golive_client_not_active: "Only an active client can go live.",
  golive_no_server: "The client has no server in service, so it cannot go live.",
  golive_server_unproven:
    "A server of this client has no verified deployment of its installed release with a signed release.json that the " +
    "server itself checked. Deploy a signed release to it in UAT first.",
  offsite_backup_missing:
    "A server of this client has no successful off-site backup in the last 26 hours. An Owner may go live anyway with a " +
    "written reason.",
  golive_running: "Go-live is already running for this client: its servers are removing the demo data.",
  servers_changed: "The client's servers changed while the demo data was being removed. Ask for go-live again.",
  not_requester: "Only the person who requested this deployment may confirm it or start its run.",
  // the release
  release_not_available: "This release is withdrawn, under an integrity alert, a pre-release, or not a plain vX.Y.Z tag.",
  release_not_mirrored: "This release is not in the panel's registry yet: mirror it first.",
  release_not_built_for_client: "This release has no images built for this client in the panel's registry.",
  // no longer raised (decision 39): kept because past deployments or audit rows may carry it
  release_not_staging_verified: "Verify this release on the internal staging client first.",
  above_pin: "This release is above the release the client is pinned to.",
  unknown_release: "That release does not exist.",
  // the server
  server_not_of_client: "That server does not belong to this client.",
  server_archived: "The server is archived or decommissioned.",
  server_state: "The server is not in service (provisioned, ready or in maintenance) or has no address.",
  host_key_not_pinned: "The server's SSH host key is not recorded yet.",
  host_hold: "The server's address or host key changed less than an hour ago: SSH waits until the hold ends.",
  no_ssh_key: "The server has no SSH key for deployments yet.",
  unknown_server: "That server does not exist.",
  invalid_servers: "Choose 1 to 10 different servers.",
  version_unknown: "The panel does not know which version this ready server runs. Record its installed release first.",
  same_version: "The server already runs this release (and has no accepted client rebuild of it to receive).",
  downgrade: "The server runs a newer release. Deploying an older one is not allowed (deploy.sh has no downgrade guard yet).",
  server_down: "The outside probe says the server is down.",
  backup_stale: "The server has no successful nightly backup in the last 26 hours.",
  features_file_not_confirmed:
    "This release gates modules, and the client has no confirmed features file with 10 or more days left.",
  // the first deploy of a fresh server with the client's features file (GAP 11b)
  // one code, three doors: a fresh server with its features file, a live deploy without a second person, and going
  // live without an off-site backup
  owner_required:
    "Only an Owner may do this: deploy a fresh server with its features file, deploy to a live client without a second " +
    "person, or go live without a recent off-site backup.",
  first_gated_not_needed: "This release gates no module, so its first deploy needs no features file. Request a plain deployment.",
  not_fresh:
    "This server is not fresh: it runs, ran or was sent a release or a features file, or its dry-run did not say it " +
    "is fresh. A first deploy with a features file is only for a server that has never run a release. Use the " +
    "normal deploy; the features file is then delivered as usual.",
  first_gated_file_not_shippable:
    "The client has no features file that can ship with a first deploy: its newest file must be signed by the " +
    "active key, not failed, superseded or a key rotation's, not a suspension, with 10 or more days left.",
  client_busy: "Another deployment of this client is already in progress.",
  server_busy: "Another deployment on this server is already in progress.",
  // the confirmation and the run
  wrong_state: "This deployment is no longer at that step. The page has been refreshed.",
  expired: "The dry-run is more than 30 minutes old. Request the deployment again.",
  confirmation_mismatch: "Type the client's slug exactly to confirm.",
  reconcile_busy: "A reconcile of this deployment is already running.",
  not_found: "This deployment, client or release no longer exists.",
  // the ssh-worker's re-check before it connects (ARCHITECTURE.md §3)
  requester_inactive: "The requester's account is no longer active, so the run was not started.",
  requester_not_enrolled: "The requester has no authenticator enrolled, so the run was not started.",
  requester_session_ended:
    "The requester's session ended before the run was picked up (signed out, or idle too long), so it was not started.",
  approval_missing: "The deployment had no approval when the run was picked up, so it was not started.",
  worker_error: "The worker stopped on an error. Nothing is assumed about what happened.",
  // the SSH channel (remote)
  not_ssh_worker: "The deployment was sent to the wrong worker. Nothing ran.",
  server_not_found: "The server no longer exists.",
  address_not_public: "The server's address is not a public address.",
  no_key: "The server has no usable SSH key.",
  bootstrap_key_expired: "The server's one-time bootstrap key has expired.",
  host_key_unknown: "The server's SSH host key is not recorded.",
  host_key_mismatch: "The server presented a different SSH host key than the one recorded. Nothing ran; an alert was raised.",
  release_not_found: "The release no longer exists.",
  release_not_deployable: "The release can no longer be deployed.",
  invalid_version: "The release's tag is not a plain vX.Y.Z version.",
  release_json_mismatch: "The release's stored release.json does not match its recorded checksum, so it was not sent. Nothing ran.",
  invalid_slug: "The client's slug is not valid for the server command.",
  invalid_domain: "The client's domain is not valid for the server command.",
  invalid_command: "The server command was not valid.",
  invalid_mode: "The server command was not valid.",
  invalid_password: "The registry password could not be passed to the server.",
  key_unreadable: "The server's SSH key could not be read.",
  job_not_found: "The SSH worker could not find the job it was asked to run.",
  values_changed: "The panel's own values changed after the update was confirmed.",
  bad_key: "The server's SSH key could not be used.",
  auth_refused: "The server refused the SSH key.",
  timeout: "The server did not answer in time.",
  unreachable: "The server could not be reached.",
};

/** The registry's refusals arrive as `registry_<code>` (remote.deploy_jobs): nothing ran. */
export const REGISTRY_TEXT: Record<string, string> = {
  not_ssh_worker: "the deployment was sent to the wrong worker",
  not_configured: "the panel's registry is not configured",
  auth_dir_missing: "the registry's password store is missing",
  invalid_slug: "the client's slug cannot name a registry account",
  reserved_slug: "the client's slug is reserved",
  client_not_found: "the client no longer exists",
  login_not_ready: "the registry did not accept the new pull password in time",
  revoke_not_confirmed: "the registry could not confirm a password was revoked",
  base_config_invalid: "the registry's configuration is not valid",
};

export interface ResultInfo {
  text: string;
  /** The alert the result raises (WORKFLOWS.md §2.5); none for a dry-run that passed. */
  severity: Severity | null;
}

/** deploy.sh's result, mapped by its exit code (deployments.exitmap; WORKFLOWS.md §2.5), and the settled results. */
export const RESULT_TEXT: Record<string, ResultInfo> = {
  dry_run_ok: { text: "The dry-run passed: deploy.sh's plan is below.", severity: null },
  deployed: { text: "deploy.sh deployed the release.", severity: "info" },
  unchanged: { text: "The release was already running. deploy.sh verified it; nothing was switched.", severity: "info" },
  updated_images: {
    text: "The same version runs with the client's rebuilt website and dashboard images: deploy.sh pulled and started them.",
    severity: "info",
  },
  // a same-version deploy of an accepted client rebuild (GAP 8b)
  rebuild_images_unchanged: {
    text: "The dry-run says no image would change: the server already runs the rebuilt website and dashboard images.",
    severity: "warning",
  },
  deploy_script_too_old: {
    text:
      "The dry-run did not say which images would change. This server's deploy.sh is too old to pick up rebuilt " +
      "images; re-run the v1.3.0 setup (or the server already runs these images).",
    severity: "warning",
  },
  rebuild_not_delivered: {
    text:
      "deploy.sh answered unchanged, so the rebuilt images were not delivered. This server's deploy.sh is too old to " +
      "pick up rebuilt images; re-run the v1.3.0 setup (or the server already runs these images).",
    severity: "warning",
  },
  same_version_check: {
    text: "The signed release names another backend image than the one running (exit 11). Nothing changed; tell the developer.",
    severity: "warning",
  },
  lock_busy: { text: "Another run held the server's deploy lock (exit 3). Nothing changed.", severity: "warning" },
  bad_arguments: { text: "deploy.sh refused its arguments (exit 2, a panel bug). Nothing changed.", severity: "warning" },
  preflight: { text: "deploy.sh's preflight failed (exit 4). Nothing changed.", severity: "warning" },
  backup: { text: "The pre-deploy backup failed (exit 10). Nothing changed.", severity: "critical" },
  images: { text: "The images, the registry password or the labels failed (exit 11). Nothing changed.", severity: "warning" },
  pre_switch_check: {
    text: "The database, Redis or Django's deploy check failed before the switch (exit 12). Nothing changed.",
    severity: "warning",
  },
  migration_gate: { text: "The migration gate blocked the release (exit 13). Nothing was migrated.", severity: "warning" },
  migrate: {
    text: "The migration failed (exit 14). The old version still runs; some compatible migrations may be applied.",
    severity: "warning",
  },
  features_gate: { text: "The features guard refused the release (exit 15). Nothing changed.", severity: "critical" },
  rolled_back: { text: "The new version failed its checks and was rolled back (exit 20). The previous version runs.", severity: "warning" },
  rollback_failed: {
    text: "The rollback failed, or there was no previous version (exit 21). What runs is unknown: a person must check.",
    severity: "critical",
  },
  dispatcher_refused: { text: "The server's dispatcher refused the command (exit 126). Nothing changed.", severity: "critical" },
  interrupted: { text: "The run was interrupted before the switch (exit 130). Nothing changed.", severity: "warning" },
  interrupted_after_switch: {
    text: "The run was interrupted after the switch (exit 130). What runs is unknown until reconciled.",
    severity: "critical",
  },
  lost: { text: "The SSH session was lost. What runs is unknown until reconciled.", severity: "critical" },
  no_result: { text: "No result came back. What runs is unknown until reconciled.", severity: "critical" },
  result_disagrees: {
    text: "deploy.sh's result line disagrees with its exit code. What runs is unknown until reconciled.",
    severity: "critical",
  },
  unexpected_exit: { text: "deploy.sh ended with an unexpected exit code. What runs is unknown until reconciled.", severity: "critical" },
  worker_error: { text: "The worker stopped on an error. Nothing is assumed about what happened.", severity: "critical" },
  unfinished_switch: {
    text: "The dry-run found an earlier switch that never finished. Reconcile that deployment before a new one.",
    severity: "warning",
  },
  succeeded_unrecorded: { text: "Reconciled: the server reports the target version, steadily.", severity: "info" },
  not_switched_or_rolled_back: {
    text: "Reconciled: the server reports the version it ran before (never switched, or rolled back).",
    severity: "warning",
  },
};

/** The states exitmap maps a run to; a reconcile re-run records `rerun_<state>` on the deployment it settled. */
export const MAPPED_STATE_TEXT: Record<string, string> = {
  succeeded: "deployed",
  succeeded_with_warning: "deployed, with a warning",
  unchanged: "already running",
  failed_nothing_changed: "failed, nothing changed",
  blocked_by_migration_gate: "blocked by the migration gate",
  failed_after_migrate: "failed after migrating",
  rolled_back: "rolled back",
  needs_human: "needs a person",
  unknown: "unknown",
};

/** One plain sentence for any code the engine records or answers. Unknown codes are shown as they are, never hidden. */
export function describeCode(code: string): string {
  if (!code) return "";
  if (Object.hasOwn(REFUSAL_TEXT, code)) return REFUSAL_TEXT[code]!;
  if (Object.hasOwn(RESULT_TEXT, code)) return RESULT_TEXT[code]!.text;
  if (code.startsWith("registry_")) {
    const rest = code.slice("registry_".length);
    return `The registry refused before anything ran: ${Object.hasOwn(REGISTRY_TEXT, rest) ? REGISTRY_TEXT[rest] : rest.replaceAll("_", " ")}.`;
  }
  if (code.startsWith("rerun_")) {
    const rest = code.slice("rerun_".length);
    return `Settled by a reconcile re-run: ${Object.hasOwn(MAPPED_STATE_TEXT, rest) ? MAPPED_STATE_TEXT[rest] : rest.replaceAll("_", " ")}.`;
  }
  return `Refused or stopped: ${code.replaceAll("_", " ")}.`;
}

/** `describeCode` in the reader's language. */
export function describeCodeIn(code: string, language: Language): string {
  return (language === "ar" && deployCodeAr(code)) || describeCode(code);
}

/** What a state means, a step's name and how it ended, in the reader's language. */
export const stateIn = (state: string, language: Language): string => (language === "ar" && STATE_AR[state]) || STATE_INFO[state]?.text || "";
export const stepIn = (step: string, language: Language): string => (language === "ar" && STEP_AR[step]) || STEP_LABELS[step] || step;
export const stepStatusIn = (status: string, language: Language): string => (language === "ar" && STEP_STATUS_AR[status]) || STEP_STATUS_TEXT[status] || status;

/** The no-agent warning on a first deploy (the server has no recorded version): no safety copy is taken, so none is promised. */
const FIRST_NO_AGENT = "This server has no monitoring agent yet, so the panel cannot see its nightly backups. This is its first deploy, so no backup is taken before it.";

/** A pre-check warning in the reader's language; `first` on a server's first deploy. */
export function warningIn(code: string, language: Language, first = false): string {
  if (first && code === "backup_unverified_no_agent") return language === "ar" ? FIRST_NO_AGENT_AR : FIRST_NO_AGENT;
  return (language === "ar" && WARNING_AR[code]) || WARNING_TEXT[code] || `Pre-check warning: ${code.replaceAll("_", " ")}.`;
}

/**
 * One plain sentence, in `language`, for a `failure_code` of go-live's demo purge (the go-live answer's `demo_purge`
 * and each of its servers; backend deployments.purge and golive). The sentences are `purge.code.*` in src/i18n: apart
 * from the maps above, which speak of a deployment. A server's own reason passes through the backend as it is (any
 * `[a-z0-9_]{1,40}`), so one with no sentence here reads as the general one, with the code in it.
 */
export function describePurgeCode(code: string, language: Language): string {
  if (!code) return "";
  const key = `purge.code.${code}`;
  return Object.hasOwn(en, key) ? translate(language, key as MessageKey) : translate(language, "purge.code.unlisted", { code });
}

export type StateTone = "waiting" | "running" | "good" | "warning" | "bad" | "neutral";

export interface StateInfo {
  label: string;
  tone: StateTone;
  /** What the state means, and what happens next. */
  text: string;
}

/** Every Deployment.State (backend deployments/models.py). Final = nothing more happens to it by itself. */
export const STATE_INFO: Record<string, StateInfo> = {
  dry_running: { label: "Dry-run", tone: "running", text: "The pre-checks passed. The dry-run is running on the server: nothing changes there." },
  awaiting_confirmation: { label: "Awaiting confirmation", tone: "waiting", text: "The dry-run passed. Confirm within 30 minutes of it, or the deployment expires." },
  approved: { label: "Confirmed", tone: "waiting", text: "Confirmed. Start the run within the same 30 minutes." },
  queued: { label: "Queued", tone: "waiting", text: "The run is queued for the SSH worker." },
  running: { label: "Running", tone: "running", text: "deploy.sh is running on the server. Each step shows as it arrives." },
  verifying: { label: "Verifying", tone: "running", text: "deploy.sh finished. The panel waits up to 10 minutes for the server to report the expected version." },
  unknown: { label: "Unknown", tone: "bad", text: "Nothing confirms what runs on the server. The panel watches its reports; you can reconcile." },
  needs_human: { label: "Needs a person", tone: "bad", text: "What runs on the server is unclear. Check it (BREAK_GLASS.md §3), or reconcile." },
  dry_run_failed: { label: "Dry-run failed", tone: "bad", text: "The dry-run did not pass. Nothing changed on the server." },
  cancelled: { label: "Cancelled", tone: "neutral", text: "Cancelled before the run. Nothing changed on the server." },
  expired: { label: "Expired", tone: "neutral", text: "Not confirmed or run within 30 minutes of the dry-run. Nothing changed on the server." },
  failed_nothing_changed: { label: "Failed, nothing changed", tone: "bad", text: "The run stopped before the switch. The server runs what it ran before." },
  blocked_by_migration_gate: { label: "Blocked by the migration gate", tone: "bad", text: "The migration gate stopped the release. Nothing was migrated or switched." },
  failed_after_migrate: { label: "Failed after migrating", tone: "bad", text: "The migration failed. The old version runs; some compatible migrations may be applied." },
  verified: { label: "Deployed", tone: "good", text: "Deployed and verified: the server reports the new version." },
  verified_rolled_back: { label: "Rolled back", tone: "warning", text: "The new version failed and was rolled back. The server reports the previous version." },
  degraded: { label: "Verify failed", tone: "bad", text: "deploy.sh finished, but the server did not report the expected version within 10 minutes." },
  reconciled: { label: "Reconciled", tone: "neutral", text: "Settled from the server's own reports, or by a reconcile re-run." },
  closed: { label: "Closed", tone: "neutral", text: "This reconcile's dry-run found nothing to re-run. It closed with what the server reports." },
};

/** The states nothing moves on its own: the page stops polling there. */
export const FINAL_STATES = new Set([
  "dry_run_failed", "cancelled", "expired", "failed_nothing_changed", "blocked_by_migration_gate", "failed_after_migrate",
  "verified", "verified_rolled_back", "degraded", "reconciled", "closed",
]);

/**
 * Refusals the ssh-worker's claim records without an alert (deployments.services.claim_run: the requester and the
 * pre-checks again). A refusal by the SSH channel or the registry while the run starts raises a critical alert.
 * release_not_staging_verified is no longer raised (decision 39): kept so a past deployment's refusal stays quiet.
 */
export const QUIET_REFUSALS = new Set([
  "requester_inactive", "requester_not_enrolled", "requester_session_ended", "approval_missing", "client_busy",
  "client_archived", "client_suspended", "support_ended_policy_stop", "permission_denied", "live_gate_closed",
  "release_not_available", "release_not_mirrored", "release_not_built_for_client", "release_not_staging_verified",
  "above_pin", "server_not_of_client", "server_archived", "server_state", "host_key_not_pinned", "host_hold",
  "no_ssh_key", "version_unknown", "same_version", "downgrade", "server_down", "backup_stale",
  "features_file_not_confirmed", "server_busy", "owner_required", "first_gated_not_needed", "not_fresh", "first_gated_file_not_shippable",
  // a live client (rule 11): the worker checks the approval and the signed release again, and refuses without an alert
  "approver_required", "approver_not_eligible", "server_release_unverified", "release_not_signed", "reconcile_needs_live_deploy",
]);

/** Before the run starts: the only states Cancel works in. */
export const CANCELLABLE_STATES = new Set(["dry_running", "awaiting_confirmation", "approved", "queued"]);

/** A reconcile re-run is offered for these only. */
export const RECONCILABLE_STATES = new Set(["unknown", "needs_human"]);

/** The step names deploy.sh prints (exitmap.STEPS), as people say them. An unknown one shows as it is. */
export const STEP_LABELS: Record<string, string> = {
  arguments: "Arguments",
  dispatch: "Dispatch",
  preflight: "Preflight",
  lock: "Deploy lock",
  recover: "Recover an unfinished switch",
  recover_verify: "Verify the recovery",
  images: "Pull the images",
  unchanged: "Already running",
  backup: "Pre-deploy backup",
  verify_images: "Verify the images",
  dependencies: "Database and Redis",
  check_deploy: "Django deploy check",
  migration_gate: "Migration gate",
  features_gate: "Features guard",
  migrate: "Migrate",
  switch: "Switch",
  verify: "Verify",
  rollback: "Roll back",
  rollback_verify: "Verify the rollback",
  prune: "Prune old images",
  registry_logout: "Registry logout",
  same_version_check: "Check the backend is unchanged",
  update_images: "Start the rebuilt images",
  other: "Other step",
};

export const STEP_STATUS_TEXT: Record<string, string> = {
  ok: "OK",
  failed: "Failed",
  planned: "Planned",
  warning: "Warning",
  skipped: "Skipped",
  rejected: "Rejected",
  other: "Other",
};
