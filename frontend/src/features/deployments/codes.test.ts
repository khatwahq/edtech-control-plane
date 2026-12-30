/// <reference types="node" />
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { ar } from "@/i18n/ar";
import { en } from "@/i18n/en";
import { FRONTEND_ROOT } from "@/test/files";

import {
  CANCELLABLE_STATES, FINAL_STATES, MAPPED_STATE_TEXT, QUIET_REFUSALS, RECONCILABLE_STATES, REFUSAL_TEXT, REGISTRY_TEXT,
  RESULT_TEXT, STATE_INFO, STEP_LABELS, STEP_STATUS_TEXT, WARNING_TEXT, describeCode, describePurgeCode,
} from "./codes";

/** A backend file, read from the repository (CI checks out the whole repository; tests run from frontend/). */
function backend(path: string): string {
  return readFileSync(join(FRONTEND_ROOT, "..", "backend", path), "utf8");
}

function all(text: string, pattern: RegExp): string[] {
  return [...text.matchAll(pattern)].map((match) => match[1]!);
}

const prechecks = backend("deployments/prechecks.py");
const exitmap = backend("deployments/exitmap.py");
const services = backend("deployments/services.py");
const models = backend("deployments/models.py");
const eligibility = backend("fleet/eligibility.py");
const remote = backend("remote/services.py");
const transport = backend("remote/transport.py");
const registry = backend("remote/registry.py");

/** Every refusal code of the pre-checks: the refuse() calls, the raised errors and the docstring table. */
const precheckCodes = new Set([
  ...all(prechecks, /refuse\("([a-z_]+)"\)/g),
  ...all(prechecks, /(?:Forbidden|Invalid|Conflict|CheckRefused)\(\s*f?"[^"]*",\s*"([a-z_]+)"\)/g),
  // the first column of the module docstring's table: "| ``code``, ``code`` | check |"
  ...all(prechecks.split('"""')[1]!, /^\| ([^|]+) \|/gm).flatMap((cell) => all(cell, /``([a-z_]+)``/g)),
  ...all(eligibility, /Eligibility\(False, "([a-z_]+)"\)/g),
]);

/** Every result code of the exit map: the mapped results, the aborted exits, the unknown ones and the dry-run's. */
const exitCodes = new Set([
  ...all(exitmap, /Mapped\("[a-z_]+", "([a-z_]+)"/g),
  ...all(exitmap, /\d+: \("[a-z_]+", "([a-z_]+)",/g),
  ...all(exitmap, /_unknown\("([a-z_]+)"\)/g),
  ...all(exitmap, /DryRun\((?:True|False), "([a-z_]+)"/g),
  ...all(exitmap, /code = "([a-z_]+)"/g),
  ...all(exitmap, /\d+: "([a-z_]+)"/g),
  ...all(exitmap, /exit_status, "([a-z_]+)"/g),
]);

/** The states the exit map gives (its first argument), which a reconcile re-run records as rerun_<state>. */
const mappedStates = new Set([
  ...all(exitmap, /Mapped\("([a-z_]+)"/g),
  ...all(exitmap, /\d+: \("([a-z_]+)",/g),
]);

/** The engine's own codes: its API errors, the worker's re-check, and the results it records itself. */
const serviceCodes = new Set([
  ...all(services, /(?:Forbidden|Invalid|Conflict)\(\s*f?"[^"]*",\s*"([a-z_]+)"\)/g),
  ...all(services, /return "([a-z_]+)"/g),
  ...all(services, /refusal = "([a-z_]+)"/g),
  ...all(services, /result = (?:S\.[A-Z_]+, )?"([a-z_]+)"/g),
  ...all(services, /result="([a-z_]+)"/g),
  ...all(services, /Mapped\(S\.[A-Z_]+, "([a-z_]+)"/g),
  ...all(services, /"([a-z_]+)" if version in/g),
  ...all(services, /else "([a-z_]+)"\n/g),
]);

/** What the ssh-worker's channel refuses with before anything runs. A features file's own refusals (remote's
 * `_features_file`, PR 3h) never end a deployment: the features delivery map covers them (packages/refusals.ts). */
function refusalsIn(name: string): string[] {
  const start = remote.indexOf(`def ${name}(`);
  expect(start).toBeGreaterThan(-1);
  return all(remote.slice(start, remote.indexOf("\ndef ", start + 1)), /RemoteRefused\("([a-z_]+)"\)/g);
}
// GAP 7: `_rotation_pair` (features rotate) refuses only for a features delivery too
const FEATURES_ONLY = new Set([...refusalsIn("_features_file"), ...refusalsIn("_rotation_pair")]);
// only a prepare asks whether the server is still its client's; its own words: fleet/prepareCodes.ts
const PREPARE_ONLY = new Set(refusalsIn("_same_client"));
const channelCodes = new Set([...all(remote, /RemoteRefused\("([a-z_]+)"\)/g).filter((code) => !FEATURES_ONLY.has(code) && !PREPARE_ONLY.has(code)), ...all(transport, /ConnectFailed\("([a-z_]+)"\)/g)]);
const registryCodes = new Set(all(registry, /RegistryRefused\("([a-z_]+)"\)/g));

/** Deployment.State's values (models.py: the State class inside Deployment, up to its ApprovalRule). */
const stateClass = models.indexOf("class State(models.TextChoices)", models.indexOf("class Deployment("));
const states = new Set(all(models.slice(stateClass, models.indexOf("class ApprovalRule", stateClass)), /^ {8}[A-Z_]+ = "([a-z_]+)"/gm));

function missing(codes: Iterable<string>, has: (code: string) => boolean): string[] {
  return [...codes].filter((code) => !has(code)).sort();
}

describe("the deploy screen's codes cover the backend's", () => {
  it("finds the codes in the backend files (the patterns still match)", () => {
    expect([...FEATURES_ONLY].sort()).toEqual(["file_not_for_server", "file_not_found", "file_not_the_pair", "file_too_large", "rotation_framing"]);
    expect([...PREPARE_ONLY]).toEqual(["client_changed"]);
    expect(precheckCodes).toContain("live_gate_closed");
    expect(precheckCodes).toContain("features_file_not_confirmed");
    expect(precheckCodes).toContain("support_ended_policy_stop");
    expect(precheckCodes).toContain("permission_denied");
    expect(precheckCodes.size).toBeGreaterThanOrEqual(23);  // 23 since release_not_staging_verified (decision 39)
    expect(precheckCodes).not.toContain("release_not_staging_verified");
    expect(exitCodes).toContain("rollback_failed");
    expect(exitCodes).toContain("dry_run_ok");
    expect(exitCodes).toContain("unexpected_exit");
    expect(exitCodes.size).toBeGreaterThanOrEqual(20);
    expect(serviceCodes).toContain("confirmation_mismatch");
    expect(serviceCodes).toContain("requester_session_ended");
    expect(serviceCodes).toContain("unfinished_switch");
    expect(serviceCodes).toContain("succeeded_unrecorded");
    expect(channelCodes).toContain("host_key_mismatch");
    expect(registryCodes).toContain("login_not_ready");
    expect(states).toContain("dry_running");
    expect(states).toContain("closed");
    expect(states.size).toBe(19);
  });

  it("every pre-check warning has the backend's sentence, and is no refusal", () => {
    const block = prechecks.slice(prechecks.indexOf("\nWARNINGS = {"), prechecks.indexOf("\n}", prechecks.indexOf("\nWARNINGS = {")));
    const warnings = Object.fromEntries(
      [...block.matchAll(/^ {4}"([a-z_]+)": ((?:"[^"]*"\s*)+),$/gm)].map((match) => [match[1]!, all(match[2]!, /"([^"]*)"/g).join("")]),
    );
    expect(Object.keys(warnings)).toEqual(["backup_unverified_no_agent", "prepare_unfinished"]);
    expect(WARNING_TEXT).toEqual(warnings);
    expect(Object.keys(WARNING_TEXT).filter((code) => precheckCodes.has(code))).toEqual([]);
  });

  it("every pre-check refusal has a sentence", () => {
    expect(missing(precheckCodes, (code) => Object.hasOwn(REFUSAL_TEXT, code))).toEqual([]);
  });

  it("every exit-map result has a sentence and a severity", () => {
    expect(missing(exitCodes, (code) => Object.hasOwn(RESULT_TEXT, code))).toEqual([]);
  });

  it("every code the engine answers or records has a sentence", () => {
    expect(missing(serviceCodes, (code) => Object.hasOwn(REFUSAL_TEXT, code) || Object.hasOwn(RESULT_TEXT, code))).toEqual([]);
  });

  it("every refusal of the SSH channel and the registry has a sentence", () => {
    expect(missing(channelCodes, (code) => Object.hasOwn(REFUSAL_TEXT, code))).toEqual([]);
    expect(missing(registryCodes, (code) => Object.hasOwn(REGISTRY_TEXT, code))).toEqual([]);
  });

  it("every mapped state reads in a reconcile's rerun_ result", () => {
    expect(missing(mappedStates, (code) => Object.hasOwn(MAPPED_STATE_TEXT, code))).toEqual([]);
  });

  it("every deployment state has a label, and the sets name real states", () => {
    expect(missing(states, (state) => Object.hasOwn(STATE_INFO, state))).toEqual([]);
    expect(Object.keys(STATE_INFO).sort()).toEqual([...states].sort());
    for (const set of [FINAL_STATES, CANCELLABLE_STATES, RECONCILABLE_STATES]) {
      expect(missing(set, (state) => states.has(state))).toEqual([]);
    }
    // the backend's terminal states are exactly the final ones (models.Deployment.ACTIVE is the rest)
    const active = all(models.slice(models.indexOf("ACTIVE = ("), models.indexOf("# fmt: skip", models.indexOf("ACTIVE = ("))), /State\.([A-Z_]+)/g)
      .map((name) => name.toLowerCase());
    expect([...states].filter((state) => !active.includes(state)).sort()).toEqual([...FINAL_STATES].sort());
  });

  it("every step name and status of the exit map has a label", () => {
    const steps = exitmap.slice(exitmap.indexOf("STEPS = frozenset("), exitmap.indexOf("STATUSES"));
    expect(missing(all(steps, /"([a-z_]+)"/g), (step) => Object.hasOwn(STEP_LABELS, step))).toEqual([]);
    const statuses = exitmap.slice(exitmap.indexOf("STATUSES = "), exitmap.indexOf("MAX_STEPS"));
    expect(missing(all(statuses, /"([a-z_]+)"/g), (status) => Object.hasOwn(STEP_STATUS_TEXT, status))).toEqual([]);
  });

  it("the quiet refusals are refusals", () => {
    expect(missing(QUIET_REFUSALS, (code) => Object.hasOwn(REFUSAL_TEXT, code))).toEqual([]);
  });
});

describe("describeCode", () => {
  it("writes every kind of code in plain words, and never hides an unknown one", () => {
    expect(describeCode("live_gate_closed")).toMatch(/^This client is marked live but has no go-live record/);
    expect(describeCode("rolled_back")).toMatch(/rolled back \(exit 20\)/);
    expect(describeCode("registry_login_not_ready")).toBe(
      "The registry refused before anything ran: the registry did not accept the new pull password in time.",
    );
    expect(describeCode("registry_something_new")).toBe("The registry refused before anything ran: something new.");
    expect(describeCode("rerun_rolled_back")).toBe("Settled by a reconcile re-run: rolled back.");
    expect(describeCode("a_code_from_later")).toBe("Refused or stopped: a code from later.");
    expect(describeCode("")).toBe("");
  });
});

/** The reason codes of the server's purge and set-stage scripts (demo purge contract v1.1). Not in this repository, and
 * open-ended. */
const SERVER_PURGE_REASONS = [
  "wrong_client", "bad_request", "unknown_rows", "staff_in_registry", "users_would_change", "plan_changed", "backup_failed",
  "busy", "deploy_running", "command_missing", "not_uat", "real_lock_rule", "apply_failed", "plan_failed", "command_failed",
  "config_error", "write_failed", "real_usage", "demo_data", "demo_check_failed",
];

describe("the demo purge's failure codes", () => {
  const purge = backend("deployments/purge.py");
  const golive = backend("deployments/golive.py");
  const purgeJobs = backend("remote/purge_jobs.py");
  const actions = backend("remote/actions.py");

  /** One top-level function's source. */
  function body(source: string, name: string): string {
    const start = source.indexOf(`def ${name}(`);
    expect(start, name).toBeGreaterThan(-1);
    const next = source.slice(start).search(/\n\n\n/);
    return next === -1 ? source.slice(start) : source.slice(start, start + next);
  }

  const panelCodes = new Set([
    ...all(purge, /code = "([a-z_]+)"/g),
    ...all(purge, /NOT_RUN = "([a-z_]+)"/g),
    ...all(purge, /return "([a-z_]+)", None/g),
    ...all(purge, /or "([a-z_]+)"\), None/g),
    ...all(purge, /return refusal or "([a-z_]+)"/g),
    ...all(purge, /_end\(row, S\.FAILED, "([a-z_]+)"\)/g),
    ...all(purge, /reason = "([a-z_]+)"/g),
    ...all(body(purge, "_stage_failure"), /(?:return|or) "([a-z_]+)"/g),
    ...all(purgeJobs, /return None, "([a-z_]+)"/g),
    // what ends a run: the gates and `finish`, not the request's own refusals (golive_running)
    ...["_gates", "finish"].flatMap((name) => all(body(golive, name), /_refuse\("([a-z_]+)"\)/g)),
    ...all(body(golive, "finish"), /code = "([a-z_]+)"/g),
    ...all(body(prechecks, "_check_server"), /refuse\("([a-z_]+)"\)/g),
    ...["_purge", "_set_stage", "_require_ssh_worker", "_private_key", "_connect_and_run"].flatMap((name) => all(body(remote, name), /RemoteRefused\("([a-z_]+)"\)/g)),
    // the bootstrap key's expiry is never checked for the purge's edtech-ops key
    ...all(body(remote, "_target"), /RemoteRefused\("([a-z_]+)"\)/g).filter((code) => code !== "bootstrap_key_expired"),
    ...all(transport, /ConnectFailed\("([a-z_]+)"\)/g),
    // `invalid_<what>`: what purge_demo_stdin, set_stage_stdin and their slug check refuse
    ...["check_slug", "purge_demo_stdin", "set_stage_stdin"].flatMap((name) => all(body(actions, name), /InvalidArgument\("([a-z ]+)"\)/g))
      .map((what) => `invalid_${what.replaceAll(" ", "_")}`),
  ]);
  const codes = [...panelCodes, ...SERVER_PURGE_REASONS];

  it("finds them in the backend files", () => {
    for (const code of [
      "scripts_too_old", "no_backup_id", "timeout", "aborted", "lost", "unreadable", "unexpected_result", "worker_error",
      "servers_changed", "stage_not_live", "invalid_stage_request", "requester_not_allowed", "host_hold", "job_not_found", "unreachable", "invalid_purge_request",
    ]) {
      expect(panelCodes).toContain(code);
    }
  });

  it("each has a sentence in English and in Arabic, and no sentence is left over", () => {
    expect(missing(codes, (code) => Object.hasOwn(en, `purge.code.${code}`) && Object.hasOwn(ar, `purge.code.${code}`))).toEqual([]);
    const listed = Object.keys(en).filter((key) => key.startsWith("purge.code.")).map((key) => key.slice("purge.code.".length));
    expect(listed.sort()).toEqual([...new Set(codes), "unlisted"].sort());
  });

  it("reads in the asked language, with a general sentence for a server's new reason", () => {
    expect(describePurgeCode("backup_failed", "en")).toBe("The database backup failed, so this attempt deleted nothing on this server.");
    expect(describePurgeCode("backup_failed", "ar")).toBe(ar["purge.code.backup_failed"]);
    expect(describePurgeCode("a_new_reason", "en")).toBe("The demo data removal stopped (a_new_reason).");
    expect(describePurgeCode("a_new_reason", "ar")).toBe("حذف البيانات التجريبية وقف (a_new_reason).");
    expect(describePurgeCode("", "ar")).toBe("");
  });
});
