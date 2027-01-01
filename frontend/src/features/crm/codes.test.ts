import { readFrontendFile } from "@/test/files";

import {
  ACTIVITY_KIND_TEXT, CONVERT_REFUSAL_TEXT, CRM_REFUSAL_TEXT, PIPELINE_REFUSAL_TEXT, FOLLOWUP_KIND_TEXT, FOLLOWUP_STATUS_TEXT, LOGGED_KINDS, OUTCOMES, OUTCOME_TEXT,
  convertErrorText, crmErrorText,
} from "./codes";

/** The CRM's codes, read from the backend (CI checks out the whole repository; npm test runs in frontend/). */
const SERVICES = readFrontendFile("../backend/crm/services.py");
const EXCEPTIONS = readFrontendFile("../backend/crm/exceptions.py");
const MODELS = readFrontendFile("../backend/crm/models.py");
const PIPELINE = readFrontendFile("../backend/crm/pipeline.py");
const FLEET = readFrontendFile("../backend/fleet/services.py");

/** The body of one top-level Python function (up to the next top-level definition or decorator). */
function pythonFunction(text: string, name: string): string {
  const from = text.search(new RegExp(`^def ${name}\\(`, "m"));
  expect(from).toBeGreaterThanOrEqual(0);
  const rest = text.slice(from + 1);
  const end = rest.search(/^(?:def |@|class |# ---)/m);
  return end === -1 ? rest : rest.slice(0, end);
}

function refusalCodes(text: string): string[] {
  return [...text.matchAll(/\b(?:AuditedConflict|Conflict|Forbidden|Invalid|NotFound|VersionRequired)\([\s\S]*?,\s*"([a-z_]+)",?\s*\)/g)].map((match) => match[1]!);
}

function block(text: string, start: RegExp): string {
  const from = text.search(start);
  expect(from).toBeGreaterThanOrEqual(0);
  const rest = text.slice(from);
  const end = rest.search(/\n\n/);
  return end === -1 ? rest : rest.slice(0, end);
}

function choices(text: string): string[] {
  return [...text.matchAll(/^\s+[A-Z_]+ = "([a-z_]+)"$/gm)].map((match) => match[1]!);
}

describe("CRM codes in plain words", () => {
  it("reads the backend's codes (the scan bites)", () => {
    expect(refusalCodes(SERVICES)).toEqual(expect.arrayContaining(["duplicate_contact", "assign_exceeds_actor", "prospect_lost", "not_lost"]));
    expect(EXCEPTIONS).toContain('"stale_version"');
    expect(choices(block(MODELS, /class ActivityKind\b/))).toContain("stage_changed");
  });

  it("covers every refusal of the Pipeline settings (PR C7)", () => {
    const codes = [...refusalCodes(PIPELINE), "stale_version", "version_required"];
    expect(codes).toEqual(expect.arrayContaining(["system_stage", "last_open_stage", "order_mismatch", "name_taken"]));
    expect([...new Set(codes)].filter((code) => !Object.hasOwn(PIPELINE_REFUSAL_TEXT, code))).toEqual([]);
  });

  it("covers every refusal of the CRM's services and exceptions", () => {
    const codes = [...refusalCodes(SERVICES), ...refusalCodes(EXCEPTIONS), "stale_version", "version_required", "throttled"];
    expect([...new Set(codes)].filter((code) => !Object.hasOwn(CRM_REFUSAL_TEXT, code))).toEqual([]);
  });

  it("says when a contact request is accepted again, in the screen's language", () => {
    const said = (seconds?: number) => crmErrorText({ status: 429, code: "throttled", message: "x", fields: {}, retry_after: seconds });
    expect([said(3600), said(59), said()]).toEqual(["Too many contact requests. Try again in 60 min.", "Too many contact requests. Try again in 1 min.", "Too many contact requests. Try again later."]);
    document.documentElement.lang = "ar";
    try {
      expect([59, 120, 600, 660].map((seconds) => said(seconds).split("حاول تاني ")[1])).toEqual(["بعد دقيقة.", "بعد دقيقتين.", "بعد 10 دقايق.", "بعد 11 دقيقة."]);
      expect(said()).toMatch(/حاول تاني بعد شوية/);
    } finally {
      document.documentElement.lang = "en";
    }
  });

  it("covers every refusal of the conversion, fleet's included (PR C6)", () => {
    const helpers = ["_require_manage", "_check_version", "_require_convertible", "_lock"].map((name) => pythonFunction(SERVICES, name));
    const own = [...refusalCodes(pythonFunction(SERVICES, "convert")), ...helpers.flatMap(refusalCodes)];
    expect(own).toEqual(expect.arrayContaining(["permission_denied", "already_converted", "prospect_erased", "prospect_lost"]));
    const fleet = ["create_client", "_check_domain", "_contact_write", "add_contact"].flatMap((name) => refusalCodes(pythonFunction(FLEET, name)));
    expect(fleet).toContain("slug_taken");
    // the conversion sends no domain, so fleet's domain_taken cannot reach it
    const codes = [...own, ...fleet.filter((code) => code !== "domain_taken"), "stale_version", "version_required"];
    expect([...new Set(codes)].filter((code) => !Object.hasOwn(CONVERT_REFUSAL_TEXT, code))).toEqual([]);
    expect(convertErrorText({ status: 409, code: "slug_taken", message: "x", fields: {} })).toMatch(/^Another client already has this slug/);
    expect(convertErrorText({ status: 409, code: "followup_closed", message: "x", fields: {} })).toBe(CRM_REFUSAL_TEXT.followup_closed);
    for (const text of Object.values(CONVERT_REFUSAL_TEXT)) expect(text).toMatch(/^[A-Z].*\.$/);
  });

  it("covers every activity kind, outcome, follow-up kind and follow-up status", () => {
    const kinds = choices(block(MODELS, /class ActivityKind\b/));
    expect(kinds.filter((code) => !Object.hasOwn(ACTIVITY_KIND_TEXT, code))).toEqual([]);
    const followUpKinds = choices(block(MODELS, /class Kind\(models.TextChoices\):\n\s+CALL/));
    expect(followUpKinds).toEqual(["call", "whatsapp", "meeting", "demo", "other"]);
    expect(followUpKinds.filter((code) => !Object.hasOwn(FOLLOWUP_KIND_TEXT, code))).toEqual([]);
    const outcomes = [...block(MODELS, /^OUTCOMES:/m).matchAll(/"([a-z_]+)"/g)].map((match) => match[1]!);
    expect(outcomes.filter((code) => !Object.hasOwn(OUTCOME_TEXT, code) && !Object.hasOwn(OUTCOMES, code))).toEqual([]);
    const statuses = /^UPCOMING, DUE, OVERDUE, DONE, CANCELLED = (.+)$/m.exec(MODELS)![1]!;
    const statusCodes = [...statuses.matchAll(/"([a-z_]+)"/g)].map((match) => match[1]!);
    expect(statusCodes).toHaveLength(5);
    expect(statusCodes.filter((code) => !Object.hasOwn(FOLLOWUP_STATUS_TEXT, code))).toEqual([]);
  });

  it("offers exactly the backend's logged kinds and their outcomes", () => {
    const people = /^PEOPLE_KINDS = \((.+)\)$/m.exec(MODELS)![1]!;
    expect([...people.matchAll(/"([a-z_]+)"/g)].map((match) => match[1])).toEqual([...LOGGED_KINDS]);
    for (const [kind, list] of Object.entries(OUTCOMES)) {
      const line = new RegExp(`^\\s+"${kind}": \\((.+)\\),$`, "m").exec(MODELS)![1]!;
      expect([...line.matchAll(/"([a-z_]+)"/g)].map((match) => match[1])).toEqual(list);
    }
  });

  it("writes each refusal in words, never the code, and never echoes a value", () => {
    for (const [code, text] of Object.entries(CRM_REFUSAL_TEXT)) {
      expect(text).not.toContain(code);
      expect(text).toMatch(/^[A-Z].*\.$/);
    }
    expect(crmErrorText({ status: 409, code: "duplicate_contact", message: "+201000000001 exists", fields: {} })).not.toContain("+20");
    expect(crmErrorText({ status: 400, code: "something_new", message: "Server words.", fields: {} })).toBe("Server words.");
    expect(crmErrorText({ status: 400, code: "constructor", message: "Server words.", fields: {} })).toBe("Server words.");
  });
});
