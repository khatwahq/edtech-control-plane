import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, chooseOption, meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { FinanceSettings } from "./financeApi";

const EMPTY: FinanceSettings = {
  commission: "shown", commission_terms: null, student_count_source: null, payment_terms_days: 14, overdue_proposal_days: 30, company_name: null, invoice_footer: null, version: 1,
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

const card = (name: string) => screen.getByRole("region", { name });
const cardOf = async (name: string) => within(await screen.findByRole("region", { name }));

describe("Finance settings", () => {
  it.each(["/finance/settings", "/finance/contracts", "/finance/contracts/c1"])(
    "without a finance permission there is no Finance group, %s is refused and nothing is asked", async (path) => {
      const { fetch } = renderApp(path, meWith("clients.view", "clients.business_metrics", "audit.view"));
      expect(await screen.findByText("You don't have access to this page")).toBeVisible();
      const nav = within(screen.getByRole("navigation", { name: "Main" }));
      expect(nav.queryByRole("link", { name: "Finance" })).toBeNull();
      expect(requestsOf(fetch).filter((line) => line.includes("/api/finance/"))).toEqual([]);
    });

  it("finance.view opens the Finance group and reads the settings, with no default rate, and nothing to edit", async () => {
    const { fetch } = renderApp("/finance/settings", meWith("finance.view"), serve(EMPTY).handler);
    const nav = within(await screen.findByRole("navigation", { name: "Main" }));
    expect(within(nav.getByRole("region", { name: "Workspace" })).getByRole("link", { name: "Finance" })).toHaveAttribute("href", "/finance/contracts");
    expect(within(await screen.findByRole("navigation", { name: "Settings" })).getByRole("link", { name: "Invoices" })).toHaveAttribute("aria-current", "page");
    // the Settings area holds it, as it holds Roles and Staff; a finance-only person's Settings opens it
    expect(nav.getByRole("link", { name: "Settings" })).toHaveAttribute("href", "/settings");
    expect(within(screen.getByRole("navigation", { name: "Settings" })).getAllByRole("link").map((link) => link.textContent)).toEqual(["General", "Security", "Invoices"]);

    expect(await screen.findByText("No default share yet. Each contract is given its own.")).toBeVisible();
    const share = card("Revenue share");
    expect(share).not.toHaveTextContent("%");
    expect(within(share).getByRole("combobox", { name: "Students counted by" })).toHaveTextContent("Not chosen");
    const invoices = within(card("Invoices"));
    expect(invoices.getByLabelText("Due after")).toHaveValue("14");
    expect(invoices.getByLabelText("Suggest stopping the service after")).toHaveValue("30");
    for (const field of screen.getAllByRole("textbox")) expect(field).toBeDisabled();
    for (const field of screen.getAllByRole("combobox")) expect(field).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    expect(screen.getByText(/Only someone who may change the finance settings can edit these/)).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/finance/"))).toEqual(["GET /api/finance/settings/"]);
  });

  it("shows the default terms as stored: the bands, a negotiated band, the count and the currency", async () => {
    renderApp("/finance/settings", meWith("finance.view"), serve(BANDED).handler);
    const bands = await screen.findByRole("table", { name: "Student bands" });
    const rows = within(bands).getAllByRole("row").slice(1).map((row) => row.textContent);
    expect(rows).toEqual(["17.77 %", "10,000Negotiated per contract"]);
    expect(screen.getByText("Student bands", { selector: "dd" })).toBeVisible();
    expect(screen.getByRole("combobox", { name: "Students counted by" })).toHaveTextContent("Active students (30 days)");
    expect(screen.getByText("Rate for a negotiated band").nextSibling).toHaveTextContent("Not set");
  });

  it("without clients.business_metrics the default terms show the model and say the rest is hidden", async () => {
    // the API leaves the numbers out and says so
    const hidden: FinanceSettings = { ...BANDED, commission: "hidden", commission_terms: { model: "student_band", currency: "XXX" } };
    renderApp("/finance/settings", meWith("finance.view"), serve(hidden).handler);
    expect(await screen.findByText(/Your role does not see its numbers, so it cannot change them/)).toBeVisible();
    const page = card("Revenue share");
    expect(within(page).getByText("Student bands")).toBeVisible();
    expect(within(page).queryByRole("table", { name: "Student bands" })).toBeNull();
    expect(page).not.toHaveTextContent("%");
    expect(page).not.toHaveTextContent("Rate for a negotiated band");
  });

  it("a writer without clients.business_metrics edits the rest and never sends the hidden terms", async () => {
    const user = userEvent.setup();
    const hidden: FinanceSettings = { ...BANDED, commission: "hidden", commission_terms: { model: "student_band", currency: "XXX" } };
    const { handler, bodies } = serve(hidden);
    renderApp("/finance/settings", meWith("finance.manage"), handler);
    const dialog = await cardOf("Invoices");
    expect(screen.queryByRole("combobox", { name: "Commission model" })).toBeNull();
    expect(dialog.getByRole("button", { name: "Save" })).toBeDisabled(); // nothing changed: the hidden terms are no change
    await user.clear(dialog.getByLabelText("Due after"));
    await user.type(dialog.getByLabelText("Due after"), "20");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    await confirmStepUp(user);
    await waitFor(() => expect(bodies).toEqual([{ version: 1, payment_terms_days: 20 }]));
  });

  it("finance.manage saves each form alone, with only what changed, on the version opened, after a fresh code", async () => {
    const user = userEvent.setup();
    let current = EMPTY;
    const { handler, bodies } = serve(EMPTY, async (request) => {
      current = { ...current, ...(await request.json()) as object, version: current.version + 1 };
      return Response.json(current);
    });
    const { fetch } = renderApp("/finance/settings", meWith("finance.manage"), handler);
    const invoices = await cardOf("Invoices");
    const share = await cardOf("Revenue share");
    expect(share.getByRole("button", { name: "Save" })).toBeDisabled();
    await chooseOption(user, share.getByRole("combobox", { name: "Commission model" }), "Percent of sales");
    // the panel offers no rate: the field starts empty
    expect(share.getByLabelText("Rate (%)")).toHaveValue("");
    await user.type(share.getByLabelText("Rate (%)"), "7.5");
    await chooseOption(user, share.getByRole("combobox", { name: "Currency" }), "USD");
    await user.clear(invoices.getByLabelText("Due after"));
    await user.type(invoices.getByLabelText("Due after"), "20");
    await user.click(share.getByRole("button", { name: "Save" }));
    await confirmStepUp(user);
    const terms = { model: "percent", rate_bp: 750, minimum_minor: null, bands: null, currency: "USD" };
    await waitFor(() => expect(share.getByRole("button", { name: "Save" })).toBeDisabled());
    expect(bodies).toEqual([{ version: 1, commission_terms: terms }]);
    // the other form keeps its edit, and is saved on the version the first save made
    expect(invoices.getByLabelText("Due after")).toHaveValue("20");
    await user.click(invoices.getByRole("button", { name: "Save" }));
    await confirmStepUp(user);
    await waitFor(() => expect(bodies).toEqual([{ version: 1, commission_terms: terms }, { version: 2, payment_terms_days: 20 }]));
    expect(requestsOf(fetch).join("\n")).not.toContain("135790");
  });

  it("the invoice footer is one line, sent trimmed; a missing company name points to General", async () => {
    const user = userEvent.setup();
    const { handler, bodies } = serve(EMPTY);
    renderApp("/finance/settings", meWith("finance.manage"), handler);
    const invoices = await cardOf("Invoices");
    expect(invoices.getByRole("link", { name: "Write it in General" })).toHaveAttribute("href", "/settings");
    await user.type(invoices.getByLabelText("Invoice footer"), " Thank you.{enter}See you ");
    expect(invoices.getByLabelText("Invoice footer")).toHaveValue(" Thank you. See you ");
    await user.click(invoices.getByRole("button", { name: "Save" }));
    await confirmStepUp(user);
    await waitFor(() => expect(bodies).toEqual([{ version: 1, invoice_footer: "Thank you. See you" }]));
  });

  it("edits the bands: a band without a rate is negotiated, and an empty default clears it", async () => {
    const user = userEvent.setup();
    const { handler, bodies } = serve(BANDED);
    renderApp("/finance/settings", meWith("finance.manage"), handler);
    const dialog = await cardOf("Revenue share");
    expect(dialog.getByLabelText("Band 1: rate (%)")).toHaveValue("7.77");
    expect(dialog.getByLabelText("Band 2: rate (%)")).toHaveValue("");
    await user.click(dialog.getByRole("button", { name: "Add band" }));
    await user.type(dialog.getByLabelText("Band 3: from students"), "20000");
    await user.type(dialog.getByLabelText("Band 3: rate (%)"), "5");
    await user.click(dialog.getByRole("button", { name: "Save" }));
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
    const dialog = await cardOf("Revenue share");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Commission model" }), "No default share");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    await confirmStepUp(user);
    await waitFor(() => expect(bodies).toEqual([{ version: 1, commission_terms: null }]));
  });

  it("checks what was typed before anything is sent", async () => {
    const user = userEvent.setup();
    const { handler, bodies } = serve(EMPTY);
    const { fetch } = renderApp("/finance/settings", meWith("finance.manage"), handler);
    const dialog = await cardOf("Revenue share");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Commission model" }), "Minimum or percent");
    await user.type(dialog.getByLabelText("Rate (%)"), "7.555");
    await user.type(dialog.getByLabelText("Minimum per month"), "100");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    const invoices = await cardOf("Invoices");
    expect(await dialog.findByText("Write a percentage in digits, with at most two decimals.")).toBeVisible();
    expect(dialog.getByText("Give the currency first: the amount is in it.")).toBeVisible();
    await user.clear(invoices.getByLabelText("Suggest stopping the service after"));
    await user.type(invoices.getByLabelText("Suggest stopping the service after"), "400");
    await user.click(invoices.getByRole("button", { name: "Save" }));
    expect(await invoices.findByText("Give a whole number of days from 1 to 365.")).toBeVisible();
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
    const dialog = await cardOf("Invoices");
    await user.clear(dialog.getByLabelText("Due after"));
    await user.type(dialog.getByLabelText("Due after"), "21");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    expect(await dialog.findByText(/Someone else changed this meanwhile, so nothing was saved/)).toBeVisible();
    await waitFor(() => expect(dialog.getByLabelText("Suggest stopping the service after")).toHaveValue("45"));
    expect(dialog.getByLabelText("Due after")).toHaveValue("21");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Edit finance settings" })).toBeNull());
    expect(bodies).toEqual([{ version: 1, payment_terms_days: 21 }, { version: 2, payment_terms_days: 21 }]);
    expect(requestsOf(fetch).filter((line) => line === "GET /api/finance/settings/").length).toBeGreaterThanOrEqual(2);
  });

  it("shows what someone else saved in the very field this person is changing, before it is replaced", async () => {
    const user = userEvent.setup();
    let current = EMPTY;
    const { handler, bodies } = serve(EMPTY, () => {
      if (current !== EMPTY) return Response.json({ ...current, overdue_proposal_days: 33, version: 3 });
      current = { ...EMPTY, version: 2, overdue_proposal_days: 60, payment_terms_days: 21 };
      return apiError(409, "stale_version", { version: 2 });
    });
    renderApp("/finance/settings", meWith("finance.manage"), (request, url) => request.method === "GET" && url.pathname === "/api/finance/settings/" ? Response.json(current) : handler(request, url));
    const invoices = await cardOf("Invoices");
    const field = invoices.getByLabelText("Suggest stopping the service after");
    await user.clear(field);
    await user.type(field, "33");
    await user.click(invoices.getByRole("button", { name: "Save" }));
    await confirmStepUp(user);
    const theirs = await invoices.findByRole("status");
    expect(within(theirs).getAllByRole("listitem").map((item) => item.textContent)).toEqual(["Suggest stopping the service after: 60 days"]);
    expect(field).toHaveValue("33");
    expect(invoices.getByLabelText("Due after")).toHaveValue("21");
    await user.click(invoices.getByRole("button", { name: "Save" }));
    await confirmStepUp(user);
    await waitFor(() => expect(invoices.queryByRole("status")).toBeNull());
    expect(bodies).toEqual([{ version: 1, overdue_proposal_days: 33 }, { version: 2, overdue_proposal_days: 33 }]);
  });

  it("says it in the other card too: that one saves on the new version next", async () => {
    const user = userEvent.setup();
    let current = BANDED;
    const { handler } = serve(BANDED, async (request) => {
      const { version, ...changes } = await request.json() as { version: number };
      if (version === current.version) return Response.json(current = { ...current, ...changes, version: version + 1 });
      return apiError(409, "stale_version", { version: current.version });
    });
    renderApp("/finance/settings", meWith("finance.manage", "clients.business_metrics"), (request, url) => request.method === "GET" && url.pathname === "/api/finance/settings/" ? Response.json(current) : handler(request, url));
    const invoices = await cardOf("Invoices");
    const share = await cardOf("Revenue share");
    await chooseOption(user, share.getByRole("combobox", { name: "Students counted by" }), "Not chosen");
    await user.clear(invoices.getByLabelText("Due after"));
    await user.type(invoices.getByLabelText("Due after"), "20");
    current = { ...BANDED, version: 2, commission_terms: { ...BANDED.commission_terms!, bands: [{ from_students: 1, rate_bp: 888 }] }, student_count_source: "students_total" };
    await user.click(invoices.getByRole("button", { name: "Save" }));
    await confirmStepUp(user);
    expect(await share.findByRole("status")).toHaveTextContent("Students counted by");
    expect(invoices.queryByRole("status")).toBeNull();
    // saving the first card leaves the word in the second
    await user.click(invoices.getByRole("button", { name: "Save" }));
    await confirmStepUp(user);
    await waitFor(() => expect(current.payment_terms_days).toBe(20));
    await waitFor(() => expect(invoices.getByRole("button", { name: "Save" })).toBeDisabled());
    expect(share.getByRole("status")).toHaveTextContent("Students counted by");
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
    const dialog = await cardOf("Invoices");
    await user.clear(dialog.getByLabelText("Due after"));
    await user.type(dialog.getByLabelText("Due after"), "15");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    await confirmStepUp(user);
    const alert = await dialog.findByText((text) => text.startsWith(words));
    expect(alert).toBeVisible();
    expect(dialog.queryByText(new RegExp(code))).toBeNull();
  });
});
