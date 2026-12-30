import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { catalogsApi } from "@/features/catalogs/catalogsApi";
import { apiError, chooseOption, meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { Expense, ExpenseCategory, ExpenseReport, ProfitAndLoss, ProfitFigures, Receipt, Vendor, VendorsDue } from "./expensesApi";
import { receiptProblem } from "./receiptFile";

// Made-up ledger: vendors, categories and amounts are test data.
const SERVERS: ExpenseCategory = { id: "k1", slug: "servers", name: "Servers", name_ar: "سيرفرات", active: true, version: 1 };
const AI: ExpenseCategory = { id: "k2", slug: "ai", name: "AI services", name_ar: "خدمات AI", active: true, version: 3 };
const VENDOR: Vendor = { id: "v1", name: "Contabo", purpose: "Client servers", category: SERVERS, currency: "EUR", paid_from: "Visa ·· 4417", service: null, note: "", active: true, version: 2,
  billing: "subscription", due_day: 5, due_month: null, owner: { id: "s1", name: "Sample Owner" }, next_due: "2027-01-05", cycle_starts: "2000-01-01", following_due: "2027-02-05", last_expense: null, expected_amount: { amount_minor: 6700, currency: "EUR", exponent: 2, estimated_from: "last_expense" } };
const VENDOR2: Vendor = { id: "v2", name: "Claude API", purpose: "AI text", category: AI, currency: "USD", paid_from: "Visa ·· 4417", service: null, note: "", active: true, version: 1,
  billing: "prepaid", due_day: null, due_month: null, owner: null, next_due: null, cycle_starts: null, following_due: null, last_expense: null, expected_amount: null };
const DUE: VendorsDue = {
  subscriptions_due: { until: "2027-01-24", count: 2, vendors: [{ id: "v1", name: "Contabo", next_due: "2027-01-05" }, { id: "v3", name: "Resend", next_due: "2027-01-09" }], expected: [{ amount_minor: 6700, currency: "EUR", exponent: 2 }], without_estimate: 1, converted: { ...egp(0), without_rate: 1 } },
  next_one: { vendor: { id: "v1", name: "Contabo" }, billing: "subscription", next_due: "2027-01-05", expected_amount: VENDOR.expected_amount, converted: null },
};

function egp(amount_minor: number) {
  return { amount_minor, currency: "EGP", exponent: 2 };
}

function expense(over: Partial<Expense> = {}): Expense {
  return {
    id: "e1", number: "EXP-0001", kind: "expense", spent_on: "2026-12-05", vendor: { id: "v1", name: "Contabo" }, category: SERVERS, amount_minor: 500, currency: "EUR", exponent: 2,
    fx_rate: "58.00", fx_currency: "EGP", converted: egp(29000), paid_from: "Visa ·· 4417", recurring: true, cycle: "monthly", note: "Staging server", company_wide: false,
    allocations: [{ client: { id: "c1", name: "Bluebird Tutors", slug: "bluebird" }, service: "lms", amount_minor: 500 }], reverses: null, reversed_by: null, reason: "",
    recorded_by: "u1", recorded_at: "2026-12-05T10:00:00Z", ...over,
  };
}
const E1 = expense();
const E2 = expense({ id: "e2", vendor: { id: "v2", name: "Claude API" }, category: AI, amount_minor: 4000, currency: "USD", converted: egp(232000), note: "Top-up", recurring: false, cycle: null, company_wide: true, allocations: [] });

const RECEIPT: Receipt = { id: "f1", type: "pdf", size: 86016, added_at: "2026-12-06T08:13:00Z", withdrawn: false, withdrawn_reason: "" };
const PDF = () => new File(["%PDF-1.7 made up"], "contabo-dec.pdf");

// The API's figures are its own: made up here, and not what the rows would add up to, so a screen that adds rows itself fails.
function report(over: Partial<ExpenseReport> = {}): ExpenseReport {
  return {
    period: { name: "this_month", from: "2026-12-01", to: "2026-12-24" }, totals: [{ currency: "EUR", amount_minor: 500, exponent: 2 }, { currency: "USD", amount_minor: 4000, exponent: 2 }],
    converted: { ...egp(400000), rows_converted: 2, rows_without_rate: 0, totals_without_rate: [] }, recurring: { ...egp(33300), rows_without_rate: 0 },
    by_category_converted: [{ category: AI, ...egp(300000), rows_without_rate: 0 }, { category: SERVERS, ...egp(100000), rows_without_rate: 0 }],
    by_vendor_converted: [{ vendor: { id: "v2", name: "Claude API" }, ...egp(311100), rows_without_rate: 0 }, { vendor: { id: "v1", name: "Contabo" }, ...egp(88900), rows_without_rate: 0 }],
    by_month: [], by_category: [], by_vendor: [], by_client: [], by_service: [], ...over,
  };
}
const EARLIER = report({ period: { name: "custom", from: "2026-11-01", to: "2026-11-24" }, converted: { ...egp(320000), rows_converted: 1, rows_without_rate: 0, totals_without_rate: [] } });

interface Seen { posts: { url: string; method: string; body: Record<string, unknown> }[] }

function serve(rows: Expense[] = [E1, E2], seen: Seen = { posts: [] }, receiptAnswer?: () => Response) {
  let proven = false;
  const handler = async (request: Request, url: URL) => {
    const path = url.pathname;
    if (path === "/api/auth/step-up/") { proven = true; return new Response(null, { status: 204 }); }
    if (request.method !== "GET" && path.startsWith("/api/finance/")) {
      if (!proven) return apiError(403, "step_up_required", { purpose: "finance.expenses" });
      proven = false;
      if (path.endsWith("/receipts/")) {
        seen.posts.push({ url: path, method: request.method, body: {} }); // jsdom's FormData cannot be read back from a Request
        return receiptAnswer ? receiptAnswer() : Response.json(RECEIPT, { status: 201 });
      }
      const body = (await request.clone().json()) as Record<string, unknown>;
      seen.posts.push({ url: path, method: request.method, body });
      if (path.endsWith("/reverse/")) return Response.json({ ...expense({ id: "r1", kind: "reversal", reverses: "e1", reason: String(body.reason) }) }, { status: 201 });
      return Response.json({ ...E1, id: "new", version: 5 }, { status: 201 });
    }
    if (path === "/api/finance/expense-report/") return Response.json(url.searchParams.get("period") === "custom" ? EARLIER : report());
    if (path === "/api/finance/expenses/") return Response.json({ results: rows, more: false });
    const one = /^\/api\/finance\/expenses\/([a-z0-9]+)\/$/.exec(path);
    if (one) return Response.json(rows.find((row) => row.id === one[1]) ?? rows[0]);
    if (path === "/api/finance/vendors/due/") return Response.json({ today: "2026-12-24", ...DUE });
    if (path === "/api/finance/vendor-owners/") return Response.json({ results: [{ id: "s1", name: "Sample Owner" }, { id: "s2", name: "Sample Finance" }] });
    if (path === "/api/finance/vendors/") return Response.json({ results: [VENDOR, VENDOR2], more: false });
    if (path === "/api/finance/expense-categories/") return Response.json({ results: [SERVERS, AI], more: false });
    if (path === "/api/finance/fx-rates/") return Response.json({ results: [], more: false });
    if (path === "/api/finance/revenue/") return Response.json({ months: ["2026-12"], columns: ["revenue"], payments_linked: false, clients: [], fleet: { revenue: [{ month: "2026-12", amounts: [{ currency: "EGP", amount_minor: 3850000, exponent: 2 }] }] } });
    if (path === "/api/clients/") return Response.json({ count: 0, next: null, previous: null, results: [] });
    return undefined;
  };
  return { handler, seen };
}

const PROFIT = ["finance.expenses.view", "finance.revenue", "clients.business_metrics"];

async function confirmStepUp(user: ReturnType<typeof userEvent.setup>) {
  const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
  await user.type(stepUp.getByLabelText("Authenticator code"), "246810");
  await user.click(stepUp.getByRole("button", { name: "Confirm" }));
}

describe("Expenses: access", () => {
  it("is refused without an expense permission, and asks the API nothing", async () => {
    const { fetch } = renderApp("/finance/expenses", meWith("finance.view"), serve().handler);
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/finance/"))).toEqual([]);
  });

  it("finance.expenses.view reads the list and the totals, and cannot add or reverse", async () => {
    const user = userEvent.setup();
    renderApp("/finance/expenses", meWith("finance.expenses.view"), serve().handler);
    expect(await screen.findByText("Claude API")).toBeVisible();
    expect(screen.getByText("Total spent")).toBeVisible();
    expect(screen.getByRole("button", { name: "Add expense" })).toBeDisabled();
    const row = screen.getByText("Claude API").closest("[role=row]") as HTMLElement;
    await user.click(within(row).getByRole("button", { name: "Actions" }));
    expect(await screen.findByText("Not allowed for your role")).toBeVisible();
  });
});

describe("Expenses: the list", () => {
  it("shows the finance tab bar with every page the person may open", async () => {
    renderApp("/finance/expenses", meWith("finance.expenses.view", "finance.view"), serve().handler);
    await screen.findByText("Claude API");
    const tabs = screen.getByRole("navigation", { name: "Finance" });
    expect(within(tabs).getAllByRole("link").map((link) => link.textContent)).toEqual(["Contracts", "Payments", "Invoices", "Revenue", "Expenses", "Vendors"]);
    expect(screen.getByRole("button", { name: /Export/ })).toBeDisabled();
  });

  it("asks for the period the filter says", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/finance/expenses", meWith("finance.expenses.view"), serve().handler);
    await screen.findByText("Claude API");
    expect(requestsOf(fetch).some((line) => line.startsWith("GET /api/finance/expenses/?") && line.includes("period=this_month"))).toBe(true);
    await user.click(screen.getByRole("radio", { name: "Last month" }));
    await waitFor(() => expect(requestsOf(fetch).some((line) => line.includes("/api/finance/expenses/?") && line.includes("period=last_month"))).toBe(true));
  });

  it("reads every page of a long period, and lists each expense once", async () => {
    const base = serve().handler;
    const offsets: string[] = [];
    renderApp("/finance/expenses", meWith("finance.expenses.view"), async (request, url) => {
      if (url.pathname !== "/api/finance/expenses/" || url.searchParams.get("period") !== "this_month") return base(request, url);
      const offset = url.searchParams.get("offset") ?? "0";
      offsets.push(offset);
      const row = (id: string, amount_minor: number) => expense({ id, currency: "EGP", fx_rate: null, fx_currency: null, converted: egp(amount_minor), amount_minor, recurring: false, cycle: null });
      return offset === "0" ? Response.json({ results: [row("p1", 100000), row("p2", 200000)], more: true })
        : Response.json({ results: [row("p2", 200000), row("p3", 400000)], more: false }); // p2 again: the pages moved
    });
    const card = (await screen.findByText("Total spent")).parentElement as HTMLElement;
    await waitFor(() => expect(card).toHaveTextContent("3 expenses"));
    expect(offsets).toEqual(["0", "2"]);
  });

  it("shows a reversed expense as reversed, not counted in the total", async () => {
    renderApp("/finance/expenses", meWith("finance.expenses.view"), serve([expense({ reversed_by: "r1" }), E2]).handler);
    // once per width the row is drawn for (a class hides the others, which jsdom does not see)
    expect((await screen.findAllByText("Reversed"))[0]).toBeVisible();
    expect(screen.getByText(/1 reversed not counted/)).toBeVisible();
  });

  const card = (label: string) => screen.getByText(label).parentElement as HTMLElement;

  it("shows the API's own figures in pounds, never a sum or a rate of its own", async () => {
    renderApp("/finance/expenses", meWith("finance.expenses.view"), serve([expense({ converted: egp(12300) }), E2]).handler);
    const row = (await screen.findByText("Contabo")).closest("[role=row]") as HTMLElement;
    expect(within(row).getByText("EGP 123")).toBeVisible();
    await waitFor(() => expect(card("Total spent")).toHaveTextContent("EGP 4,000"));
    expect(card("Recurring per month")).toHaveTextContent("EGP 333");
    expect(card("Biggest category")).toHaveTextContent("AI servicesEGP 3,000, 75% of the total");
    await waitFor(() => expect(card("Compared with last month")).toHaveTextContent("+25%"));
    expect(screen.getByText("Total").parentElement).toHaveTextContent("EGP 4,000");
  });

  it("leaves an expense without a rate out of the total, says so, and compares nothing", async () => {
    const { handler } = serve([E1, expense({ id: "e3", fx_rate: null, fx_currency: null, converted: null })]);
    const partial = report({ converted: { ...egp(29000), rows_converted: 1, rows_without_rate: 1, totals_without_rate: [{ currency: "EUR", amount_minor: 500, exponent: 2 }] } });
    renderApp("/finance/expenses", meWith("finance.expenses.view"), (request, url) => (url.pathname === "/api/finance/expense-report/" && url.searchParams.get("period") !== "custom" ? Response.json(partial) : handler(request, url)));
    await waitFor(() => expect(card("Total spent")).toHaveTextContent("EGP 2902 expenses · 1 with no exchange rate, so not counted"));
    expect(card("Compared with last month")).toHaveTextContent(/——$/);
  });

  it("shows each currency's own total while no expense has a rate", async () => {
    const { handler } = serve([expense({ fx_rate: null, fx_currency: null, converted: null })]);
    const totals = [{ currency: "EUR", amount_minor: 500, exponent: 2 }];
    const none = report({ totals, converted: { ...egp(0), rows_converted: 0, rows_without_rate: 1, totals_without_rate: totals } });
    renderApp("/finance/expenses", meWith("finance.expenses.view"), (request, url) => (url.pathname === "/api/finance/expense-report/" ? Response.json(none) : handler(request, url)));
    await waitFor(() => expect(card("Total spent")).toHaveTextContent("EUR 5.00"));
  });

  it("asks the report for the same card the list is filtered by, and keeps the other cards to choose", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/finance/expenses", meWith("finance.expenses.view"), serve([E1, expense({ id: "e4", vendor: { id: "v9", name: "Hetzner" }, paid_from: "Cash" })]).handler);
    await screen.findByText("Hetzner");
    await chooseOption(user, screen.getByRole("combobox", { name: "Paid from" }), "Cash");
    await waitFor(() => expect(screen.queryByText("Contabo")).toBeNull());
    await waitFor(() => expect(requestsOf(fetch).filter((line) => line.includes("/api/finance/expense-report/?") && line.includes("paid_from=Cash"))).toHaveLength(2)); // the period and the one before it
    await user.click(screen.getByRole("combobox", { name: "Paid from" }));
    expect(await screen.findByRole("option", { name: "Visa ·· 4417" })).toBeVisible();
  });

  it("says the totals could not be loaded, and still lists the expenses", async () => {
    const { handler } = serve();
    renderApp("/finance/expenses", meWith("finance.expenses.view"), (request, url) => (url.pathname === "/api/finance/expense-report/" ? apiError(500, "server_error") : handler(request, url)));
    expect(await screen.findByText("Claude API")).toBeVisible();
    await waitFor(() => expect(card("Total spent")).toHaveTextContent("We could not load this."));
  });

  it("says so when the whole ledger is empty", async () => {
    renderApp("/finance/expenses", meWith("finance.expenses.manage"), serve([]).handler);
    expect(await screen.findByText("No expenses yet")).toBeVisible();
    expect(screen.getByRole("button", { name: "Add vendors first" })).toBeVisible();
  });

  it("keeps the last copy and offers Try again when a reload fails", async () => {
    const good = serve();
    let failing = false;
    const { store } = renderApp("/finance/expenses", meWith("finance.expenses.view"), (request, url) => (failing && url.pathname === "/api/finance/expenses/" ? apiError(500, "server_error") : good.handler(request, url)));
    await screen.findByText("Claude API");
    failing = true;
    const { api } = await import("@/lib/api/api");
    store.dispatch(api.util.invalidateTags(["Expenses"]));
    expect(await screen.findByText("We could not load expenses")).toBeVisible();
    expect(screen.getByText("Claude API")).toBeVisible();
    expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
  });
});

describe("Expenses: reversal", () => {
  it("asks for a reason, then reverses with a step-up and sends the reason", async () => {
    const user = userEvent.setup();
    const { handler, seen } = serve();
    renderApp("/finance/expenses", meWith("finance.expenses.manage"), handler);
    const row = (await screen.findByText("Contabo")).closest("[role=row]") as HTMLElement;
    await user.click(within(row).getByRole("button", { name: "Actions" }));
    await user.click(await screen.findByRole("menuitem", { name: /Reverse…/ }));
    const dialog = within(await screen.findByRole("dialog", { name: "Reverse this expense?" }));
    expect(await dialog.findByText("EGP 3,200")).toBeVisible(); // the month, by the API
    expect(dialog.getByText("EGP 2,910")).toBeVisible(); // less this expense's own 290
    await user.click(dialog.getByRole("button", { name: "Reverse expense" }));
    expect(await dialog.findByText("Choose why you are reversing it.")).toBeVisible();
    expect(seen.posts).toEqual([]);
    await chooseOption(user, dialog.getByRole("combobox"), "Entered twice");
    await user.type(dialog.getByLabelText("More details"), "same as the other one");
    await user.click(dialog.getByRole("button", { name: "Reverse expense" }));
    await confirmStepUp(user);
    await waitFor(() => expect(seen.posts).toHaveLength(1));
    expect(seen.posts[0]).toMatchObject({ url: "/api/finance/expenses/e1/reverse/", body: { reason: "Entered twice: same as the other one" } });
  });

  it("cannot reverse one that is already reversed", async () => {
    const user = userEvent.setup();
    renderApp("/finance/expenses", meWith("finance.expenses.manage"), serve([expense({ reversed_by: "r1" })]).handler);
    const row = (await screen.findByText("Contabo")).closest("[role=row]") as HTMLElement;
    await user.click(within(row).getByRole("button", { name: "Actions" }));
    expect(await screen.findByText("It cannot be reversed twice")).toBeVisible();
    expect(screen.queryByRole("menuitem", { name: /Reverse…/ })).toBeNull();
  });
});

describe("Expenses: add", () => {
  it("shows no currency before the company's list arrives, then its default", async () => {
    const user = userEvent.setup();
    let arrive = () => {};
    const late = new Promise<void>((resolve) => { arrive = resolve; });
    const { handler } = serve();
    const { store } = renderApp("/finance/expenses", meWith("finance.expenses.manage"), async (request, url) => {
      if (url.pathname !== "/api/catalogs/currencies/") return handler(request, url);
      await late;
      return Response.json({ results: [{ id: "s", name: "SAR", order: 1, is_active: true, is_default: true, version: 1 }, { id: "e", name: "EGP", order: 2, is_active: true, is_default: false, version: 1 }] });
    });
    await user.click(await screen.findByRole("button", { name: "Add expense" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Add expense" }));
    await user.type(sheet.getByLabelText(/^Amount/), "100");
    expect(sheet.getByRole("combobox", { name: "Currency" })).toHaveTextContent("Loading");
    arrive();
    await waitFor(() => expect(catalogsApi.endpoints.getCurrencies.select()(store.getState()).isSuccess).toBe(true));
    expect(sheet.getByRole("combobox", { name: "Currency" })).toHaveTextContent("SAR");
  });

  it("records an expense through the vendor's defaults, with a step-up", async () => {
    const user = userEvent.setup();
    const { handler, seen } = serve();
    renderApp("/finance/expenses", meWith("finance.expenses.manage"), handler);
    await user.click(await screen.findByRole("button", { name: "Add expense" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Add expense" }));
    await user.click(sheet.getByRole("button", { name: "Save expense" }));
    expect(await sheet.findByText("Choose a vendor.")).toBeVisible();
    expect(seen.posts).toEqual([]);
    await user.type(sheet.getByRole("combobox", { name: /^Vendor/ }), "Conta");
    const option = await screen.findByRole("option", { name: /Contabo/ });
    await user.click(within(option).getByRole("button"));
    await waitFor(() => expect((sheet.getByRole("combobox", { name: /^Vendor/ }) as HTMLInputElement).value).toBe("Contabo"));
    await user.type(sheet.getByLabelText(/Amount/), "8.99");
    await user.click(sheet.getByRole("button", { name: "Save expense" }));
    await confirmStepUp(user);
    await waitFor(() => expect(seen.posts).toHaveLength(1));
    expect(seen.posts[0]).toMatchObject({ url: "/api/finance/expenses/", body: { vendor: "v1", category: "k1", amount_minor: 899, currency: "EUR", paid_from: "Visa ·· 4417" } });
  });
});

describe("Expenses: a comma typed as a decimal point", () => {
  it("is refused in the amount and in the rate, and nothing is sent", async () => {
    const user = userEvent.setup();
    const { handler, seen } = serve();
    renderApp("/finance/expenses", meWith("finance.expenses.manage"), handler);
    await user.click(await screen.findByRole("button", { name: "Add expense" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Add expense" }));
    await user.click(sheet.getByRole("combobox", { name: /^Vendor/ }));
    await user.click(within(await screen.findByRole("option", { name: /Contabo/ })).getByRole("button"));
    await user.type(sheet.getByLabelText(/Amount/), "8,99");
    await user.clear(sheet.getByLabelText("Exchange rate"));
    await user.type(sheet.getByLabelText("Exchange rate"), "58,5");
    await user.click(sheet.getByRole("button", { name: "Save expense" }));
    expect(await sheet.findByText("Write an amount in digits, with a dot before any decimals.")).toBeVisible();
    expect(sheet.getByText("Write the rate with a dot before any decimals, like 48.5, and no commas.")).toBeVisible();
    expect(seen.posts).toEqual([]);
  });
});

describe("Expenses: the receipt", () => {
  async function fill(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole("button", { name: "Add expense" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Add expense" }));
    await user.click(sheet.getByRole("combobox", { name: /^Vendor/ }));
    await user.click(within(await screen.findByRole("option", { name: /Contabo/ })).getByRole("button"));
    await user.type(sheet.getByLabelText(/Amount/), "8.99");
    return sheet;
  }

  it("goes up after the expense is saved, and the reminder names the vendor's own next date", async () => {
    const user = userEvent.setup();
    const { handler, seen } = serve();
    renderApp("/finance/expenses", meWith("finance.expenses.manage"), handler);
    const sheet = await fill(user);
    await user.click(sheet.getByRole("switch", { name: "It repeats" }));
    expect(sheet.getByText(/We will remind you before 5 Feb/)).toBeVisible(); // from cycle_starts on, this payment covers 5 Jan
    await user.upload(sheet.getByLabelText("Receipt"), PDF());
    expect(sheet.getByText("contabo-dec.pdf")).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Save expense" }));
    await confirmStepUp(user);
    await waitFor(() => expect(seen.posts).toHaveLength(1));
    await confirmStepUp(user);
    await waitFor(() => expect(seen.posts.map((post) => post.url)).toEqual(["/api/finance/expenses/", "/api/finance/expenses/new/receipts/"]));
  });

  it("a refused file never records the expense twice: the form closes and says what happened", async () => {
    const user = userEvent.setup();
    const warning = vi.spyOn(toast, "warning");
    const { handler, seen } = serve([E1, E2], { posts: [] }, () => apiError(400, "receipt_mixed"));
    renderApp("/finance/expenses", meWith("finance.expenses.manage"), handler);
    const sheet = await fill(user);
    await user.upload(sheet.getByLabelText("Receipt"), PDF());
    await user.click(sheet.getByRole("button", { name: "Save expense" }));
    await confirmStepUp(user);
    await waitFor(() => expect(seen.posts).toHaveLength(1));
    await confirmStepUp(user);
    await waitFor(() => expect(warning).toHaveBeenCalledWith("The expense is saved, but the receipt is not attached", expect.objectContaining({ description: expect.stringContaining("more than one format") as string })));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Add expense" })).toBeNull());
    expect(seen.posts.filter((post) => post.url === "/api/finance/expenses/")).toHaveLength(1);
  });

  it("is withdrawn with a reason from the expense's page", async () => {
    const user = userEvent.setup();
    const { handler, seen } = serve([expense({ receipts: [RECEIPT, { ...RECEIPT, id: "f0", withdrawn: true, withdrawn_reason: "Wrong month" }] })]);
    renderApp("/finance/expenses/e1", meWith("finance.expenses.manage"), handler);
    expect(await screen.findByText("Wrong month")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Withdraw…" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Withdraw this receipt?" }));
    await user.click(dialog.getByRole("button", { name: "Withdraw receipt" }));
    expect(await dialog.findByText("Say why you are withdrawing it.")).toBeVisible();
    await user.type(dialog.getByLabelText(/Why are you withdrawing it/), "Wrong file");
    await user.click(dialog.getByRole("button", { name: "Withdraw receipt" }));
    await confirmStepUp(user);
    await waitFor(() => expect(seen.posts.at(-1)).toMatchObject({ url: "/api/finance/expenses/e1/receipts/f1/withdraw/", body: { reason: "Wrong file" } }));
  });

  it("a reader sees that there is a receipt, and can neither add nor withdraw one; opening it waits for the owner's decision", async () => {
    renderApp("/finance/expenses/e1", meWith("finance.expenses.view"), serve([expense({ receipts: [RECEIPT] })]).handler);
    expect(await screen.findByRole("button", { name: "Open" })).toBeDisabled();
    expect(screen.getByText("84 KB")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Withdraw…" })).toBeNull();
    expect(screen.queryByLabelText("Receipt")).toBeNull();
  });

  it("refuses a wrong file before it is sent", () => {
    expect(receiptProblem(new File(["x"], "notes.docx"))).toBe("Use a PDF, PNG, JPG or WebP file.");
    expect(receiptProblem(new File([], "a.pdf"))).toBe("This file is empty.");
    expect(receiptProblem(PDF())).toBeNull();
  });
});

describe("Expenses: the reminder", () => {
  it("stays on the coming due date for a payment before that date's cycle starts", async () => {
    const user = userEvent.setup();
    const { handler } = serve();
    const early = { ...VENDOR, cycle_starts: "2999-01-01" };
    renderApp("/finance/expenses", meWith("finance.expenses.manage"), (request, url) => (request.method === "GET" && url.pathname === "/api/finance/vendors/" ? Response.json({ results: [early], more: false }) : handler(request, url)));
    await user.click(await screen.findByRole("button", { name: "Add expense" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Add expense" }));
    await user.click(sheet.getByRole("combobox", { name: /^Vendor/ }));
    await user.click(within(await screen.findByRole("option", { name: /Contabo/ })).getByRole("button"));
    await user.click(sheet.getByRole("switch", { name: "It repeats" }));
    expect(sheet.getByText(/We will remind you before 5 Jan/)).toBeVisible();
  });
});

describe("Expense detail", () => {
  it("shows what was recorded, where it is counted, and that it has no receipt", async () => {
    renderApp("/finance/expenses/e1", meWith("finance.expenses.manage"), serve().handler);
    expect(await screen.findByRole("heading", { name: "Contabo" })).toBeVisible();
    expect(screen.getAllByText("Bluebird Tutors")[0]).toBeVisible(); // in the details and in what happened
    expect(screen.getByText("Staging server")).toBeVisible();
    expect(screen.getByText(/cannot be edited/)).toBeVisible();
    expect(screen.getByText("No receipt attached")).toBeVisible();
    expect(screen.getByRole("button", { name: "Reverse…" })).toBeEnabled();
  });

  it("shows the expense's number in the path and in the details", async () => {
    renderApp("/finance/expenses/e1", meWith("finance.expenses.view"), serve([expense({ number: "EXP-0043" })]).handler);
    expect(await screen.findAllByText("EXP-0043")).toHaveLength(2);
  });

  it("shows the reversal and its reason on a reversed expense, with no Reverse button", async () => {
    const reversal = expense({ id: "r1", kind: "reversal", reverses: "e1", reason: "Entered twice: same as EXP-0042", recorded_at: "2026-12-06T14:30:00Z" });
    renderApp("/finance/expenses/e1", meWith("finance.expenses.view"), serve([expense({ reversed_by: "r1" }), reversal]).handler);
    expect(await screen.findByText(/Reversed on/)).toBeVisible();
    expect((await screen.findAllByText(/Entered twice: same as EXP-0042/)).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "Reverse…" })).toBeNull();
  });

  it("disables Reverse without the manage permission", async () => {
    renderApp("/finance/expenses/e1", meWith("finance.expenses.view"), serve().handler);
    expect(await screen.findByRole("button", { name: "Reverse…" })).toBeDisabled();
  });

  it("lists the receipt and the reversal in what happened, the newest first, with what left the month", async () => {
    const reversal = expense({ id: "r1", kind: "reversal", reverses: "e1", reason: "Entered twice.", recorded_at: "2026-12-07T12:30:00Z" });
    renderApp("/finance/expenses/e1", meWith("finance.expenses.view"), serve([expense({ reversed_by: "r1", receipts: [RECEIPT] }), reversal]).handler);
    await screen.findByText("This expense was reversed");
    expect(document.body).toHaveTextContent("Reason: Entered twice. EGP 290 came out of the December total.");
    const titles = screen.getAllByText(/^(This expense was reversed|Receipt attached|This expense was added)$/).map((node) => node.textContent);
    expect(titles).toEqual(["This expense was reversed", "Receipt attached", "This expense was added"]);
    // the reversal keeps no link to another row, so the board's button waits
    expect(screen.getByRole("button", { name: "Open the other expense" })).toBeDisabled();
  });

  it("links the client it is counted on, for a role that may open clients", async () => {
    renderApp("/finance/expenses/e1", meWith("finance.expenses.view", "clients.view"), serve().handler);
    expect(await screen.findByRole("link", { name: "Bluebird Tutors" })).toHaveAttribute("href", "/clients/c1");
  });

  it("names the client without a link for a role that may not open clients", async () => {
    renderApp("/finance/expenses/e1", meWith("finance.expenses.view"), serve().handler);
    expect((await screen.findAllByText("Bluebird Tutors"))[0]).toBeVisible();
    expect(screen.queryByRole("link", { name: "Bluebird Tutors" })).toBeNull();
  });
});

describe("Vendors", () => {
  it("lists vendors with how each bills, when it is due and who owns it, the soonest due first", async () => {
    renderApp("/finance/vendors", meWith("finance.expenses.view"), serve().handler);
    const row = (await screen.findAllByText("Client servers"))[0]!.closest("[role=row]") as HTMLElement;
    for (const text of ["Subscription", "5th", "Sample Owner", "5 Jan"]) expect(within(row).getByText(text)).toBeVisible();
    expect(within(screen.getAllByText("AI text")[0]!.closest("[role=row]") as HTMLElement).getByText("When it runs low")).toBeVisible();
    expect(screen.getByRole("button", { name: "Add vendor" })).toBeDisabled();
    expect(screen.queryByRole("radiogroup", { name: "Period" })).toBeNull(); // the board has no period row here
  });

  it("shows what is due as an estimate, and says what it could not estimate", async () => {
    renderApp("/finance/vendors", meWith("finance.expenses.view"), serve().handler);
    const card = (await screen.findByText("Subscriptions due by 24 Jan")).parentElement as HTMLElement;
    expect(card).toHaveTextContent("EUR 67");
    expect(card).toHaveTextContent("Contabo and Resend · estimated from the last payment · 1 not paid before, so not counted");
    expect(screen.getByText("Next one due").parentElement).toHaveTextContent("Contabo5 Jan, about EUR 67");
  });

  it("shows the subscriptions as one total in pounds, and says which have no rate", async () => {
    const { handler } = serve();
    const converted = { ...DUE, subscriptions_due: { ...DUE.subscriptions_due, expected: [{ amount_minor: 6700, currency: "EUR", exponent: 2 }, { amount_minor: 2000, currency: "USD", exponent: 2 }], without_estimate: 0, converted: { amount_minor: 388600, currency: "EGP", exponent: 2, without_rate: 1 } },
      next_one: { ...DUE.next_one!, converted: { amount_minor: 388600, currency: "EGP", exponent: 2 } } };
    renderApp("/finance/vendors", meWith("finance.expenses.view"), (request, url) => (url.pathname === "/api/finance/vendors/due/" ? Response.json(converted) : handler(request, url)));
    const card = (await screen.findByText(/^Subscriptions due by/)).parentElement!;
    expect(card).toHaveTextContent("3,886");
    expect(card).not.toHaveTextContent(/67\.00|20\.00/);
    expect(card).toHaveTextContent("approximate · 1 with no exchange rate, so not counted");
    expect(screen.getByText("Next one due").parentElement).toHaveTextContent("3,886");
  });

  it("shows what each vendor took this month as the API gives it, and an amount without a rate in its own currency", async () => {
    renderApp("/finance/vendors", meWith("finance.expenses.view"), serve([E1, expense({ id: "e5", amount_minor: 700, fx_rate: null, fx_currency: null, converted: null })]).handler);
    const row = (await screen.findAllByText("Client servers"))[0]!.closest("[role=row]") as HTMLElement;
    expect(await within(row).findByText("EGP 889")).toBeVisible();
    expect(within(row).getByText("EUR 7.00")).toBeVisible();
    expect(screen.getByText("Spent this month").parentElement).toHaveTextContent("EGP 4,000With 1 vendors · 1 with no exchange rate, so not counted");
  });

  it("filters by how a vendor bills", async () => {
    const user = userEvent.setup();
    renderApp("/finance/vendors", meWith("finance.expenses.view"), serve().handler);
    await screen.findAllByText("Client servers");
    await user.click(screen.getByRole("radio", { name: /Prepaid wallet/ }));
    expect(screen.queryByText("Client servers")).toBeNull();
    expect(screen.getAllByText("AI text")[0]).toBeVisible();
  });

  it("adds a yearly vendor with its due date and owner, after a step-up", async () => {
    const user = userEvent.setup();
    const { handler, seen } = serve();
    renderApp("/finance/vendors", meWith("finance.expenses.manage"), handler);
    await user.click(await screen.findByRole("button", { name: "Add vendor" }));
    const form = within(await screen.findByRole("region", { name: "Add vendor" }));
    await user.click(form.getByRole("button", { name: "Save vendor" }));
    expect(form.getByText("Write a name.")).toBeVisible();
    expect(form.getByText("Choose how the vendor bills.")).toBeVisible();
    await user.type(form.getByLabelText(/^Name/), "Hetzner");
    await user.click(form.getByRole("radio", { name: "Yearly" }));
    await chooseOption(user, form.getByRole("combobox", { name: "Due day" }), "8th of the month");
    await user.click(form.getByRole("button", { name: "Save vendor" }));
    expect(form.getByText("Give the due day and its month together, or neither.")).toBeVisible();
    await chooseOption(user, form.getByRole("combobox", { name: "Due month" }), "December");
    await chooseOption(user, form.getByRole("combobox", { name: "Owner" }), "Sample Finance");
    await user.click(form.getByRole("button", { name: "Save vendor" }));
    await confirmStepUp(user);
    await waitFor(() => expect(seen.posts).toEqual([{ url: "/api/finance/vendors/", method: "POST",
      body: { name: "Hetzner", purpose: "", currency: "", paid_from: "", billing: "yearly", due_day: 8, due_month: 12, owner: "s2" } }]));
    await waitFor(() => expect(screen.queryByRole("region", { name: "Add vendor" })).toBeNull());
  });

  it("a vendor changed to prepaid is saved without its due day", async () => {
    const user = userEvent.setup();
    const { handler, seen } = serve();
    renderApp("/finance/vendors", meWith("finance.expenses.manage"), handler);
    const row = (await screen.findAllByText("Client servers"))[0]!.closest("[role=row]") as HTMLElement;
    await user.click(within(row).getByRole("button", { name: "Actions" }));
    await user.click(await screen.findByRole("menuitem", { name: "Edit vendor" }));
    const form = within(await screen.findByRole("region", { name: "Edit vendor: Contabo" }));
    await user.click(form.getByRole("radio", { name: "Prepaid wallet" }));
    expect(form.queryByRole("combobox", { name: "Due day" })).toBeNull();
    // the board draws a choice here; nothing keeps it yet
    expect(form.getByRole("combobox", { name: "Remind me" })).toBeDisabled();
    await user.click(form.getByRole("button", { name: "Save vendor" }));
    await confirmStepUp(user);
    await waitFor(() => expect(seen.posts[0]).toMatchObject({ url: "/api/finance/vendors/v1/", method: "PATCH", body: { billing: "prepaid", due_day: null, due_month: null, owner: "s1", version: 2 } }));
  });

  it("edits two vendors side by side, and closing one keeps what was typed in the other", async () => {
    const user = userEvent.setup();
    renderApp("/finance/vendors", meWith("finance.expenses.manage"), serve().handler);
    for (const purpose of ["Client servers", "AI text"]) {
      const row = (await screen.findAllByText(purpose))[0]!.closest("[role=row]") as HTMLElement;
      await user.click(within(row).getByRole("button", { name: "Actions" }));
      await user.click(await screen.findByRole("menuitem", { name: "Edit vendor" }));
    }
    const [first, second] = (await screen.findAllByRole("region", { name: /^Edit vendor: / })) as [HTMLElement, HTMLElement];
    await user.type(within(second).getByLabelText("What it is for"), " and more");
    await user.click(within(first).getByRole("button", { name: "Cancel" }));
    expect(screen.getAllByRole("region", { name: /^Edit vendor: / })).toHaveLength(1);
    expect(screen.getByLabelText("What it is for")).toHaveValue("AI text and more");
  });

  it("switches a vendor off with the version it was read at, never deleting it", async () => {
    const user = userEvent.setup();
    const { handler, seen } = serve();
    renderApp("/finance/vendors", meWith("finance.expenses.manage"), handler);
    const row = (await screen.findAllByText("Client servers"))[0]!.closest("[role=row]") as HTMLElement;
    await user.click(within(row).getByRole("button", { name: "Actions" }));
    expect(screen.queryByRole("menuitem", { name: /delete/i })).toBeNull();
    await user.click(await screen.findByRole("menuitem", { name: "Switch off" }));
    await confirmStepUp(user);
    await waitFor(() => expect(seen.posts).toHaveLength(1));
    expect(seen.posts[0]).toMatchObject({ url: "/api/finance/vendors/v1/", method: "PATCH", body: { active: false, version: 2 } });
  });
});

describe("Profit and loss", () => {
  const figures = (revenue: number, shared: number, untagged: number, services: Record<string, [number, number]>): ProfitFigures => {
    const each = Object.fromEntries(["lms", "khatwa_ai", "vstream"].map((name) => { const [inMinor, outMinor] = services[name] ?? [0, 0]; return [name, { revenue_minor: inMinor, expenses_minor: outMinor, profit_minor: inMinor - outMinor }]; })) as ProfitFigures["services"];
    const out = shared + Object.values(each).reduce((sum, row) => sum + row.expenses_minor, 0);
    return { revenue_minor: revenue, expenses_minor: out, profit_minor: revenue - out, margin_bps: revenue > 0 ? Math.round(((revenue - out) / revenue) * 10_000) : null, services: each, untagged_revenue_minor: untagged, shared_expenses_minor: shared };
  };
  const rows = { rows_converted: 1, rows_without_rate: 0, totals_without_rate: [] };
  const report = (total: ProfitFigures, over: Partial<ProfitAndLoss["converted"]> = {}): ProfitAndLoss => ({
    period: { name: "custom", from: "2026-11-01", to: "2026-11-30" }, notes: [],
    converted: { currency: "EGP", total: { ...total, rates_missing: false }, by_month: [{ ...total, month: "2026-11", complete: true, rates_missing: false }], revenue_rows: rows, expense_rows: rows, ...over },
  });
  const open = (body: ProfitAndLoss) => {
    const base = serve().handler;
    return renderApp("/finance/profit-and-loss", meWith(...PROFIT), (request, url) => (url.pathname === "/api/finance/profit-and-loss/" ? Response.json(body) : base(request, url)));
  };
  const cells = (name: string) => [...(screen.getByText(name).closest("[role=row]") as HTMLElement).children].map((cell) => cell.textContent);

  it("shows each service's profit, the shared costs with a minus, and a loss in words", async () => {
    open(report(figures(1_000_000, 100_000, 0, { lms: [900_000, 200_000], khatwa_ai: [100_000, 150_000] })));
    await screen.findByText("Money received, minus refunds");
    expect(cells("Total")).toEqual(["Total", "10,000", "4,500", "5,500", "55%", "7,000", "−500", "0", "−1,000"]);
    expect(screen.getByText("Loss").parentElement).toHaveTextContent("EGP 500");
    expect(screen.queryByText("No service")).toBeNull();
  });

  it("gives money with no service its own column, so the columns add up to the profit", async () => {
    open(report(figures(1_000_000, 100_000, 300_000, { lms: [700_000, 200_000] })));
    expect(await screen.findByText("No service")).toBeVisible();
    // 5,000 + 0 + 0 + 3,000 - 1,000 = 7,000
    expect(cells("Total")).toEqual(["Total", "10,000", "3,000", "7,000", "70%", "5,000", "0", "0", "3,000", "−1,000"]);
  });

  it("says on the service itself that its profit has no costs in it", async () => {
    open({ ...report(figures(1_000_000, 0, 0, { lms: [600_000, 200_000], khatwa_ai: [400_000, 0] })), notes: [{ code: "no_expenses_recorded", service: "khatwa_ai" }] });
    const note = await screen.findByText(/^No costs are recorded for it/);
    expect(within(note.closest("section") as HTMLElement).getByRole("heading", { name: "Khatwa AI" })).toBeVisible();
  });

  it("says which money is left out for want of an exchange rate", async () => {
    const missing = { rows_converted: 0, rows_without_rate: 1, totals_without_rate: [{ month: "2026-11", rows: 1, currency: "USD", amount_minor: 5000, exponent: 2 }] };
    open(report(figures(0, 0, 0, {}), { revenue_rows: missing }));
    expect((await screen.findByText(/^Not counted here/)).textContent).toContain("Not counted here, because there is no exchange rate: Revenue Nov 2026: USD 50");
  });

  it.each([[["finance.expenses.view"]], [["finance.revenue", "clients.business_metrics"]]])("needs the revenue and the expense permissions together: %j is refused", async (permissions) => {
    const { fetch } = renderApp("/finance/profit-and-loss", meWith(...permissions), serve().handler);
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).some((line) => line.includes("profit-and-loss"))).toBe(false);
  });
});

describe("Expense categories in Settings", () => {
  it("is read only for viewers", async () => {
    renderApp("/finance/expense-categories", meWith("finance.expenses.view"), serve().handler);
    expect(await screen.findByText("Servers")).toBeVisible();
    expect(screen.getByRole("note")).toHaveTextContent("Read only");
    expect(screen.queryByRole("button", { name: "Add category" })).toBeNull();
  });

  it("adds, renames and archives, and has no way to delete", async () => {
    const user = userEvent.setup();
    const { handler, seen } = serve();
    renderApp("/finance/expense-categories", meWith("finance.expenses.manage"), handler);
    await screen.findByText("Servers");
    expect(screen.queryByRole("button", { name: /delete|remove/i })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Add category" }));
    let dialog = within(await screen.findByRole("dialog", { name: "Add a category" }));
    await user.type(dialog.getByLabelText("Name in English"), "Legal");
    await user.type(dialog.getByLabelText("Name in Arabic"), "قانونية");
    await user.click(dialog.getByRole("button", { name: "Add" }));
    await confirmStepUp(user);
    await waitFor(() => expect(seen.posts).toHaveLength(1));
    expect(seen.posts[0]).toMatchObject({ url: "/api/finance/expense-categories/", method: "POST", body: { name: "Legal", name_ar: "قانونية" } });

    await user.click(screen.getByRole("button", { name: "Edit AI services" }));
    dialog = within(await screen.findByRole("dialog", { name: "Edit AI services" }));
    const field = dialog.getByLabelText("Name in English");
    await user.clear(field);
    await user.type(field, "AI and data");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    await confirmStepUp(user);
    await waitFor(() => expect(seen.posts).toHaveLength(2));
    expect(seen.posts[1]).toMatchObject({ url: "/api/finance/expense-categories/k2/", method: "PATCH", body: { name: "AI and data", version: 3 } });

    const card = screen.getByText("Servers").closest("li") as HTMLElement;
    await user.click(within(card).getByRole("button", { name: "Archive" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Archive" }));
    await confirmStepUp(user);
    await waitFor(() => expect(seen.posts).toHaveLength(3));
    expect(seen.posts[2]).toMatchObject({ url: "/api/finance/expense-categories/k1/", method: "PATCH", body: { active: false, version: 1 } });
  });
});

describe("Navigation", () => {
  it("lists the categories in the Settings menu for expense readers only", async () => {
    renderApp("/finance/expense-categories", meWith("finance.expenses.view"), serve().handler);
    const menu = await screen.findByRole("navigation", { name: "Settings" });
    expect(within(menu).getByRole("link", { name: "Expense categories" })).toBeVisible();
  });

  it("keeps Finance in the sidebar for someone who may only read expenses", async () => {
    renderApp("/finance/expenses", meWith("finance.expenses.view"), serve().handler);
    const main = await screen.findByRole("navigation", { name: /main/i });
    expect(within(main).getByRole("link", { name: "Finance" })).toHaveAttribute("href", "/finance/expenses");
  });
});

describe("Arabic text", () => {
  it("puts the day before the month, keeps a percentage in one piece, and has the status in Arabic", async () => {
    const me = { ...meWith("finance.expenses.view"), language: "ar" as const };
    const list = renderApp("/finance/expenses", me, serve().handler);
    expect((await screen.findAllByText(/^\d+ ديسمبر$/))[0]).toHaveAttribute("dir", "rtl");
    expect(screen.getByText(/\u2066\d+%\u2069 من الإجمالي/)).toBeVisible();
    await act(() => list.router.navigate("/finance/expenses/e1"));
    expect(await screen.findByText("محسوب")).toBeVisible();
    expect(screen.getByText(/^1 \S+ = [\d.]+ ج\.م$/)).toHaveAttribute("dir", "rtl");
  });

  it("asks what a vendor is used for in the vendor's words, not the payments page's", async () => {
    const user = userEvent.setup();
    renderApp("/finance/vendors", { ...meWith("finance.expenses.manage"), language: "ar" as const }, serve().handler);
    await user.click(await screen.findByRole("button", { name: "ضيف مورّد" }));
    expect(await screen.findByRole("textbox", { name: "بنستخدمه في إيه" })).toBeVisible();
  });

  it("has an Arabic entry for every English text the Expenses pages show", async () => {
    const { BOARD_AR } = await import("@/i18n/designBoards");
    const sources = import.meta.glob("./*.{ts,tsx}", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
    const missing = new Set<string>();
    for (const [file, text] of Object.entries(sources)) {
      if (file.includes(".test.") || file.endsWith("ExpenseCategoriesPage.tsx") || file.endsWith("codes.ts") || file.endsWith("expensesApi.ts")) continue;
      for (const match of text.matchAll(/\btx\(\s*"((?:[^"\\]|\\.)+)"\s*\)/g)) if (!BOARD_AR[match[1]!]) missing.add(match[1]!);
    }
    expect([...missing]).toEqual([]);
  });
});
