import { translate } from "@/i18n";

import { passwordProblem } from "./passwordProblem";

const told = (language: "ar" | "en") => (messages: string[]) => passwordProblem(messages, (key, params) => translate(language, key, params), language);
const ar = told("ar");

describe("why a new password was refused", () => {
  it("is said in Arabic for each of the server's rules", () => {
    const words = [
      "This password is too short. It must contain at least 12 characters.", "This password is too common.", "This password is entirely numeric.", "The password is too similar to the email address.",
      "Ensure this field has no more than 256 characters.",
    ].map((message) => ar([message]));
    expect(words[0]).toContain("12");
    expect(words[4]).toContain("256");
    for (const text of words) expect(text).not.toMatch(/[A-Za-z]/);
    expect(new Set(words).size).toBe(5);
  });

  it("keeps the order of several reasons, and has a sentence for a rule it does not know: the server's own words only in English", () => {
    const reasons = ["This password is entirely numeric.", "A new rule.", "Another new rule."];
    expect(ar(reasons)).toBe("كلمة السر دي أرقام بس. زوّد عليها حروف. كلمة السر دي ما تنفعش. اختار واحدة تانية.");
    expect(told("en")(reasons)).toMatch(/only numbers.* A new rule\. Another new rule\.$/);
  });
});
