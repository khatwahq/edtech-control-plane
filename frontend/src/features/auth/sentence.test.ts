import { describe, expect, it } from "vitest";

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
