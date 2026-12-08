import { describe, expect, it } from "vitest";

import type { ChosenPackage } from "./packagesApi";
import { chosenSetLabel } from "./signerLabels";

const base: ChosenPackage = {
  package: { id: "p1", name: "Courses only", version: 2, archived: false },
  package_version: 2,
  custom: false,
  outdated: false,
  matches_package: true,
  features: ["courses"],
  reason: "set up",
  chosen_at: "2026-12-08T10:00:00Z",
};

describe("the set to sign is named honestly (Supervisor, #57)", () => {
  it("names the package alone only when the set is exactly the package's current set", () => {
    expect(chosenSetLabel(base)).toEqual({ title: "Courses only version 2" });
  });

  it("says + changes when the set differs from the package", () => {
    const label = chosenSetLabel({ ...base, matches_package: false });
    expect(label.title).toBe("Courses only + changes");
    expect(label.note).toMatch(/differs from the package/);
  });

  it("says based on, and the package's new version, when the package changed since", () => {
    const label = chosenSetLabel({ ...base, package_version: 1, outdated: true, matches_package: false });
    expect(label.title).toBe("Based on Courses only version 1");
    expect(label.note).toMatch(/now version 2/);
  });

  it("says custom set when no package was chosen", () => {
    const label = chosenSetLabel({ ...base, package: null, package_version: null, custom: true, matches_package: false });
    expect(label.title).toBe("Custom set");
  });
});
