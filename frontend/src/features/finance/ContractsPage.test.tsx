import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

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
  student_count_source: null, payment_terms_days: 14, overdue_proposal_days: 30, company_name: null, version: 1, updated_at: "2026-12-08T10:00:00Z",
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
      return Response.json({ results: state.contracts.filter((row) => !client || row.client.id === client) });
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

function rowNames() {
  const table = screen.getByRole("table", { name: "Contracts" });
  return within(table).queryAllByRole("link").map((link) => link.textContent);
}

describe("Contracts", () => {
  it("lists each client with its current contract, with the state tabs' counts, the search and the filter", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/finance/contracts", meWith("finance.view"), serve().handler);
    await waitFor(() => expect(rowNames()).toEqual(["Demo Client A", "Demo Client B", "Demo Client C"]));
    const tabs = within(screen.getByRole("group", { name: "Contract state" }));
    expect(tabs.getAllByRole("button").map((tab) => tab.textContent)).toEqual(["All3", "In force1", "Starts later1", "Ended1"]);
    const a = within(screen.getByRole("link", { name: "Demo Client A" }).closest("tr")!);
    // the version in force today: v2's plan, fee and terms
    expect(a.getByText("Growth")).toBeVisible();
    expect(a.getByText("XXX 2,000.00")).toBeVisible();
    expect(a.getByText("Student bands")).toBeVisible();
    expect(a.getByText("In force")).toBeVisible();
    expect(a.getByText("Open-ended")).toBeVisible();
    const b = within(screen.getByRole("link", { name: "Demo Client B" }).closest("tr")!);
    expect(b.getByText("Ended")).toBeVisible();
    expect(b.getByText("None")).toBeVisible(); // no base fee

    await user.click(tabs.getByRole("button", { name: /^Ended/ }));
    await waitFor(() => expect(rowNames()).toEqual(["Demo Client B"]));
    expect(router.state.location.search).toBe("?state=ended");
    await user.click(tabs.getByRole("button", { name: /^All/ }));
    await user.type(screen.getByRole("searchbox", { name: "Search contracts" }), "C-001");
    await waitFor(() => expect(rowNames()).toEqual(["Demo Client C"]));
    expect(tabs.getAllByRole("button").map((tab) => tab.textContent)).toEqual(["All1", "In force0", "Starts later1", "Ended0"]);
    await user.clear(screen.getByRole("searchbox", { name: "Search contracts" }));

    await user.click(screen.getByRole("button", { name: /^Filter/ }));
    const drawer = within(await screen.findByRole("dialog", { name: "Filter" }));
    await user.click(drawer.getByRole("button", { name: "Commission" }));
    await chooseOption(user, drawer.getByRole("combobox", { name: "Commission model" }), "No commission terms");
    await user.click(drawer.getByRole("button", { name: "Apply Filters" }));
    await waitFor(() => expect(rowNames()).toEqual(["Demo Client C"]));

    await user.click(screen.getByRole("link", { name: "Demo Client C" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/finance/contracts/c3"));
  });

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
    expect(dialog.getByRole("radio", { name: "XXX" })).toBeChecked();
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
    await user.click(dialog.getByRole("radio", { name: "USD" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Commission terms" }), "No commission terms");
    await user.click(dialog.getByRole("button", { name: "Record contract" }));
    await confirmStepUp(user);
    await waitFor(() => expect(router.state.location.pathname).toBe("/finance/contracts/c9"));
    expect(bodies).toEqual([{
      client: "c9", number: "D-001",
      first_version: { starts_on: "2027-01-01", plan: "Starter", base_fee_minor: null, currency: "USD", billing_period: "month", signed_on: null },
    }]);
  });

  it("offers no new contract from the list without a client reader (the client list is theirs)", async () => {
    renderApp("/finance/contracts", meWith("finance.manage"), serve().handler);
    await waitFor(() => expect(rowNames()).toHaveLength(3));
    expect(screen.queryByRole("button", { name: "New contract" })).toBeNull();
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
    await user.click(dialog.getByRole("radio", { name: "USD" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Commission terms" }), "No commission terms");
    await user.click(dialog.getByRole("button", { name: "Record contract" }));
    await confirmStepUp(user);
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({ client: "c9", number: "D-001" });
  });
});
