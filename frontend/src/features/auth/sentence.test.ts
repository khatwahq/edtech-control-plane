import { describe, expect, it } from "vitest";

import { STEP_UP_AR } from "@/i18n/stepUpPurposes";
import { readFrontendFile } from "@/test/files";

import { STEP_UP_LABELS, sentence } from "./authApi";

describe("the step-up dialog's purpose sentence", () => {
  it("ends a label phrase with a full stop before 'Enter the code…'", () => {
    expect(sentence("Sign a features file")).toBe("Sign a features file.");
  });

  it("leaves a label that already ends a sentence as it is", () => {
    expect(sentence("This action needs a fresh code.")).toBe("This action needs a fresh code.");
    expect(sentence(STEP_UP_LABELS["session.ip_changed"] ?? "")).toBe(
      "Your network changed. Confirm it is you before making changes.",
    );
  });

  it("gives every purpose exactly one full stop", () => {
    for (const label of Object.values(STEP_UP_LABELS)) expect(sentence(label)).toMatch(/[^.]\.$/);
  });
});

it("every purpose the server knows says what the code is for, in both languages", () => {
  const block = /^STEP_UP_PURPOSES[^=]*= [^{(]*[{(]+([\s\S]*?)^\s*[})]/m.exec(readFrontendFile("../backend/accounts/services.py"))?.[1] ?? "";
  const purposes = [...block.matchAll(/"([a-z_]+\.[a-z_]+)"/g)].map((found) => found[1]!);
  expect(purposes.length).toBeGreaterThan(20); // the scan bites
  expect(purposes.filter((purpose) => !Object.hasOwn(STEP_UP_LABELS, purpose))).toEqual([]);
  expect(Object.keys(STEP_UP_AR).sort()).toEqual(Object.keys(STEP_UP_LABELS).sort());
});
