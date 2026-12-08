import { readFrontendFile } from "@/test/files";

import { REFUSAL_TEXT, refusalText } from "./refusals";

/** The signer's refusal codes, read from the backend (CI checks out the whole repository; npm test runs in frontend/). */
const SIGNER = readFrontendFile("../backend/features/signer.py");
const SERVICES = readFrontendFile("../backend/features/services.py");

function literalCodes(): string[] {
  return [...SIGNER.matchAll(/\bRefusal\(\s*"([a-z0-9_]+)"/g)].map((match) => match[1]!);
}

/** `Refusal(f"set_{exc.code}")`: the set rules of services.check_set, each with the prefix. */
function setCodes(): string[] {
  expect(SIGNER).toMatch(/Refusal\(f"set_\{exc\.code\}"\)/);
  const start = SERVICES.indexOf("def check_set(");
  const end = SERVICES.indexOf("\ndef ", start + 1);
  const body = SERVICES.slice(start, end);
  return [...body.matchAll(/"([a-z_]+)",?\s*\)/g)].map((match) => `set_${match[1]}`);
}

describe("refusal codes in plain words", () => {
  it("reads the signer's codes (the scan bites)", () => {
    expect(literalCodes()).toEqual(expect.arrayContaining(["file_pending", "step_up_not_fresh", "client_on_hold"]));
    expect(setCodes()).toEqual(expect.arrayContaining(["set_unknown_feature", "set_control_feature", "set_core_missing"]));
    expect(SIGNER.match(/\bRefusal\(/g)?.length).toBeGreaterThan(literalCodes().length); // the class itself and the f-string
  });

  it("covers every code the signer refuses with", () => {
    const missing = [...new Set([...literalCodes(), ...setCodes()])].filter((code) => !Object.hasOwn(REFUSAL_TEXT, code));
    expect(missing).toEqual([]);
  });

  it("writes each in words, never the code", () => {
    for (const [code, text] of Object.entries(REFUSAL_TEXT)) {
      expect(text).not.toContain(code);
      expect(text).toMatch(/^[A-Z].*\.$/);
    }
  });

  it("shows an unknown code as itself", () => {
    expect(refusalText("something_new")).toBe("something_new");
    expect(refusalText("constructor")).toBe("constructor");
  });
});
