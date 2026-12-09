import { readFrontendFile } from "@/test/files";

import {
  ACTIVITY_KIND_TEXT, CRM_REFUSAL_TEXT, PIPELINE_REFUSAL_TEXT, FOLLOWUP_KIND_TEXT, FOLLOWUP_STATUS_TEXT, LOGGED_KINDS, OUTCOMES, OUTCOME_TEXT,
  crmErrorText,
} from "./codes";

/** The CRM's codes, read from the backend (CI checks out the whole repository; npm test runs in frontend/). */
const SERVICES = readFrontendFile("../backend/crm/services.py");
const EXCEPTIONS = readFrontendFile("../backend/crm/exceptions.py");
const MODELS = readFrontendFile("../backend/crm/models.py");
const PIPELINE = readFrontendFile("../backend/crm/pipeline.py");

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
