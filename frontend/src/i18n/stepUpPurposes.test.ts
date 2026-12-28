import { expect, it } from "vitest";

import { STEP_UP_LABELS } from "@/features/auth/authApi";

import { STEP_UP_AR } from "./stepUpPurposes";

it("has Arabic for every purpose of a fresh code, and for no other", () => {
  expect(Object.keys(STEP_UP_AR).sort()).toEqual(Object.keys(STEP_UP_LABELS).sort());
  for (const text of Object.values(STEP_UP_AR)) expect(text).toMatch(/[\u0600-\u06FF]/);
});
