import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, chooseOption, meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { FinanceSettings } from "./financeApi";

const EMPTY: FinanceSettings = {
  commission: "shown", commission_terms: null, student_count_source: null, payment_terms_days: 14, overdue_proposal_days: 30, company_name: null, version: 1,
  updated_at: "2026-12-08T10:00:00Z",
};
// made-up numbers, in the test currency XXX
const BANDED: FinanceSettings = {
  ...EMPTY,
  commission_terms: {
    model: "student_band", rate_bp: null, minimum_minor: null, currency: "XXX",
    bands: [{ from_students: 1, rate_bp: 777 }, { from_students: 10_000, rate_bp: null }],
  },
  student_count_source: "active_30d",
};

function serve(settings: FinanceSettings, patch?: (request: Request) => Response | Promise<Response>) {
  let proven = false;
  const bodies: unknown[] = [];
  const handler = async (request: Request, url: URL) => {
    if (url.pathname === "/api/auth/step-up/") {
      proven = true;
      return new Response(null, { status: 204 });
    }
    if (url.pathname === "/api/finance/settings/" && request.method === "GET") return Response.json(settings);
    if (url.pathname === "/api/finance/settings/" && request.method === "PATCH") {
      if (!proven) return apiError(403, "step_up_required", { purpose: "finance.settings" });
      proven = false;
      bodies.push(await request.clone().json());
      return patch ? patch(request) : Response.json({ ...settings, version: settings.version + 1 });
    }
    return undefined;
  };
  return { handler, bodies };
}

async function confirmStepUp(user: ReturnType<typeof userEvent.setup>) {
  const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
  expect(stepUp.getByText(/Change the finance settings/)).toBeVisible();
  await user.type(stepUp.getByLabelText("Authenticator code"), "135790");
  await user.click(stepUp.getByRole("button", { name: "Confirm" }));
}

describe("Finance settings", () => {
  it.each(["/finance/settings", "/finance/contracts", "/finance/contracts/c1"])(
    "without a finance permission there is no Finance group, %s is refused and nothing is asked", async (path) => {
      const { fetch } = renderApp(path, meWith("clients.view", "clients.business_metrics", "audit.view"));
      expect(await screen.findByText("You don't have access to this page")).toBeVisible();
      const nav = within(screen.getByRole("navigation", { name: "Main" }));
      expect(nav.queryByRole("region", { name: "Finance" })).toBeNull();
      expect(nav.queryByRole("link", { name: "Contracts" })).toBeNull();
      expect(requestsOf(fetch).filter((line) => line.includes("/api/finance/"))).toEqual([]);
    });

  it("finance.view opens the Finance group and reads the settings, with no default rate, and nothing to edit", async () => {
    const { fetch } = renderApp("/finance/settings", meWith("finance.view"), serve(EMPTY).handler);
    const nav = within(await screen.findByRole("navigation", { name: "Main" }));
    const finance = within(nav.getByRole("region", { name: "Finance" }));
    expect(finance.getByRole("link", { name: "Contracts" })).toHaveAttribute("href", "/finance/contracts");
    expect(finance.getByRole("link", { name: "Finance settings" })).toHaveAttribute("aria-current", "page");
    // the Settings area holds it, as it holds Roles and Staff; a finance-only person's Settings opens it
    expect(nav.getByRole("link", { name: "Settings" })).toHaveAttribute("href", "/finance/settings");
    expect(within(screen.getByRole("navigation", { name: "Settings" })).getAllByRole("link").map((link) => link.textContent)).toEqual(["Finance settings", "Exchange rates"]);

    expect(await screen.findByText("No default yet. A new contract version can still be given its own terms.")).toBeVisible();
    const page = screen.getByRole("heading", { name: "Finance settings", level: 1 }).closest("section")!;
    expect(page).not.toHaveTextContent("%");
    expect(within(page).getByText("14 days")).toBeVisible();
    expect(within(page).getByText("30 days overdue")).toBeVisible();
    expect(within(page).getByText(/Not chosen/)).toBeVisible();
    expect(within(page).queryByRole("button", { name: "Edit" })).toBeNull();
    expect(page).toHaveTextContent("Only someone with finance.manage can change these.");
    expect(requestsOf(fetch).filter((line) => line.includes("/api/finance/"))).toEqual(["GET /api/finance/settings/"]);
  });

  it("shows the default terms as stored: the bands, a negotiated band, the count and the currency", async () => {
    renderApp("/finance/settings", meWith("finance.view"), serve(BANDED).handler);
    const bands = await screen.findByRole("table", { name: "Student bands" });
    const rows = within(bands).getAllByRole("row").slice(1).map((row) => row.textContent);
    expect(rows).toEqual(["17.77 %", "10,000Negotiated per contract"]);
    expect(screen.getByText("Student bands", { selector: "dd" })).toBeVisible();
    expect(screen.getByText("Active students (30 days)")).toBeVisible();
    expect(screen.getByText("XXX")).toBeVisible();
    expect(screen.getByText("Rate for a negotiated band").nextSibling).toHaveTextContent("Not set");
  });

  it("without clients.business_metrics the default terms show the model and say the rest is hidden", async () => {
    // the API leaves the numbers out and says so
    const hidden: FinanceSettings = { ...BANDED, commission: "hidden", commission_terms: { model: "student_band", currency: "XXX" } };
    renderApp("/finance/settings", meWith("finance.view"), serve(hidden).handler);
    expect(await screen.findByText("the default terms (hidden: needs clients.business_metrics)")).toBeVisible();
    const page = screen.getByRole("heading", { name: "Finance settings", level: 1 }).closest("section")!;
    expect(within(page).getByText("Student bands", { selector: "dd" })).toBeVisible();
    expect(within(page).queryByRole("table", { name: "Student bands" })).toBeNull();
    expect(page).not.toHaveTextContent("%");
    expect(page).not.toHaveTextContent("Rate for a negotiated band");
  });

  it("a writer without clients.business_metrics edits the rest and never sends the hidden terms", async () => {
    const user = userEvent.setup();
    const hidden: FinanceSettings = { ...BANDED, commission: "hidden", commission_terms: { model: "student_band", currency: "XXX" } };
    const { handler, bodies } = serve(hidden);
    renderApp("/finance/settings", meWith("finance.manage"), handler);
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Edit finance settings" }));
    expect(dialog.getByText(/The default terms are hidden: changing them needs clients.business_metrics too/)).toBeVisible();
    expect(dialog.queryByRole("combobox", { name: "Commission model" })).toBeNull();
    expect(dialog.getByRole("button", { name: "Save changes" })).toBeDisabled(); // nothing changed: the hidden terms are no change
    await user.clear(dialog.getByLabelText("Payment terms (days)"));
    await user.type(dialog.getByLabelText("Payment terms (days)"), "20");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    await confirmStepUp(user);
    await waitFor(() => expect(bodies).toEqual([{ version: 1, payment_terms_days: 20 }]));
  });

  it("finance.manage saves only what changed, on the version opened, after a fresh code", async () => {
    const user = userEvent.setup();
    const { handler, bodies } = serve(EMPTY);
    const { fetch } = renderApp("/finance/settings", meWith("finance.manage"), handler);
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Edit finance settings" }));
    expect(dialog.getByRole("button", { name: "Save changes" })).toBeDisabled();
    await chooseOption(user, dialog.getByRole("combobox", { name: "Commission model" }), "Percent of sales");
    // the panel offers no rate: the field starts empty
    expect(dialog.getByLabelText("Rate (%)")).toHaveValue("");
    await user.type(dialog.getByLabelText("Rate (%)"), "7.5");
    await user.type(dialog.getByLabelText("Currency"), "xxx");
    await user.clear(dialog.getByLabelText("Payment terms (days)"));
    await user.type(dialog.getByLabelText("Payment terms (days)"), "20");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    await confirmStepUp(user);
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Edit finance settings" })).toBeNull());
    expect(bodies).toEqual([{
      version: 1,
      commission_terms: { model: "percent", rate_bp: 750, minimum_minor: null, bands: null, currency: "XXX" },
      payment_terms_days: 20,
    }]);
    expect(requestsOf(fetch).join("\n")).not.toContain("135790");
  });

  it("the company name an emailed invoice names: shown as not set, then set alone, trimmed (PR F9)", async () => {
    const user = userEvent.setup();
    const { handler, bodies } = serve(EMPTY);
    renderApp("/finance/settings", meWith("finance.manage"), handler);
    expect(await screen.findByText("Not set: no invoice is emailed until it is")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Edit" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Edit finance settings" }));
    expect(dialog.getByLabelText("Company name")).toHaveValue("");
    await user.type(dialog.getByLabelText("Company name"), "  Sample Seller  ");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    await confirmStepUp(user);
    await waitFor(() => expect(bodies).toEqual([{ version: 1, company_name: "Sample Seller" }]));
  });

  it("edits the bands: a band without a rate is negotiated, and an empty default clears it", async () => {
    const user = userEvent.setup();
    const { handler, bodies } = serve(BANDED);
    renderApp("/finance/settings", meWith("finance.manage"), handler);
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Edit finance settings" }));
    expect(dialog.getByLabelText("Band 1: rate (%)")).toHaveValue("7.77");
    expect(dialog.getByLabelText("Band 2: rate (%)")).toHaveValue("");
    await user.click(dialog.getByRole("button", { name: "Add band" }));
    await user.type(dialog.getByLabelText("Band 3: from students"), "20000");
    await user.type(dialog.getByLabelText("Band 3: rate (%)"), "5");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    await confirmStepUp(user);
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toEqual({
      version: 1,
      commission_terms: {
        model: "student_band", rate_bp: null, minimum_minor: null, currency: "XXX",
        bands: [{ from_students: 1, rate_bp: 777 }, { from_students: 10_000, rate_bp: null }, { from_students: 20_000, rate_bp: 500 }],
      },
    });
  });

  it("clears the default terms (no default: null)", async () => {
    const user = userEvent.setup();
    const { handler, bodies } = serve(BANDED);
    renderApp("/finance/settings", meWith("finance.manage"), handler);
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Edit finance settings" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Commission model" }), "No default terms");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    await confirmStepUp(user);
    await waitFor(() => expect(bodies).toEqual([{ version: 1, commission_terms: null }]));
  });

  it("checks what was typed before anything is sent", async () => {
    const user = userEvent.setup();
    const { handler, bodies } = serve(EMPTY);
    const { fetch } = renderApp("/finance/settings", meWith("finance.manage"), handler);
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Edit finance settings" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Commission model" }), "Minimum or percent");
    await user.type(dialog.getByLabelText("Rate (%)"), "7.555");
    await user.type(dialog.getByLabelText("Minimum per month"), "100");
    await user.clear(dialog.getByLabelText("Overdue days before a suspension proposal"));
    await user.type(dialog.getByLabelText("Overdue days before a suspension proposal"), "400");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    expect(await dialog.findByText("Write a percentage in digits, with at most two decimals.")).toBeVisible();
    expect(dialog.getByText("Give the currency first: the amount is in it.")).toBeVisible();
    expect(dialog.getByText("Give a whole number of days from 1 to 365.")).toBeVisible();
    expect(bodies).toEqual([]);
    expect(requestsOf(fetch).filter((line) => line.startsWith("PATCH"))).toEqual([]);
  });

  it("someone else's save meanwhile: reloaded, this person's edits kept, saved again on the new version", async () => {
    const user = userEvent.setup();
    let current = EMPTY;
    let refuse = true;
    const bodies: unknown[] = [];
    const { fetch } = renderApp("/finance/settings", meWith("finance.manage"), async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") return new Response(null, { status: 204 });
      if (url.pathname !== "/api/finance/settings/") return undefined;
      if (request.method === "GET") return Response.json(current);
      bodies.push(await request.json());
      if (refuse) {
        refuse = false;
        current = { ...EMPTY, version: 2, overdue_proposal_days: 45 }; // someone else's change
        return apiError(409, "stale_version", { version: 2 });
      }
      return Response.json({ ...current, version: 3 });
    });
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Edit finance settings" }));
    await user.clear(dialog.getByLabelText("Payment terms (days)"));
    await user.type(dialog.getByLabelText("Payment terms (days)"), "21");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    expect(await dialog.findByText(/Someone else changed this meanwhile, so nothing was saved/)).toBeVisible();
    await waitFor(() => expect(dialog.getByLabelText("Overdue days before a suspension proposal")).toHaveValue("45"));
    expect(dialog.getByLabelText("Payment terms (days)")).toHaveValue("21");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Edit finance settings" })).toBeNull());
    expect(bodies).toEqual([{ version: 1, payment_terms_days: 21 }, { version: 2, payment_terms_days: 21 }]);
    expect(requestsOf(fetch).filter((line) => line === "GET /api/finance/settings/").length).toBeGreaterThanOrEqual(2);
  });

  it.each([
    ["commission_model_retired", "The tiered model is retired."],
    ["invalid_bands", "Check the bands: at most 10, the first from 1 student"],
    ["invalid_currency", "Give a currency as its three-letter ISO code, in capitals."],
    ["permission_denied", "You need the finance.manage permission for this."],
  ])("a refusal %s is shown in words, never as its code", async (code, words) => {
    const user = userEvent.setup();
    const { handler } = serve(EMPTY, () => apiError(code === "permission_denied" ? 403 : 400, code));
    renderApp("/finance/settings", meWith("finance.manage"), handler);
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Edit finance settings" }));
    await user.clear(dialog.getByLabelText("Payment terms (days)"));
    await user.type(dialog.getByLabelText("Payment terms (days)"), "15");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    await confirmStepUp(user);
    const alert = await dialog.findByText((text) => text.startsWith(words));
    expect(alert).toBeVisible();
    expect(dialog.queryByText(new RegExp(code))).toBeNull();
  });
});
