import { describe, expect, it } from "vitest";

import { assetUrl, brandZipUrl, type AssetRole } from "./onboardingApi";

describe("onboarding URLs", () => {
  const id = "11111111-2222-4333-8444-555555555555";
  const roles: AssetRole[] = ["logo", "iconmark", "favicon"];

  it.each(roles)("returns the same-origin URL for the %s asset", (role) => {
    expect(assetUrl(id, role)).toBe(`/api/onboarding/${id}/assets/${role}/`);
  });

  it("returns the same-origin brand download URL", () => {
    expect(brandZipUrl(id)).toBe(`/api/onboarding/${id}/brand.zip`);
  });
});
