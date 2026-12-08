import { readFrontendFile } from "@/test/files";

import { SUSPEND_REFUSAL_TEXT, SUSPENSION_STATE_TEXT, suspendRefusalText } from "./suspensionCodes";

/** The suspension's codes, read from the backend (CI checks out the whole repository; npm test runs in frontend/). */
const ACTION = readFrontendFile("../backend/features/suspension.py");
const STATE = readFrontendFile("../backend/deployments/suspension.py");
const FLEET = readFrontendFile("../backend/fleet/services.py");

function refusalCodes(text: string): string[] {
  return [...text.matchAll(/\b(?:Conflict|Forbidden)\([\s\S]*?,\s*"([a-z_]+)",?\s*\)/g)].map((match) => match[1]!);
}

function stateCodes(): string[] {
  const lines = [...STATE.matchAll(/^(?:NONE|SUSPENSION_PENDING)\b[^=\n]*=\s*(.+)$/gm)].map((match) => match[1]!);
  return lines.flatMap((line) => [...line.matchAll(/"([a-z_]+)"/g)].map((match) => match[1]!));
}

describe("suspension codes in plain words", () => {
  it("reads the backend's codes (the scan bites)", () => {
    expect(refusalCodes(ACTION)).toEqual(expect.arrayContaining(["suspension_waiting", "no_features_set", "client_archived"]));
    expect(refusalCodes(FLEET)).toContain("use_suspend_action");
    expect(stateCodes()).toEqual(["none", "suspended", "active", "suspension_pending", "unsuspension_pending"]);
  });

  it("covers every refusal of the suspend actions", () => {
    const codes = [...refusalCodes(ACTION), "use_suspend_action"];
    expect(codes.filter((code) => !Object.hasOwn(SUSPEND_REFUSAL_TEXT, code))).toEqual([]);
  });

  it("covers every state", () => {
    expect(stateCodes().filter((code) => !Object.hasOwn(SUSPENSION_STATE_TEXT, code))).toEqual([]);
  });

  it("writes each in words, never the code", () => {
    for (const [code, text] of Object.entries(SUSPEND_REFUSAL_TEXT)) {
      expect(text).not.toContain(code);
      expect(text).toMatch(/^[A-Z].*\.$/);
    }
    expect(suspendRefusalText("something_new")).toBeUndefined();
    expect(suspendRefusalText("constructor")).toBeUndefined();
  });
});
