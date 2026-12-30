import { setupListeners } from "@reduxjs/toolkit/query/react";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { onTestFinished } from "vitest";

import { api } from "@/lib/api/api";
import { apiError, chooseDay, chooseOption, meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { CommissionTerms, Contract, ContractVersion, FinanceSettings } from "./financeApi";

// Made-up clients and numbers, in the test currency XXX.
const TERMS = (patch: Partial<CommissionTerms>): CommissionTerms => ({
  model: "percent", rate_bp: null, tiers: null, bands: null, minimum_minor: null, cap_minor: null, base: "paid_orders",
  currency: "XXX", has_rate: false, ...patch,
});
const VERSION = (patch: Partial<ContractVersion>): ContractVersion => ({
  id: "v", version: 1, starts_on: "2020-01-01", ends_on: null, plan: "Standard", package: null, base_fee_minor: 150_000,
  currency: "XXX", billing_period: "month", payment_terms_days: null, signed_on: "2019-12-20", created_at: "2019-12-20T10:00:00Z",
  commission_terms: null, ...patch,
});
const A: Contract = {
  id: "k1", client: { id: "c1", name: "Demo Client A", slug: "demo-a" }, number: "A-001", ends_on: null, end_reason: "",
  ended_at: null, version: 2, created_at: "2019-12-20T10:00:00Z", commission: "shown",
  versions: [
    VERSION({ id: "v1", version: 1, starts_on: "2020-01-01", ends_on: "2020-06-30", commission_terms: TERMS({ rate_bp: 500, has_rate: true }) }),
    VERSION({
      id: "v2", version: 2, starts_on: "2020-07-01", plan: "Growth", base_fee_minor: 200_000,
      commission_terms: TERMS({ model: "student_band", bands: [{ from_students: 1, rate_bp: 300 }, { from_students: 5000, rate_bp: null }], rate_bp: 250, has_rate: true }),
    }),
  ],
};
const B: Contract = {
  ...A, id: "k2", client: { id: "c2", name: "Demo Client B", slug: "demo-b" }, number: "B-001", ends_on: "2021-12-31",
  end_reason: "Moved to another plan", ended_at: "2021-12-01T10:00:00Z", version: 2,
  versions: [VERSION({ id: "v3", starts_on: "2021-01-01", ends_on: "2021-12-31", base_fee_minor: null, commission_terms: TERMS({ model: "flat", minimum_minor: 99_000, has_rate: true }) })],
};
const C: Contract = {
  ...A, id: "k3", client: { id: "c3", name: "Demo Client C", slug: "demo-c" }, number: "C-001", version: 1,
  versions: [VERSION({ id: "v4", starts_on: "2049-01-01" })],
};
const SETTINGS: FinanceSettings = {
  commission: "shown", commission_terms: { model: "hybrid", rate_bp: 400, minimum_minor: 50_000, bands: null, currency: null },
  student_count_source: null, payment_terms_days: 14, overdue_proposal_days: 30, company_name: null, invoice_footer: null, version: 1, updated_at: "2026-12-08T10:00:00Z",
};

interface Options {
  contracts?: Contract[];
  settings?: FinanceSettings;
  write?: (request: Request, body: Record<string, unknown>) => Response | undefined;
}

function serve({ contracts = [A, B, C], settings = SETTINGS, write }: Options = {}) {
  let proven = false;
  const bodies: Record<string, unknown>[] = [];
  const state = { contracts };
  const handler = async (request: Request, url: URL) => {
    if (url.pathname === "/api/auth/step-up/") {
      proven = true;
      return new Response(null, { status: 204 });
    }
    if (url.pathname === "/api/finance/settings/") return Response.json(settings);
    if (url.pathname === "/api/clients/") return Response.json(page([{ id: "c9", name: "Demo Client D" }]));
    if (url.pathname === "/api/clients/c9/") return Response.json({ id: "c9", name: "Demo Client D", version: 1, contacts: [] });
    if (url.pathname === "/api/finance/contracts/" && request.method === "GET") {
      const client = url.searchParams.get("client");
      const results = state.contracts.filter((row) => !client || row.client.id === client);
      // the list of every client's contracts carries more (page/financePageApi.ts); here it is empty: its tests are in page/
      return Response.json(client ? { results } : { results: [], more: false, total: 0, plans: [], counts: { all: 0, active: 0, draft: 0, ended: 0, awaiting_first_payment: 0 } });
    }
    if (request.method === "POST" && url.pathname.startsWith("/api/finance/contracts/")) {
      if (!proven) return apiError(403, "step_up_required", { purpose: "finance.contract" });
      proven = false;
      const body = await request.json() as Record<string, unknown>;
      bodies.push(body);
      return write?.(request, body) ?? Response.json(state.contracts[0], { status: 201 });
    }
    return undefined;
  };
  return { handler, bodies, state };
}

async function confirmStepUp(user: ReturnType<typeof userEvent.setup>) {
  const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
  expect(stepUp.getByText(/Record a client's contract, a new contract version or its end/)).toBeVisible();
  await user.type(stepUp.getByLabelText("Authenticator code"), "135790");
  await user.click(stepUp.getByRole("button", { name: "Confirm" }));
}

describe("Contracts", () => {
  it("a client's page lists its contracts, their versions and the terms in force; finance.view records nothing", async () => {
    const { fetch } = renderApp("/finance/contracts/c1", meWith("finance.view"), serve().handler);
    expect(await screen.findByRole("heading", { name: "Demo Client A: finance" })).toBeVisible();
    const versions = within(screen.getByRole("table", { name: "Versions of contract A-001" }));
    const rows = versions.getAllByRole("row").slice(1);
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringMatching(/^v2In force1 Jul 2020open-endedGrowthXXX 2,000.00Student bands · 2 bands/),
      expect.stringMatching(/^v11 Jan 202030 Jun 2020StandardXXX 1,500.00Percent of sales · 5 %/),
    ]);
    expect(screen.getByRole("heading", { name: "Commission terms of v2" })).toBeVisible();
    const bands = within(screen.getByRole("table", { name: "Student bands" }));
    expect(bands.getAllByRole("row").slice(1).map((row) => row.textContent)).toEqual(["13 %", "5,000Negotiated per contract"]);
    expect(screen.getByText("Rate for a negotiated band").nextSibling).toHaveTextContent("2.5 %");
    expect(screen.queryByRole("button", { name: "New version" })).toBeNull();
    expect(screen.queryByRole("button", { name: "New contract" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => !line.startsWith("GET"))).toEqual([]);
  });

  it.each([
    [["finance.view"], false],
    [["finance.view", "clients.business_metrics"], true],
  ])("shows a contract's terms exactly as the API sends them, whatever business permission (%j)", async (keys, business) => {
    const { fetch } = renderApp("/finance/contracts/c1", meWith(...keys), serve().handler);
    expect(await screen.findByText("XXX 2,000.00")).toBeVisible();
    expect(screen.getByText("Percent of sales · 5 %")).toBeVisible();
    // the client's sales (business numbers) are another page, linked only for clients.business_metrics; none is read here
    const links = screen.queryAllByRole("link", { name: "Business numbers" }).filter((link) => link.getAttribute("href") === "/clients/c1/business");
    expect(links.length).toBe(business ? 1 : 0);
    expect(requestsOf(fetch).filter((line) => line.includes("/business"))).toEqual([]);
  });

  it("a contract whose end is still ahead says it ends then, not that it ended", async () => {
    const ended = serve().state.contracts[1]!;
    renderApp("/finance/contracts/c2", meWith("finance.manage"), serve({ contracts: [{ ...ended, ends_on: "2999-12-31" }] }).handler);
    expect(await screen.findByRole("note")).toHaveTextContent("Ends on 31 Dec 2999: Moved to another plan");
  });

  it("an ended contract shows its end and reason, and takes no new version", async () => {
    renderApp("/finance/contracts/c2", meWith("finance.manage"), serve().handler);
    expect(await screen.findByRole("note")).toHaveTextContent("Ended on 31 Dec 2021: Moved to another plan");
    expect(screen.queryByRole("button", { name: "New version" })).toBeNull();
    // every contract has ended: a new one may be recorded
    expect(screen.getByRole("button", { name: "New contract" })).toBeVisible();
  });

  it("records a new version that copies the Settings' default, after a fresh code", async () => {
    const user = userEvent.setup();
    const { handler, bodies } = serve();
    renderApp("/finance/contracts/c1", meWith("finance.manage"), handler);
    await user.click(await screen.findByRole("button", { name: "New version" }));
    const dialog = within(await screen.findByRole("dialog", { name: "New version of contract A-001" }));
    // starts from the newest version's plan, fee and currency
    expect(dialog.getByLabelText("Plan")).toHaveValue("Growth");
    expect(dialog.getByLabelText("Base fee per month")).toHaveValue("2000.00");
    expect(dialog.getByRole("combobox", { name: "Currency" })).toHaveTextContent("XXX");
    await user.click(dialog.getByLabelText("Starts on"));
    await chooseDay(user, "2027-01-01");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Commission terms" }), "Copy the default from the finance settings");
    const preview = within(await dialog.findByRole("group", { name: "The default terms to copy" }));
    expect(preview.getByText("Minimum or percent")).toBeVisible();
    expect(preview.getByText("4 %")).toBeVisible();
    expect(preview.getByText("500.00")).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Record version" }));
    await confirmStepUp(user);
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "New version of contract A-001" })).toBeNull());
    expect(bodies).toEqual([{
      version: 2, starts_on: "2027-01-01", plan: "Growth", base_fee_minor: 200_000, currency: "XXX", billing_period: "month",
      signed_on: null, commission_from_settings: true,
    }]);
  });

  it("records a new version with its own terms, every number typed (none offered)", async () => {
    const user = userEvent.setup();
    const { handler, bodies } = serve();
    renderApp("/finance/contracts/c1", meWith("finance.manage"), handler);
    await user.click(await screen.findByRole("button", { name: "New version" }));
    const dialog = within(await screen.findByRole("dialog", { name: "New version of contract A-001" }));
    await user.click(dialog.getByLabelText("Starts on"));
    await chooseDay(user, "2027-01-01");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Commission terms" }), "Give this version its own terms");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Commission model" }), "Flat monthly fee");
    expect(dialog.getByLabelText("Monthly fee")).toHaveValue("");
    await user.type(dialog.getByLabelText("Monthly fee"), "2,500");
    await user.click(dialog.getByRole("button", { name: "Record version" }));
    await confirmStepUp(user);
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({
      version: 2, starts_on: "2027-01-01",
      commission_terms: { model: "flat", rate_bp: null, minimum_minor: 250_000, bands: null, base: "paid_orders", currency: "XXX" },
    });
    expect(bodies[0]).not.toHaveProperty("commission_from_settings");
  });

  const FEE: Contract = {
    ...A, versions: [VERSION({ id: "v1", commission_terms: TERMS({ model: "per_order", per_order_minor: 2_000, cap_minor: 900_000, has_rate: true }) })],
  };
  const openNewVersion = async (contract: Contract) => {
    const user = userEvent.setup();
    const served = serve({ contracts: [contract] });
    renderApp("/finance/contracts/c1", meWith("finance.manage"), served.handler);
    await user.click(await screen.findByRole("button", { name: "New version" }));
    const dialog = within(await screen.findByRole("dialog", { name: "New version of contract A-001" }));
    await user.click(dialog.getByLabelText("Starts on"));
    await chooseDay(user, "2027-01-01");
    return { user, dialog, bodies: served.bodies };
  };
  const terms = (dialog: ReturnType<typeof within>) => dialog.getByRole("combobox", { name: "Commission terms" });

  it("a fixed amount per order is shown, and a new version starts from it and its cap", async () => {
    const { user, dialog, bodies } = await openNewVersion(FEE);
    expect(screen.getAllByText(/XXX 20\.00/, { ignore: "[role=dialog] *" }).length).toBeGreaterThanOrEqual(2); // the versions table and the terms in force
    await chooseOption(user, terms(dialog), "Give this version its own terms");
    expect(dialog.getByLabelText("Amount per order")).toHaveValue("20.00");
    expect(dialog.getByLabelText("Cap per month")).toHaveValue("9000.00");
    expect(dialog.queryByText(/As chosen here/)).toBeNull();
    await user.clear(dialog.getByLabelText("Amount per order"));
    expect(dialog.getByText(/this version will not: Amount per order XXX 20\.00\./)).toBeVisible();
    await user.type(dialog.getByLabelText("Amount per order"), "22,50"); // a decimal comma is refused, never 2250
    await user.click(dialog.getByRole("button", { name: "Record version" }));
    expect(bodies).toEqual([]);
    await user.clear(dialog.getByLabelText("Amount per order"));
    await user.type(dialog.getByLabelText("Amount per order"), "22.50");
    await user.click(dialog.getByRole("button", { name: "Record version" }));
    await confirmStepUp(user);
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]!.commission_terms).toEqual({
      model: "per_order", rate_bp: null, minimum_minor: null, bands: null, per_order_minor: 2_250, cap_minor: 900_000, base: "paid_orders", currency: "XXX",
    });
  });

  it("warns before a new version drops the fixed amount per order, whatever is chosen in its place", async () => {
    const { user, dialog } = await openNewVersion(FEE);
    expect(dialog.queryByText(/As chosen here/)).toBeNull();
    for (const choice of ["No commission terms", "Copy the default from the finance settings"]) {
      await chooseOption(user, terms(dialog), choice);
      expect(dialog.getByText(/this version will not: Amount per order XXX 20\.00 · Cap per month XXX 9,000\.00\./)).toBeVisible();
    }
    await chooseOption(user, terms(dialog), "Give this version its own terms");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Commission model" }), "Percent of sales");
    expect(dialog.getByText(/this version will not: Amount per order XXX 20\.00/)).toBeVisible();
  });

  it("never fills the monthly fee in from a minimum, says which limit alone is left out, and that 0 bills nothing", async () => {
    const { user, dialog } = await openNewVersion({ ...FEE, versions: [VERSION({ id: "v1", commission_terms: TERMS({ model: "per_order", per_order_minor: 2_000, minimum_minor: 10_000, cap_minor: 900_000, has_rate: true }) })] });
    await chooseOption(user, terms(dialog), "Give this version its own terms");
    expect(dialog.getByLabelText("Minimum per month")).toHaveValue("100.00");
    await user.clear(dialog.getByLabelText("Cap per month"));
    expect(dialog.getByText(/this version will not: Cap per month XXX 9,000\.00\./)).toBeVisible();
    await user.type(dialog.getByLabelText("Cap per month"), "0");
    expect(dialog.getByText("A cap of 0 bills nothing. Leave it empty for no cap.")).toBeVisible();
    await chooseOption(user, dialog.getByRole("combobox", { name: "Commission model" }), "Flat monthly fee");
    expect(dialog.getByLabelText("Monthly fee")).toHaveValue("");
    expect(dialog.getByText(/Minimum per month XXX 100\.00/)).toBeVisible();
  });

  it("warns without the amount when the role cannot see it", async () => {
    const { user, dialog } = await openNewVersion({
      ...FEE, commission: "hidden", versions: [VERSION({ id: "v1", commission_terms: { model: "per_order", base: "paid_orders", currency: "XXX", has_rate: true } })],
    });
    await chooseOption(user, terms(dialog), "No commission terms");
    expect(dialog.getByText(/hidden for your role/)).toBeVisible();
    // a new amount typed here still leaves out a minimum or a cap this person cannot see
    await chooseOption(user, terms(dialog), "Give this version its own terms");
    await user.type(dialog.getByLabelText("Amount per order"), "20");
    expect(dialog.getByText(/None of them is copied/)).toBeVisible();
  });

  it("without clients.business_metrics the default to copy shows the model and says the rest is hidden", async () => {
    const user = userEvent.setup();
    const { handler } = serve({ settings: { ...SETTINGS, commission: "hidden", commission_terms: { model: "hybrid", currency: null } } });
    renderApp("/finance/contracts/c1", meWith("finance.manage"), handler);
    await user.click(await screen.findByRole("button", { name: "New version" }));
    const dialog = within(await screen.findByRole("dialog", { name: "New version of contract A-001" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Commission terms" }), "Copy the default from the finance settings");
    const preview = within(await dialog.findByRole("group", { name: "The default terms to copy" }));
    expect(preview.getByText("the default terms (hidden: needs clients.business_metrics)")).toBeVisible();
    expect(preview.getByText("Minimum or percent")).toBeVisible();
    expect(preview.queryByText("Not set")).toBeNull();
  });

  it("asks for every required choice before anything is sent", async () => {
    const user = userEvent.setup();
    const { handler, bodies } = serve();
    renderApp("/finance/contracts/c1", meWith("finance.manage"), handler);
    await user.click(await screen.findByRole("button", { name: "New version" }));
    const dialog = within(await screen.findByRole("dialog", { name: "New version of contract A-001" }));
    await user.click(dialog.getByRole("button", { name: "Record version" }));
    expect(await dialog.findByText("Choose the day this version starts.")).toBeVisible();
    expect(dialog.getByText("Choose the commission terms.")).toBeVisible();
    expect(bodies).toEqual([]);
  });

  it("without a default in the Settings, says so, and the server's refusal is shown in words", async () => {
    const user = userEvent.setup();
    const { handler } = serve({ settings: { ...SETTINGS, commission_terms: null }, write: () => apiError(409, "no_default_terms") });
    renderApp("/finance/contracts/c1", meWith("finance.manage"), handler);
    await user.click(await screen.findByRole("button", { name: "New version" }));
    const dialog = within(await screen.findByRole("dialog", { name: "New version of contract A-001" }));
    await user.click(dialog.getByLabelText("Starts on"));
    await chooseDay(user, "2027-01-01");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Commission terms" }), "Copy the default from the finance settings");
    expect(await dialog.findByText(/The finance settings have no default commission terms yet. Give this version its own terms, or none./)).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Record version" }));
    await confirmStepUp(user);
    expect(await dialog.findByText("The finance settings have no default commission terms yet. Set them first, or give this version its own terms.")).toBeVisible();
    expect(dialog.queryByText(/no_default_terms/)).toBeNull();
  });

  it.each([
    ["version_overlap", "A new version must start after the newest one: versions never overlap and are never changed."],
    ["commission_model_retired", "The tiered model is retired. Choose student bands, a flat monthly fee, minimum or percent, or percent."],
    ["contract_ended", "This contract has ended, so it takes no new version. Record a new contract instead."],
  ])("the refusal %s is shown in words", async (code, words) => {
    const user = userEvent.setup();
    const { handler } = serve({ write: () => apiError(code === "commission_model_retired" ? 400 : 409, code) });
    renderApp("/finance/contracts/c1", meWith("finance.manage"), handler);
    await user.click(await screen.findByRole("button", { name: "New version" }));
    const dialog = within(await screen.findByRole("dialog", { name: "New version of contract A-001" }));
    await user.click(dialog.getByLabelText("Starts on"));
    await chooseDay(user, "2027-01-01");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Commission terms" }), "No commission terms");
    await user.click(dialog.getByRole("button", { name: "Record version" }));
    await confirmStepUp(user);
    expect(await dialog.findByText(words)).toBeVisible();
  });

  it("someone else's version meanwhile: the contract is reloaded and the next try names its new version", async () => {
    const user = userEvent.setup();
    let refuse = true;
    const { handler, bodies, state } = serve({
      write: () => {
        if (!refuse) return undefined;
        refuse = false;
        state.contracts = [{ ...A, version: 3, number: "A-001b" }, B, C];
        return apiError(409, "stale_version", { version: 3 });
      },
    });
    renderApp("/finance/contracts/c1", meWith("finance.manage"), handler);
    await user.click(await screen.findByRole("button", { name: "New version" }));
    const dialog = within(await screen.findByRole("dialog", { name: "New version of contract A-001" }));
    await user.click(dialog.getByLabelText("Starts on"));
    await chooseDay(user, "2027-01-01");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Commission terms" }), "No commission terms");
    await user.click(dialog.getByRole("button", { name: "Record version" }));
    await confirmStepUp(user);
    expect(await dialog.findByText(/Someone else changed this meanwhile, so nothing was saved/)).toBeVisible();
    // the dialog shows the reloaded contract (its number is in the title), so the next try names its version
    expect(await screen.findByRole("dialog", { name: "New version of contract A-001b" })).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Record version" }));
    await confirmStepUp(user);
    await waitFor(() => expect(bodies.map((body) => body.version)).toEqual([2, 3]));
    expect(bodies[1]).not.toHaveProperty("commission_terms");
  });

  it("records a new contract from the list, choosing the client (finance.manage and a client reader)", async () => {
    const user = userEvent.setup();
    const { handler, bodies } = serve({ write: () => Response.json({ ...A, client: { id: "c9", name: "Demo Client D", slug: "demo-d" } }, { status: 201 }) });
    const { router } = renderApp("/finance/contracts", meWith("finance.manage", "clients.view"), handler);
    await user.click(await screen.findByRole("button", { name: "New contract" }));
    const dialog = within(await screen.findByRole("dialog", { name: "New contract" }));
    await chooseOption(user, await dialog.findByRole("combobox", { name: "Client" }), "Demo Client D");
    await user.type(dialog.getByLabelText("Contract number"), "D-001");
    await user.click(dialog.getByLabelText("First version starts on"));
    await chooseDay(user, "2027-01-01");
    await user.type(dialog.getByLabelText("Plan"), "Starter");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Currency" }), "USD");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Commission terms" }), "No commission terms");
    await user.click(dialog.getByRole("button", { name: "Record contract" }));
    await confirmStepUp(user);
    await waitFor(() => expect(router.state.location.pathname).toBe("/clients/c9")); // a client reader lands on the hub's Money tab
    expect(bodies).toEqual([{
      client: "c9", number: "D-001",
      first_version: { starts_on: "2027-01-01", plan: "Starter", base_fee_minor: null, currency: "USD", billing_period: "month", signed_on: null },
    }]);
  });

  it("a new version keeps offering the hidden currency the contract has, after another is picked and after a reload too", async () => {
    const user = userEvent.setup();
    let contract: Contract = { ...A, versions: [VERSION({ id: "v1", currency: "GBP" })] };
    const row = (name: string, is_active: boolean) => ({ id: name, name, order: 1, is_active, is_default: name === "EGP", version: 1 });
    const { store } = renderApp("/finance/contracts/c1", meWith("finance.manage"), (request, url) => (
      url.pathname === "/api/catalogs/currencies/" ? Response.json({ results: [row("EGP", true), row("USD", true), row("GBP", false)] }) : serve({ contracts: [contract] }).handler(request, url)));
    await user.click(await screen.findByRole("button", { name: "New version" }));
    const field = within(await screen.findByRole("dialog", { name: /^New version of contract/ })).getByRole("combobox", { name: "Currency" });
    expect(field).toHaveTextContent("GBP");
    await chooseOption(user, field, "USD");
    contract = { ...contract, version: contract.version + 1, versions: [...contract.versions, VERSION({ id: "v2", version: 2, currency: "EGP", plan: "Reloaded" })] };
    store.dispatch(api.util.invalidateTags(["Contracts"])); // as a refused save does
    expect(await screen.findAllByText("Reloaded")).not.toHaveLength(0);
    expect(field).toHaveTextContent("USD");
    await user.click(field);
    await waitFor(() => expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual(["EGP", "USD", "GBP · Hidden"]));
  });

  it("a new contract starts on the company's default currency and never offers a hidden one", async () => {
    const user = userEvent.setup();
    const { handler } = serve();
    const listed = [{ id: "s", name: "SAR", order: 1, is_active: true, is_default: true, version: 1 }, { id: "u", name: "USD", order: 2, is_active: true, is_default: false, version: 1 }, { id: "e", name: "EGP", order: 3, is_active: false, is_default: false, version: 1 }];
    renderApp("/finance/contracts", meWith("finance.manage", "clients.view"), (request, url) => (url.pathname === "/api/catalogs/currencies/" ? Response.json({ results: listed }) : handler(request, url)));
    await user.click(await screen.findByRole("button", { name: "New contract" }));
    const dialog = within(await screen.findByRole("dialog", { name: "New contract" }));
    await waitFor(() => expect(dialog.getByRole("combobox", { name: "Currency" })).toHaveTextContent("SAR"));
    await user.click(dialog.getByRole("combobox", { name: "Currency" }));
    expect((await screen.findAllByRole("option")).map((option) => option.textContent)).toEqual(["SAR", "USD"]);
  });

  describe("the plan is picked from the packages in Settings", () => {
    const pack = (id: string, name: string) => ({ id, name, description: "", features: [], archived: false, archived_at: null, version: 1, updated_at: "2026-12-01T10:00:00Z", clients: 0, outdated: 0 });
    const READER = ["finance.manage", "features.manage"];
    async function open(packages: () => Response, { keys = READER, contracts = [A] }: { keys?: string[]; contracts?: Contract[] } = {}) {
      const user = userEvent.setup();
      const { handler, bodies } = serve({ contracts });
      const view = renderApp("/finance/contracts/c1", meWith(...keys), (request, url) => (url.pathname === "/api/features/packages/" ? packages() : handler(request, url)));
      await user.click(await screen.findByRole("button", { name: "New version" }));
      const dialog = within(await screen.findByRole("dialog", { name: /^New version of contract/ }));
      return { ...view, user, dialog, bodies };
    }
    const list = (...rows: object[]) => () => Response.json({ results: rows });
    async function record({ user, dialog }: Awaited<ReturnType<typeof open>>) {
      await user.click(dialog.getByLabelText("Starts on"));
      await chooseDay(user, "2027-01-01");
      await chooseOption(user, dialog.getByRole("combobox", { name: "Commission terms" }), "No commission terms");
      await user.click(dialog.getByRole("button", { name: "Record version" }));
      await confirmStepUp(user);
    }

    it("offers the packages and the recorded plan, and records the picked one with its package; the fee stays as it was", async () => {
      const view = await open(list(pack("p1", "Courses only"), pack("p2", "Everything")));
      const { user, dialog, bodies } = view;
      const plan = await dialog.findByRole("combobox", { name: "Plan" });
      await user.click(plan);
      await waitFor(() => expect(screen.getAllByRole("option").map((option) => option.textContent?.replace(/[\u2068\u2069]/g, ""))).toEqual(["Courses only", "Everything", "Growth"]));
      await user.click(screen.getByRole("option", { name: /Everything/ }));
      expect(dialog.getByLabelText("Base fee per month")).toHaveValue("2000.00"); // packages have no price to fill in
      expect(dialog.getByRole("link", { name: "Add a package in Settings" })).toHaveAttribute("target", "_blank");
      await record(view);
      await waitFor(() => expect(bodies).toHaveLength(1));
      expect(bodies[0]).toMatchObject({ plan: "Everything", package: "p2" });
    });

    it("offers a package added in Settings meanwhile, and keeps what was typed in the form", async () => {
      const rows = [pack("p1", "Everything")];
      const { user, dialog, store } = await open(() => Response.json({ results: rows }));
      onTestFinished(setupListeners(store.dispatch)); // as App does
      await user.clear(dialog.getByLabelText("Base fee per month"));
      await user.type(dialog.getByLabelText("Base fee per month"), "750");
      rows.push(pack("p2", "Just added"));
      fireEvent.focus(window);
      await user.click(await dialog.findByRole("combobox", { name: "Plan" }));
      expect(await screen.findByRole("option", { name: /Just added/ })).toBeVisible();
      expect(screen.getByLabelText("Base fee per month")).toHaveValue("750");
    });

    it("keeps the package of the plan it was recorded with, renamed since, while the plan stays", async () => {
      const renamed = { ...A, versions: [VERSION({ id: "v1", plan: "Growth", package: "p1" })] };
      const view = await open(list(pack("p1", "Growth 2027")), { contracts: [renamed] });
      expect(await view.dialog.findByRole("combobox", { name: "Plan" })).toHaveTextContent("Growth");
      await record(view);
      await waitFor(() => expect(view.bodies).toHaveLength(1));
      expect(view.bodies[0]).toMatchObject({ plan: "Growth", package: "p1" });
    });

    it("keeps the plan that came with the contract when someone else records another one meanwhile", async () => {
      const old = { ...A, versions: [VERSION({ id: "v1", plan: "Old typed", package: null })] };
      let contract: Contract = old;
      const user = userEvent.setup();
      const { handler } = serve({ contracts: [old] });
      const { store } = renderApp("/finance/contracts/c1", meWith(...READER), async (request, url) => {
        if (url.pathname === "/api/features/packages/") return list(pack("p1", "Gold"))();
        const answer = await handler(request, url);
        if (request.method !== "GET" || !answer || contract === old || !url.pathname.includes("/contracts")) return answer;
        return new Response((await answer.text()).replaceAll("Old typed", "Scale"), { status: answer.status, headers: answer.headers });
      });
      await user.click(await screen.findByRole("button", { name: "New version" }));
      const dialog = within(await screen.findByRole("dialog", { name: /^New version of contract/ }));
      expect(await dialog.findByRole("combobox", { name: "Plan" })).toHaveTextContent("Old typed");
      contract = { ...old, version: old.version + 1 };
      store.dispatch(api.util.invalidateTags(["Contracts"])); // as a refused save does
      await user.click(dialog.getByRole("combobox", { name: "Plan" }));
      await waitFor(() => expect(screen.getAllByRole("option").map((option) => option.textContent?.replace(/[\u2068\u2069]/g, ""))).toEqual(["Gold", "Scale", "Old typed"]));
    });

    it("is typed when the role may not read packages, says so, and asks for no package", async () => {
      const view = await open(list(pack("p1", "Everything")), { keys: ["finance.manage"] });
      const { dialog, user, fetch, bodies } = view;
      expect(await dialog.findByText(/Your role cannot read the packages/)).toBeVisible();
      const plan = dialog.getByRole("textbox", { name: "Plan" });
      expect(plan).toHaveValue("Growth");
      await user.type(plan, " plus");
      expect(dialog.queryByRole("link", { name: /package|list/ })).toBeNull();
      await record(view);
      await waitFor(() => expect(bodies).toHaveLength(1));
      expect(bodies[0]).toMatchObject({ plan: "Growth plus" });
      expect(requestsOf(fetch).filter((line) => line.includes("/features/packages/"))).toEqual([]);
    });

    const WORDS = {
      en: { add: "New contract", save: "Record contract", plan: "Plan", none: "There are no packages. Add one from the lists.", link: "Manage this list", off: "It cannot be saved: there is no package to choose.", failed: "Could not load the packages.", wait: "It cannot be saved until the packages load.", again: "Try again" },
      ar: { add: "عقد جديد", save: "سجّل العقد", plan: "الباقة", none: "مفيش باقات، ضيف من القوايم", link: "إدارة القايمة", off: "مينفعش يتسجّل: مفيش باقة تختارها.", failed: "ما قدرناش نحمّل الباقات.", wait: "مينفعش يتسجّل لحد ما الباقات تتحمّل.", again: "جرّب تاني" },
    };
    /** The new contract's form, for a client whose only contract has ended. */
    async function openNew(language: "en" | "ar", packages: () => Response) {
      const user = userEvent.setup();
      const { handler, bodies } = serve({ contracts: [B] });
      const view = renderApp("/finance/contracts/c2", { ...meWith(...READER), language }, (request, url) => (url.pathname === "/api/features/packages/" ? packages() : handler(request, url)));
      onTestFinished(setupListeners(view.store.dispatch)); // as App does
      await user.click(await screen.findByRole("button", { name: WORDS[language].add }));
      return { ...view, user, bodies, dialog: within(await screen.findByRole("dialog")) };
    }

    it.each(["en", "ar"] as const)("with no packages says so with the link to the list, types nothing and cannot be saved, until one is added (%s)", async (language) => {
      const words = WORDS[language];
      const rows: object[] = [];
      const { dialog, bodies } = await openNew(language, () => Response.json({ results: rows }));
      expect(await dialog.findByText(words.none)).toBeVisible();
      const link = dialog.getByRole("link", { name: words.link });
      expect(link).toHaveAttribute("href", "/packages");
      expect(link).toHaveAttribute("target", "_blank");
      expect(dialog.queryByRole("textbox", { name: words.plan })).toBeNull();
      const save = dialog.getByRole("button", { name: words.save });
      expect(save).toBeDisabled();
      expect(save).toHaveAccessibleDescription(words.off);
      fireEvent.submit(save.closest("form")!);
      expect(bodies).toEqual([]);
      rows.push(pack("p7", "Gold"));
      fireEvent.focus(window); // back from the list's tab
      expect(await dialog.findByRole("combobox", { name: words.plan })).toBeVisible();
      expect(save).toBeEnabled();
    });

    it.each(["en", "ar"] as const)("packages that did not load say so with Try again, and nothing can be saved until they do (%s)", async (language) => {
      const words = WORDS[language];
      let answer = () => apiError(500, "server_error");
      const { dialog, user } = await openNew(language, () => answer());
      expect(await dialog.findByText(words.failed)).toBeVisible();
      expect(dialog.queryByText(/contract's plan|باقة العقد/)).toBeNull(); // a new contract has none
      expect(dialog.queryByRole("textbox", { name: words.plan })).toBeNull();
      const save = dialog.getByRole("button", { name: words.save });
      expect(save).toBeDisabled();
      expect(save).toHaveAccessibleDescription(words.wait);
      answer = list(pack("p1", "Gold"));
      await user.click(dialog.getByRole("button", { name: words.again }));
      expect(await dialog.findByRole("combobox", { name: words.plan })).toBeVisible();
      expect(save).toBeEnabled();
    });

    it("a new version waits for the packages too, and still shows the contract's own plan", async () => {
      const { dialog } = await open(() => apiError(500, "server_error"));
      expect(await dialog.findByText("Could not load the packages.")).toBeVisible();
      expect(dialog.getByText("The contract's plan: Growth")).toBeVisible();
      expect(dialog.queryByRole("textbox", { name: "Plan" })).toBeNull();
      expect(dialog.getByRole("button", { name: "Record version" })).toBeDisabled();
    });

    it("with no packages a contract's own plan can still be recorded again, and nothing else", async () => {
      const view = await open(list());
      expect(await view.dialog.findByText("There are no packages. Add one from the lists.")).toBeVisible();
      expect(view.dialog.getByRole("link", { name: "Manage this list" })).toBeVisible();
      await view.user.click(view.dialog.getByRole("combobox", { name: "Plan" }));
      expect((await screen.findAllByRole("option")).map((option) => option.textContent?.replace(/[\u2068\u2069]/g, ""))).toEqual(["Growth"]);
      await view.user.keyboard("{Escape}");
      await record(view);
      await waitFor(() => expect(view.bodies).toHaveLength(1));
      expect(view.bodies[0]).toMatchObject({ plan: "Growth" });
    });
  });

  it("a client without a contract: its name from the client list, and a new contract for it", async () => {
    const user = userEvent.setup();
    const { handler, bodies } = serve({ write: () => Response.json(A, { status: 201 }) });
    renderApp("/finance/contracts/c9?tab=contract", meWith("finance.manage", "clients.view"), handler);
    expect(await screen.findByText("No contract yet")).toBeVisible();
    expect(await screen.findByRole("heading", { name: "Demo Client D: finance" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "New contract" }));
    const dialog = within(await screen.findByRole("dialog", { name: "New contract for Demo Client D" }));
    expect(dialog.queryByRole("combobox", { name: "Client" })).toBeNull();
    await user.type(dialog.getByLabelText("Contract number"), "D-001");
    await user.click(dialog.getByLabelText("First version starts on"));
    await chooseDay(user, "2027-01-01");
    await user.type(dialog.getByLabelText("Plan"), "Starter");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Currency" }), "USD");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Commission terms" }), "No commission terms");
    await user.click(dialog.getByRole("button", { name: "Record contract" }));
    await confirmStepUp(user);
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({ client: "c9", number: "D-001" });
  });
});
