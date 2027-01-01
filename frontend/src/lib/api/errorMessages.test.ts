import { ar as AR } from "@/i18n/ar";
import { en as EN } from "@/i18n/en";
import { REFUSALS_AR, UNREACHABLE_AR } from "@/i18n/refusalsAr";

import { describeApiError, fieldErrors, messages } from "./errorMessages";

describe("API error messages", () => {
  it.each([
    ["escalation", "You can't grant a permission you don't hold at that scope."],
    ["step_up_required", "Confirmation with your authenticator is required. Try again and enter a code."],
    ["actor_inactive", "Your account is no longer active."],
    ["owner_host_only", "Owners and the Owner role are managed only with the host commands."],
    ["currency_not_listed", "Choose a currency from the list in Settings, Lists."],
    ["constructor", "Server detail."],
    ["role_in_use", "Server detail."],
  ])("describes %s", (code, expected) => {
    expect(describeApiError({ status: 403, code, message: "Server detail." })).toBe(expected);
  });

  it("recognizes transport errors", () => {
    expect(describeApiError({ status: 0 })).toBe("Could not reach the server.");
  });

  it("extracts validation messages by field", () => {
    const fields = { email: ["Enter a valid email."] };
    expect(fieldErrors({ code: "invalid", fields })).toEqual(fields);
    expect(fieldErrors(undefined)).toEqual({});
  });

  it("names the list of currencies as the menu does, under each field, in both languages", () => {
    const told = ["Choose a currency from the list in Settings, Catalogs."]; // backend core/currencies.py
    const said = [messages.currency_not_listed];
    expect(fieldErrors({ code: "currency_not_listed", fields: { first_version: told, "first_version.currency": told } })).toEqual({ first_version: said, "first_version.currency": said });
    expect(messages.currency_not_listed).toContain(`${EN["nav.settings"]}, ${EN["nav.lists"]}.`);
    expect(REFUSALS_AR.currency_not_listed).toContain(`${AR["nav.settings"]}، ${AR["nav.lists"]}.`);
  });
});

describe("the refusals in Arabic", () => {
  it("every code with words in English has Arabic ones", () => {
    expect(Object.keys(REFUSALS_AR).sort()).toEqual(Object.keys(messages).sort());
  });

  it("speaks the screen's language, and keeps an unknown code's own message", () => {
    document.documentElement.lang = "ar";
    expect(describeApiError({ code: "permission_denied" })).toBe(REFUSALS_AR.permission_denied);
    expect(describeApiError({ status: 0 })).toBe(UNREACHABLE_AR);
    expect(describeApiError({ code: "new_code", message: "Told by the server." })).toBe("Told by the server.");
    document.documentElement.lang = "en";
    expect(describeApiError({ code: "permission_denied" })).toBe("You don't have permission to do this.");
  });
});
