import { readFrontendFile } from "@/test/files";

import { CONFLICT_REFUSAL_TEXT, conflictErrorText } from "./codes";

/** The conflict resolution's codes, read from the backend (CI checks out the whole repository). */
const SERVICE = readFrontendFile("../backend/finance/conflicts.py");
const EXCEPTIONS = readFrontendFile("../backend/finance/exceptions.py");

function refusalCodes(text: string): string[] {
  return [...text.matchAll(/\b(?:AuditedConflict|Conflict|Forbidden|Invalid|NotFound|VersionRequired)\([\s\S]*?,\s*"([a-z_]+)",?\s*\)/g)].map((match) => match[1]!);
}

describe("conflict refusals in plain words", () => {
  it("reads the backend's codes (the scan bites)", () => {
    expect(refusalCodes(SERVICE)).toEqual(expect.arrayContaining(["conflict_outdated", "conflict_closed", "unknown_choice"]));
    expect(EXCEPTIONS).toContain('"stale_version"');
  });

  it("covers every refusal of the resolution", () => {
    const codes = [...refusalCodes(SERVICE), "stale_version"];
    expect([...new Set(codes)].filter((code) => !Object.hasOwn(CONFLICT_REFUSAL_TEXT, code))).toEqual([]);
  });

  it("says conflict_outdated and stale_version each in their own words, and falls back for the rest", () => {
    expect(conflictErrorText({ status: 409, code: "conflict_outdated" })).toMatch(/newer version/);
    expect(conflictErrorText({ status: 409, code: "stale_version" })).toMatch(/while you were deciding/);
    expect(conflictErrorText({ status: 500, code: "server_error" })).not.toBe("");
  });
});
