import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, chooseOption, meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { FxRate } from "./financeApi";

// Made-up rates between the currencies USD and EGP.
const CURRENT: FxRate = {
  id: "r2", month: "2026-11", from_currency: "USD", to_currency: "EGP", rate: "48.125", source_note: "Made-up sheet",
  entered_by: { id: "u9", name: "Fin Ance" }, entered_at: "2026-12-02T09:00:00Z", current: true,
};
const OLD: FxRate = { ...CURRENT, id: "r1", rate: "47", source_note: "", entered_at: "2026-12-01T09:00:00Z", current: false };

function serve(rates: FxRate[], post?: (body: Record<string, unknown>) => Response) {
  let proven = false;
  const bodies: Record<string, unknown>[] = [];
  const handler = async (request: Request, url: URL) => {
    if (url.pathname === "/api/auth/step-up/") {
      proven = true;
      return new Response(null, { status: 204 });
    }
    if (url.pathname === "/api/finance/fx-rates/" && request.method === "GET") return Response.json({ results: rates, more: false });
    if (url.pathname === "/api/finance/fx-rates/" && request.method === "POST") {
      if (!proven) return apiError(403, "step_up_required", { purpose: "finance.fx" });
      proven = false;
      const body = (await request.clone().json()) as Record<string, unknown>;
      bodies.push(body);
      return post ? post(body) : Response.json({ ...CURRENT, id: "r3", rate: body.rate }, { status: 201 });
    }
    return undefined;
  };
  return { handler, bodies };
}

async function confirmStepUp(user: ReturnType<typeof userEvent.setup>) {
  const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
  expect(stepUp.getByText(/Enter a month's exchange rate/)).toBeVisible();
  await user.type(stepUp.getByLabelText("Authenticator code"), "246810");
  await user.click(stepUp.getByRole("button", { name: "Confirm" }));
}

async function fill(user: ReturnType<typeof userEvent.setup>, values: { month: string; from: string; to: string; rate: string; note?: string }) {
  await user.click(await screen.findByRole("button", { name: "Enter a rate" }));
  const dialog = within(await screen.findByRole("dialog", { name: "Enter an exchange rate" }));
  if (values.month) await chooseOption(user, dialog.getByRole("combobox", { name: "Month" }), values.month);
  await chooseOption(user, dialog.getByRole("combobox", { name: "From currency" }), values.from);
  await chooseOption(user, dialog.getByRole("combobox", { name: "To currency" }), values.to);
  await user.type(dialog.getByLabelText("Rate"), values.rate);
  if (values.note) await user.type(dialog.getByLabelText("Where the rate is from (optional)"), values.note);
  await user.click(dialog.getByRole("button", { name: "Save rate" }));
  return dialog;
}

describe("Exchange rates", () => {
  it("enters a rate from EGP: a cost in pounds for a client invoiced in dollars", async () => {
    const user = userEvent.setup();
    const { handler, bodies } = serve([]);
    renderApp("/finance/rates", meWith("finance.manage"), handler);
    await fill(user, { month: "Nov 2026", from: "EGP", to: "USD", rate: "0.02" });
    await confirmStepUp(user);
    await waitFor(() => expect(bodies).toEqual([{ month: "2026-11", from_currency: "EGP", to_currency: "USD", rate: "0.02", source_note: "", replaces: null }]));
  });

  it("is refused without a finance reader permission, even with the revenue permissions", async () => {
    const { fetch } = renderApp("/finance/rates", meWith("finance.revenue", "clients.business_metrics", "servers.costs"));
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/finance/"))).toEqual([]);
  });

  it("finance.view reads every rate, the one in use and the replaced one, and has nothing to enter", async () => {
    renderApp("/finance/rates", meWith("finance.view"), serve([CURRENT, OLD]).handler);
    const table = await screen.findByRole("table", { name: "Exchange rates" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows.map((row) => within(row).getAllByRole("cell").slice(1).map((cell) => cell.textContent))).toEqual([
      ["1 USD = 48.125 EGPIn use", "Made-up sheet", expect.stringMatching(/^Fin Ance2 Dec 2026/), "In use"],
      ["1 USD = 47 EGPReplaced", "—", expect.stringMatching(/^Fin Ance1 Dec 2026/), "Replaced"],
    ]);
    expect(within(rows[0]!).getAllByRole("cell")[0]).toHaveTextContent(/^Nov 2026/);
    expect(screen.queryByRole("button", { name: "Enter a rate" })).toBeNull();
    expect(screen.getByText("Only someone who may change the finance settings can enter a rate.")).toBeVisible();
    expect(within(screen.getByRole("navigation", { name: "Settings" })).getAllByRole("link").map((link) => link.textContent))
      .toEqual(["General", "Security", "Invoices"]);
    expect(within(screen.getByRole("navigation", { name: "Invoices" })).getAllByRole("link").map((link) => link.textContent)).toEqual(["Finance settings", "Exchange rates"]);
  });

  it("finance.manage enters a rate as a string, naming the rate it replaces, after a fresh code", async () => {
    const user = userEvent.setup();
    const { handler, bodies } = serve([CURRENT, OLD]);
    const { fetch } = renderApp("/finance/rates", meWith("finance.manage"), handler);
    await fill(user, { month: "Nov 2026", from: "USD", to: "EGP", rate: "49.5", note: "Made-up bank" });
    await confirmStepUp(user);
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Enter an exchange rate" })).toBeNull());
    expect(bodies).toEqual([{ month: "2026-11", from_currency: "USD", to_currency: "EGP", rate: "49.5", source_note: "Made-up bank", replaces: "r2" }]);
    expect(typeof bodies[0]!.rate).toBe("string");
    expect(requestsOf(fetch).join("\n")).not.toContain("246810");
  });

  it("a new pair names no rate to replace", async () => {
    const user = userEvent.setup();
    const { handler, bodies } = serve([CURRENT]);
    renderApp("/finance/rates", meWith("finance.manage"), handler);
    await fill(user, { month: "Oct 2026", from: "USD", to: "EGP", rate: "3" });
    await confirmStepUp(user);
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]!.replaces).toBeNull();
  });

  it.each([
    [{ month: "", from: "USD", to: "EGP", rate: "1" }, "Choose the month."],
    [{ month: "Nov 2026", from: "EGP", to: "EGP", rate: "1" }, "A rate converts between two different currencies."],
    [{ month: "Nov 2026", from: "USD", to: "EGP", rate: "1,5" }, "Write the rate in digits, with at most one dot."],
  ])("checks the form before anything is sent (%j)", async (values, message) => {
    const user = userEvent.setup();
    const { handler, bodies } = serve([]);
    renderApp("/finance/rates", meWith("finance.manage"), handler);
    const dialog = await fill(user, values);
    expect(dialog.getByText(message)).toBeVisible();
    expect(bodies).toEqual([]);
  });

  it("says in words when someone entered a rate meanwhile, and reloads the list", async () => {
    const user = userEvent.setup();
    const { handler } = serve([CURRENT], () => apiError(409, "stale_version", { replaces: "r9" }));
    const { fetch } = renderApp("/finance/rates", meWith("finance.manage"), handler);
    const dialog = await fill(user, { month: "Nov 2026", from: "USD", to: "EGP", rate: "50" });
    await confirmStepUp(user);
    expect(await dialog.findByText(/Someone else entered a rate for this month and pair meanwhile/)).toBeVisible();
    await waitFor(() => expect(requestsOf(fetch).filter((line) => line === "GET /api/finance/fx-rates/")).toHaveLength(2));
  });

  it("says a refusal from the server in words", async () => {
    const user = userEvent.setup();
    const { handler } = serve([], () => apiError(400, "month_in_future"));
    renderApp("/finance/rates", meWith("finance.manage"), handler);
    const dialog = await fill(user, { month: "Dec 2026", from: "USD", to: "EGP", rate: "2" });
    await confirmStepUp(user);
    expect(await dialog.findByText("A rate is entered for this month or an earlier one.")).toBeVisible();
  });
});
