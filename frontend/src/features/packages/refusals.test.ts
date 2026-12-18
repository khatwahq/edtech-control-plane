import { readFrontendFile } from "@/test/files";

import { MAC_ROTATION_TEXT, REFUSAL_TEXT, macRotationText, refusalText } from "./refusals";

/** The signer's refusal codes, read from the backend (CI checks out the whole repository; npm test runs in frontend/). */
const SIGNER = readFrontendFile("../backend/features/signer.py");
const SERVICES = readFrontendFile("../backend/features/services.py");
const SIGNING = readFrontendFile("../backend/features/signing.py");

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

/** backend features/signing.py MAC_ROTATION_MESSAGES: code -> sentence (Python string literals, joined). */
function backendMacMessages(): Record<string, string> {
  const start = SIGNING.indexOf("MAC_ROTATION_MESSAGES = {");
  const end = SIGNING.indexOf("\n}\n", start);
  expect(start).toBeGreaterThan(-1);
  const out: Record<string, string> = {};
  for (const match of SIGNING.slice(start, end).matchAll(/^ {4}"([a-z_]+)": ("[^"]*"(?:\s*\n {4}"[^"]*")*),$/gm)) {
    out[match[1]!] = [...match[2]!.matchAll(/"([^"]*)"/g)].map((part) => part[1]).join("");
  }
  return out;
}

describe("GAP 7: an uploaded Mac rotation's refusals", () => {
  it("uses plain upload messages for technical errors and matches the backend for the other codes", () => {
    const backend = backendMacMessages();
    expect(Object.keys(backend)).toEqual(expect.arrayContaining(["bad_signature", "not_panel_key", "already_uploaded"]));
    expect(MAC_ROTATION_TEXT).toEqual({
      ...backend,
      too_large: "The file is larger than the 65,536-byte limit for a key rotation file.",
      bad_json: "The file could not be read. Upload the original rotation.json from the Mac.",
      bad_format: "This is not a supported key rotation file.",
      bad_encoding: "The file's contents or signature are damaged.",
      no_envelope_end: "The file was reformatted. Upload the original rotation.json from the Mac without changing it.",
      no_mac_key: "Add the Mac's public key to the panel so it can verify this file.",
      bad_payload: "The rotation file contains invalid information.",
    });
  });

  it("covers every code the verifier refuses with", () => {
    const verifier = SIGNER.slice(SIGNER.indexOf("MAC_ROTATION_REFUSALS = ("), SIGNER.indexOf("\n)\n", SIGNER.indexOf("MAC_ROTATION_REFUSALS")));
    const codes = [...verifier.matchAll(/"([a-z_]+)"/g)].map((m) => m[1]!);
    expect(codes.length).toBeGreaterThan(15);
    expect(codes.filter((code) => !Object.hasOwn(MAC_ROTATION_TEXT, code))).toEqual([]);
  });

  it("shows an unknown code as itself", () => {
    expect(macRotationText("not_panel_key")).toContain("not the panel's active signing key");
    expect(macRotationText("something_new")).toBe("something_new");
  });
});
