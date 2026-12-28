import { translate } from "@/i18n";

import { passwordProblem } from "./passwordProblem";

const ar = (messages: string[]) => passwordProblem(messages, (key, params) => translate("ar", key, params));

describe("why a new password was refused", () => {
  it("is said in Arabic for each of the server's rules", () => {
    const told = [
      "This password is too short. It must contain at least 12 characters.", "This password is too common.", "This password is entirely numeric.", "The password is too similar to the email address.",
    ].map((message) => ar([message]));
    expect(told[0]).toContain("12");
    for (const text of told) expect(text).not.toMatch(/[A-Za-z]/);
    expect(new Set(told).size).toBe(4);
  });

  it("keeps the order of several reasons, and the server's own words for a rule it does not know", () => {
    expect(ar(["This password is entirely numeric.", "A new rule."])).toMatch(/أرقام.* A new rule\.$/);
  });
});
