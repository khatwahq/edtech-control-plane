import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, chooseOption, meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { Expense, ExpenseCategory, Vendor } from "./expensesApi";

// Made-up ledger: vendors, categories and amounts are test data.
const SERVERS: ExpenseCategory = { id: "k1", slug: "servers", name: "Servers", name_ar: "سيرفرات", active: true, version: 1 };
const AI: ExpenseCategory = { id: "k2", slug: "ai", name: "AI services", name_ar: "خدمات AI", active: true, version: 3 };
const VENDOR: Vendor = { id: "v1", name: "Contabo", purpose: "Client servers", category: SERVERS, currency: "EUR", paid_from: "Visa ·· 4417", service: null, note: "", active: true, version: 2 };
const VENDOR2: Vendor = { id: "v2", name: "Claude API", purpose: "AI text", category: AI, currency: "USD", paid_from: "Visa ·· 4417", service: null, note: "", active: true, version: 1 };

function expense(over: Partial<Expense> = {}): Expense {
  return {
    id: "e1", kind: "expense", spent_on: "2026-12-05", vendor: { id: "v1", name: "Contabo" }, category: SERVERS, amount_minor: 500, currency: "EUR", exponent: 2,
    fx_rate: "58.00", fx_currency: "EGP", paid_from: "Visa ·· 4417", recurring: true, cycle: "monthly", note: "Staging server", company_wide: false,
    allocations: [{ client: { id: "c1", name: "Bluebird Tutors", slug: "bluebird" }, service: "lms", amount_minor: 500 }], reverses: null, reversed_by: null, reason: "",
    recorded_by: "u1", recorded_at: "2026-12-05T10:00:00Z", ...over,
  };
}
const E1 = expense();
const E2 = expense({ id: "e2", vendor: { id: "v2", name: "Claude API" }, category: AI, amount_minor: 4000, currency: "USD", note: "Top-up", recurring: false, cycle: null, company_wide: true, allocations: [] });

interface Seen { posts: { url: string; method: string; body: Record<string, unknown> }[] }

function serve(rows: Expense[] = [E1, E2], seen: Seen = { posts: [] }) {
  let proven = false;
  const handler = async (request: Request, url: URL) => {
    const path = url.pathname;
    if (path === "/api/auth/step-up/") { proven = true; return new Response(null, { status: 204 }); }
    if (request.method !== "GET" && path.startsWith("/api/finance/")) {
      if (!proven) return apiError(403, "step_up_required", { purpose: "finance.expenses" });
      proven = false;
      const body = (await request.clone().json()) as Record<string, unknown>;
      seen.posts.push({ url: path, method: request.method, body });
      if (path.endsWith("/reverse/")) return Response.json({ ...expense({ id: "r1", kind: "reversal", reverses: "e1", reason: String(body.reason) }) }, { status: 201 });
      return Response.json({ ...E1, id: "new", version: 5 }, { status: 201 });
    }
    if (path === "/api/finance/expenses/") return Response.json({ results: rows, more: false });
    const one = /^\/api\/finance\/expenses\/([a-z0-9]+)\/$/.exec(path);
    if (one) return Response.json(rows.find((row) => row.id === one[1]) ?? rows[0]);
    if (path === "/api/finance/vendors/") return Response.json({ results: [VENDOR, VENDOR2], more: false });
    if (path === "/api/finance/expense-categories/") return Response.json({ results: [SERVERS, AI], more: false });
    if (path === "/api/finance/fx-rates/") return Response.json({ results: [], more: false });
    if (path === "/api/finance/revenue/") return Response.json({ months: ["2026-12"], columns: ["revenue"], payments_linked: false, clients: [], fleet: { revenue: [{ month: "2026-12", amounts: [{ currency: "EGP", amount_minor: 3850000, exponent: 2 }] }] } });
    if (path === "/api/clients/") return Response.json({ count: 0, next: null, previous: null, results: [] });
    return undefined;
  };
  return { handler, seen };
}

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
  it("shows the finance tab bar with the pieces that have no backend disabled", async () => {
    renderApp("/finance/expenses", meWith("finance.expenses.view", "finance.view"), serve().handler);
    await screen.findByText("Claude API");
    const tabs = screen.getByRole("navigation", { name: "Finance" });
    expect(within(tabs).getAllByRole("link").map((link) => link.textContent)).toEqual(["Contracts", "Expenses", "Vendors", "Profit and loss"]);
    expect(within(tabs).getByText("Payments")).toHaveAttribute("aria-disabled", "true");
    expect(within(tabs).getByText("Invoices")).toHaveAttribute("aria-disabled", "true");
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

  it("reads every page of a long period, and counts them all in the total", async () => {
    const base = serve().handler;
    const offsets: string[] = [];
    renderApp("/finance/expenses", meWith("finance.expenses.view"), async (request, url) => {
      if (url.pathname !== "/api/finance/expenses/" || url.searchParams.get("period") !== "this_month") return base(request, url);
      const offset = url.searchParams.get("offset") ?? "0";
      offsets.push(offset);
      const row = (id: string, amount_minor: number) => expense({ id, currency: "EGP", fx_rate: null, fx_currency: null, amount_minor, recurring: false, cycle: null });
      return offset === "0" ? Response.json({ results: [row("p1", 100000), row("p2", 200000)], more: true })
        : Response.json({ results: [row("p2", 200000), row("p3", 400000)], more: false }); // p2 again: the pages moved
    });
    const card = (await screen.findByText("Total spent")).parentElement as HTMLElement;
    await waitFor(() => expect(card).toHaveTextContent("7,000"));
    expect(offsets).toEqual(["0", "2"]);
  });

  it("shows a reversed expense as reversed, not counted in the total", async () => {
    renderApp("/finance/expenses", meWith("finance.expenses.view"), serve([expense({ reversed_by: "r1" }), E2]).handler);
    expect(await screen.findByText("Reversed")).toBeVisible();
    expect(screen.getByText(/1 reversed not counted/)).toBeVisible();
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

describe("Expense detail", () => {
  it("shows what was recorded, where it is counted, and a disabled receipt", async () => {
    renderApp("/finance/expenses/e1", meWith("finance.expenses.manage"), serve().handler);
    expect(await screen.findByRole("heading", { name: "Contabo" })).toBeVisible();
    expect(screen.getByText("Bluebird Tutors")).toBeVisible();
    expect(screen.getByText("Staging server")).toBeVisible();
    expect(screen.getByText(/cannot be edited/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Open" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Reverse…" })).toBeEnabled();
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
});

describe("Vendors", () => {
  it("lists vendors with their spend, and shows the billing fields the API lacks as disabled", async () => {
    renderApp("/finance/vendors", meWith("finance.expenses.view"), serve().handler);
    expect(await screen.findByText("Contabo")).toBeVisible();
    expect(screen.getByText("Client servers")).toBeVisible();
    expect(screen.getByRole("button", { name: "Add vendor" })).toBeDisabled();
    expect(screen.queryByRole("radiogroup", { name: "Period" })).toBeNull(); // the board has no period row here
    expect(screen.getByText("Subscription").closest("[aria-disabled=true]")).not.toBeNull();
  });

  it("adds a vendor with a step-up", async () => {
    const user = userEvent.setup();
    const { handler, seen } = serve();
    renderApp("/finance/vendors", meWith("finance.expenses.manage"), handler);
    await user.click(await screen.findByRole("button", { name: "Add vendor" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Add vendor" }));
    await user.click(sheet.getByRole("button", { name: "Save vendor" }));
    expect(await sheet.findByText("Write a name.")).toBeVisible();
    await user.type(sheet.getByLabelText(/Name/), "Hetzner");
    await user.click(sheet.getByRole("button", { name: "Save vendor" }));
    await confirmStepUp(user);
    await waitFor(() => expect(seen.posts).toHaveLength(1));
    expect(seen.posts[0]).toMatchObject({ url: "/api/finance/vendors/", method: "POST", body: { name: "Hetzner" } });
  });

  it("switches a vendor off with the version it was read at, never deleting it", async () => {
    const user = userEvent.setup();
    const { handler, seen } = serve();
    renderApp("/finance/vendors", meWith("finance.expenses.manage"), handler);
    const row = (await screen.findByText("Contabo")).closest("[role=row]") as HTMLElement;
    await user.click(within(row).getByRole("button", { name: "Actions" }));
    expect(screen.queryByRole("menuitem", { name: /delete/i })).toBeNull();
    await user.click(await screen.findByRole("menuitem", { name: "Switch off" }));
    await confirmStepUp(user);
    await waitFor(() => expect(seen.posts).toHaveLength(1));
    expect(seen.posts[0]).toMatchObject({ url: "/api/finance/vendors/v1/", method: "PATCH", body: { active: false, version: 2 } });
  });
});

describe("Profit and loss", () => {
  it("shows revenue and expenses with both permissions", async () => {
    renderApp("/finance/profit-and-loss", meWith("finance.expenses.view", "finance.revenue", "clients.business_metrics"), serve().handler);
    expect(await screen.findByText("Money received from clients")).toBeVisible();
    expect(screen.queryByText("Hidden for your role")).toBeNull();
  });

  it("hides the money it may not show: revenue without the revenue permissions", async () => {
    renderApp("/finance/profit-and-loss", meWith("finance.expenses.view"), serve().handler);
    expect(await screen.findAllByText("Hidden for your role")).not.toHaveLength(0);
  });
});

describe("Profit and loss: shared costs", () => {
  it("are what no service carries, so the columns add up to the expenses", async () => {
    const egp = (id: string, amount_minor: number, allocations: Expense["allocations"]) =>
      expense({ id, currency: "EGP", fx_rate: null, fx_currency: null, amount_minor, allocations, company_wide: allocations.length === 0 });
    const client = E1.allocations[0]!.client;
    const rows = [
      egp("a", 100_000, []), // the whole company
      egp("b", 50_000, [{ client, service: null, amount_minor: 50_000 }]), // a client, no service
      egp("c", 90_000, [{ client, service: "lms", amount_minor: 60_000 }, { client, service: null, amount_minor: 30_000 }]), // part of each
    ];
    renderApp("/finance/profit-and-loss", meWith("finance.expenses.view", "finance.revenue", "clients.business_metrics"), serve(rows).handler);
    const total = (await screen.findByText("Total")).closest("[role=row]") as HTMLElement;
    expect(total).toHaveTextContent("2,400"); // 1,000 + 500 + 900
    expect(total.lastElementChild).toHaveTextContent("−1,800"); // 1,000 + 500 + 300; the other 600 is the LMS's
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
