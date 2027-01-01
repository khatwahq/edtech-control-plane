import { describe, expect, it } from "vitest";

import { describeCodeIn, MAPPED_STATE_TEXT, REFUSAL_TEXT, REGISTRY_TEXT, RESULT_TEXT, STATE_INFO, STEP_LABELS, STEP_STATUS_TEXT, WARNING_TEXT } from "@/features/deployments/codes";

import { MAPPED_AR, REFUSAL_AR, REGISTRY_AR, RESULT_AR, STATE_AR, STEP_AR, STEP_STATUS_AR, WARNING_AR } from "./deployCodes";

describe("the Arabic of the deploy engine's codes", () => {
  it.each([
    ["refusals", REFUSAL_TEXT, REFUSAL_AR], ["registry", REGISTRY_TEXT, REGISTRY_AR], ["warnings", WARNING_TEXT, WARNING_AR],
    ["results", RESULT_TEXT, RESULT_AR], ["re-runs", MAPPED_STATE_TEXT, MAPPED_AR], ["states", STATE_INFO, STATE_AR],
    ["steps", STEP_LABELS, STEP_AR], ["step ends", STEP_STATUS_TEXT, STEP_STATUS_AR],
  ] as [string, object, Record<string, string>][])("has every code of the %s, and no other", (_name, en, ar) => {
    expect(Object.keys(ar).sort()).toEqual(Object.keys(en).sort());
    for (const text of Object.values(ar)) expect(text).toMatch(/[\u0600-\u06ff]/);
  });

  it("says a code in the reader's language, and shows one it does not know as it is", () => {
    expect(describeCodeIn("client_busy", "ar")).toBe("فيه نشر تاني شغّال للعميل ده دلوقتي.");
    expect(describeCodeIn("registry_not_configured", "ar")).toBe("مخزن الملفات رفض قبل ما أي حاجة تشتغل: مخزن الملفات مش متظبّط.");
    expect(describeCodeIn("client_busy", "en")).toBe("Another deployment of this client is already in progress.");
    expect(describeCodeIn("brand_new_code", "ar")).toContain("brand new code");
  });
});
