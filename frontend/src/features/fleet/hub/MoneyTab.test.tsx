import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { apiError, chooseDay, chooseOption, meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { Contract, Invoice, Payment } from "@/features/finance/financeApi";
import type { ClientDetail } from "../fleetApi";

const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: null, contract_end: null, notes: "", domain: "", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z", contacts: [],
};
const WHO = { id: "c1", name: "Client A", slug: "client-a" };
// Made-up money in the test currency XXX, whole minor units.
const contract = (terms: "shown" | "hidden" = "shown"): Contract => ({
  id: "k1", client: WHO, number: "A-001", ends_on: null, end_reason: "", ended_at: null, version: 1, created_at: "2026-12-02T10:00:00Z", commission: terms,
  versions: [{
    id: "v1", version: 1, starts_on: "2026-12-02", ends_on: null, plan: "Lifetime Standard", package: null, base_fee_minor: 3_000_000, currency: "XXX",
    billing_period: "month", payment_terms_days: 30, signed_on: "2026-12-02", created_at: "2026-12-02T10:00:00Z",
    commission_terms: { model: "percent", rate_bp: terms === "shown" ? 800 : undefined, base: "paid_orders", currency: "XXX", has_rate: true, cap_minor: undefined, tiers: undefined, bands: undefined, minimum_minor: undefined },
  }],
});
const line = (kind: "base_fee" | "commission", amount_minor: number | null) => ({ position: 1, kind, description: "x", amount_minor, basis: null, adjustment: null });
const invoice = (patch: Partial<Invoice>): Invoice => ({
  id: "i", client: WHO, contract_version: "v1", period: "2026-12", period_start: "2026-12-01", period_end: "2026-12-31", number: "INV-1", status: "issued", currency: "XXX",
  exponent: 2, subtotal_minor: 0, total_minor: 0, commission: "shown", commission_notes: [], report: null, newer_data: false, edited_at: null, built_at: null,
  issued_on: "2026-12-01", due_on: "2027-01-05", payment_terms_days: 30, days_overdue: 0, snapshot_sha256: null, voided_at: null, void_reason: null, void_reason_code: null,
  version: 1, lines: [], credit_notes: [], ...patch,
});
const INVOICES: Invoice[] = [
  invoice({ id: "i14", number: "INV-0014", period: "2026-12", status: "issued", due_on: "2026-12-04", total_minor: 3_000_000, lines: [line("base_fee", 3_000_000)] }),
  invoice({ id: "i21", number: "INV-0021", period: "2026-11", status: "overdue", due_on: "2026-12-05", days_overdue: 13, total_minor: 185_000, lines: [line("commission", 185_000)] }),
  invoice({ id: "i24", number: "INV-0024", period: "2026-12", status: "issued", due_on: "2027-01-05", total_minor: 230_000, lines: [line("commission", 230_000)] }),
];
const payment = (patch: Partial<Payment>): Payment => ({
  id: "p", client: WHO, kind: "payment", method: "bank_transfer", amount_minor: 1_000_000, currency: "XXX", exponent: 2, received_on: "2026-12-04", reference: null, note: "",
  reverses: null, reversed_by: null, reason: "", duplicate_confirmed: false, duplicate_reason: null, recorded_by: "u9", recorded_at: "2026-12-04T10:00:00Z", ...patch,
});
const PAYMENTS: Payment[] = [
  payment({ id: "p1", amount_minor: 1_000_000 }),
  payment({ id: "p2", kind: "refund", method: "cash", amount_minor: 50_000, received_on: "2026-12-06" }),
  payment({ id: "p3", amount_minor: 777_700, reversed_by: "p4", received_on: "2026-12-07" }),
  payment({ id: "p4", kind: "reversal", amount_minor: 777_700, reverses: "p3", received_on: "2026-12-08" }),
];

interface Options { contracts?: Contract[]; invoices?: Invoice[]; payments?: Payment[]; more?: boolean; fail?: "invoices" | "payments" | "contracts"; hideInvoices?: boolean }
function serve({ contracts = [contract()], invoices = INVOICES, payments = PAYMENTS, more = false, fail, hideInvoices = false }: Options = {}) {
  const writes: { path: string; body: unknown }[] = [];
  let proven = false;
  const handler = async (request: Request, url: URL) => {
    const p = url.pathname;
    if (p === "/api/clients/c1/") return Response.json(CLIENT);
    if (p === "/api/auth/step-up/") { proven = true; return new Response(null, { status: 204 }); }
    if (p === "/api/finance/contracts/") return fail === "contracts" ? apiError(500, "server_error") : Response.json({ results: contracts });
    if (p === "/api/finance/invoices/") {
      const shown = hideInvoices ? invoices.map((row) => ({ ...row, commission: "hidden" as const, total_minor: row.lines.some((l) => l.kind === "commission") ? null : row.total_minor, lines: row.lines.map((l) => (l.kind === "commission" ? { ...l, amount_minor: null } : l)) })) : invoices;
      return fail === "invoices" ? apiError(500, "server_error") : Response.json({ results: shown, more: false });
    }
    if (p === "/api/finance/clients/c1/payments/" && request.method === "GET") return fail === "payments" ? apiError(500, "server_error") : Response.json({ results: payments, more });
    if (p === "/api/finance/clients/c1/payments/" && request.method === "POST") {
      if (!proven) return apiError(403, "step_up_required", { purpose: "finance.payment" });
      writes.push({ path: p, body: await request.json() });
      return Response.json(PAYMENTS[0], { status: 201 });
    }
    const one = /^\/api\/finance\/invoices\/([\w-]+)\/$/.exec(p);
    if (one) return Response.json(invoices.find((row) => row.id === one[1]));
    if (/recipients/.test(p)) return Response.json({ results: [] });
    return undefined;
  };
  return { handler, writes };
}
const ALL = meWith("clients.view", "finance.view", "finance.manage", "finance.record_payment", "clients.business_metrics");
/** The element's visible words, one space between each piece of text (the markup puts none). */
function text(element: Element): string {
  const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
  const parts: string[] = [];
  for (let node = walker.nextNode(); node; node = walker.nextNode()) if (node.textContent?.trim()) parts.push(node.textContent.trim());
  return parts.join(" ");
}

describe("Client hub: Money tab", () => {
  it("the KPI strip: contract value, paid (payments minus refunds), balance (upfront minus payments only), overdue", async () => {
    renderApp("/clients/c1?tab=money", ALL, serve().handler);
    const strip = (await screen.findByText("Contract value")).closest("div.border-y")! as HTMLElement;
    await waitFor(() => expect(text(strip)).toContain("Paid"));
    const cells = [...strip.children].filter((cell) => cell.tagName === "DIV").map((cell) => text(cell));
    expect(cells).toEqual([
      "Contract value XXX 30,000 Lifetime Standard",
      "Paid XXX 9,500 Payments minus refunds", // 10,000 paid, 500 refunded; the reversed 7,777 and its reversal count for nothing
      "Balance XXX 20,500 Upfront minus payments", // 30,000 - 9,500: the revenue share is not in it
      "Overdue XXX 1,850 1 invoice · 13 days",
    ]);
    expect(screen.getByRole("status")).toHaveTextContent("INV-0021 is 13 days overdue.");
  });

  it("the revenue share is its own card, from the newest invoice's commission line, and is not in the balance", async () => {
    renderApp("/clients/c1?tab=money", ALL, serve().handler);
    const card = await screen.findByRole("region", { name: "Revenue share" });
    await waitFor(() => expect(text(card)).toBe("Revenue share · Dec 2026 XXX 2,300 INV-0024 · Open"));
  });

  it("the invoices list: number, what for, due day, total, status; the overdue row is the highlighted one", async () => {
    renderApp("/clients/c1?tab=money", ALL, serve().handler);
    await screen.findByText("INV-0021");
    const rows = ["INV-0014", "INV-0021", "INV-0024"].map((number) => screen.getByText(number).parentElement!);
    // newest month first; ties by number, newest number first
    expect(rows.map((row) => text(row))).toEqual([
      "INV-0014 Base fee · Dec 2026 4 Dec 2026 XXX 30,000 Open",
      "INV-0021 Revenue share · Nov 2026 5 Dec 2026 XXX 1,850 Overdue",
      "INV-0024 Revenue share · Dec 2026 5 Jan 2027 XXX 2,300 Open",
    ]);
    expect(rows[1]).toHaveClass("bg-brand-soft");
    expect(rows[0]).not.toHaveClass("bg-brand-soft");
  });

  it("the contract card: plan, upfront, revenue share rate, payment terms and the signing day", async () => {
    renderApp("/clients/c1?tab=money", ALL, serve().handler);
    const card = (await screen.findByRole("heading", { name: "Contract" })).closest("section")!;
    await within(card).findByText("Lifetime Standard");
    expect(text(card)).toBe("Contract Contract details Package Lifetime Standard Upfront XXX 30,000 Revenue share 8 % Percent of sales Payment terms 30 days Signed 2 Dec 2026");
    expect(within(card).getByRole("link", { name: "Contract details" })).toHaveAttribute("href", "/finance/contracts/c1");
  });

  it("the payments card lists each row; a refund and a reversed row are marked", async () => {
    renderApp("/clients/c1?tab=money", ALL, serve().handler);
    const card = (await screen.findByRole("heading", { name: "Payments" })).closest("section")!;
    await within(card).findByText("Refund");
    expect(text(card)).toContain("XXX 10,000 Bank transfer 4 Dec 2026");
    expect(text(card)).toContain("XXX 500 Cash Refund 6 Dec 2026");
    expect(text(card)).toContain("XXX 7,777 Bank transfer Reversed 7 Dec 2026");
    expect(text(card)).toContain("Bank transfer Reversal 8 Dec 2026");
  });

  it("EGP is written as the board does; a balance of zero reads Paid in full", async () => {
    const egp = { ...contract(), versions: [{ ...contract().versions[0]!, currency: "EGP" }] };
    const rows = [payment({ currency: "EGP", amount_minor: 3_000_000 })];
    renderApp("/clients/c1?tab=money", ALL, serve({ contracts: [egp], payments: rows, invoices: [] }).handler);
    const strip = (await screen.findByText("Contract value")).closest("div.border-y")! as HTMLElement;
    await waitFor(() => expect(text(strip)).toContain("Paid in full"));
    expect(text(strip)).toBe("Contract value EGP 30,000 Lifetime Standard Paid EGP 30,000 Upfront · paid in full Balance EGP 0 Paid in full Overdue EGP 0 No overdue invoice");
  });

  it("without clients.business_metrics the commission amounts are not shown or computed", async () => {
    renderApp("/clients/c1?tab=money", meWith("clients.view", "finance.view"), serve({ contracts: [contract("hidden")], hideInvoices: true }).handler);
    const card = await screen.findByRole("region", { name: "Revenue share" });
    await waitFor(() => expect(text(card)).toBe("Revenue share · Dec 2026 — Hidden for your role"));
    expect(screen.getAllByText("Hidden for your role").length).toBeGreaterThan(1);
    const strip = screen.getByText("Contract value").closest("div.border-y")!;
    expect(text(strip)).toContain("Overdue — 1 invoice · 13 days"); // the overdue invoice is a commission one: its total is hidden
  });

  it("a balance it cannot tell honestly is a dash with the reason: another currency, or payments held back", async () => {
    renderApp("/clients/c1?tab=money", ALL, serve({ payments: [payment({ currency: "USD" })] }).handler);
    await screen.findByText("Other currencies left out");
    expect(text(screen.getByText("Balance").closest("div")!)).toBe("Balance — Other currencies left out");
  });

  it("states: nothing yet reads as empty, not as zero", async () => {
    renderApp("/clients/c1?tab=money", ALL, serve({ contracts: [], invoices: [], payments: [] }).handler);
    expect(await screen.findByText("No invoice yet")).toBeVisible();
    expect(screen.getAllByText("No contract yet")).toHaveLength(2); // under Contract value, and in the Contract card
    expect(screen.getByText("No payment yet")).toBeVisible();
    expect(screen.getByText("No revenue share line yet")).toBeVisible();
    expect(screen.queryByRole("status")).toBeNull();
  });

  it.each([["invoices", "Could not load this client's invoices"], ["payments", "Could not load this client's payments"], ["contracts", "Could not load this client's contracts"]] as const)(
    "a failing %s query shows its error with a retry",
    async (fail, title) => {
      renderApp("/clients/c1?tab=money", ALL, serve({ fail }).handler);
      expect(await screen.findByText(title)).toBeVisible();
      expect(screen.getByRole("button", { name: /Try again|Retry/ })).toBeVisible();
    },
  );

  it("the loading state shows no numbers", () => {
    renderApp("/clients/c1?tab=money", ALL, () => new Promise<Response>(() => undefined) as never);
    expect(screen.queryByText("Contract value")).toBeNull();
  });

  it("no New invoice button: invoices are built by the system", async () => {
    renderApp("/clients/c1?tab=money", ALL, serve().handler);
    await screen.findByText("INV-0021");
    expect(screen.queryByRole("button", { name: /New invoice/ })).toBeNull();
  });
});

describe("Client hub: Money tab permissions", () => {
  it("the tab is offered to the finance readers only, and its data is never asked for otherwise", async () => {
    const { fetch } = renderApp("/clients/c1?tab=money", meWith("clients.view"), serve().handler);
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
    expect(screen.queryByRole("tab", { name: "Money" })).toBeNull();
    expect(screen.queryByText("Contract value")).toBeNull(); // the address names it, the page falls back to Overview
    expect(requestsOf(fetch).filter((line) => line.includes("/api/finance/"))).toEqual([]);
  });

  it("finance.view reads everything but offers no Record payment, no invoice actions", async () => {
    const user = userEvent.setup();
    renderApp("/clients/c1?tab=money", meWith("clients.view", "finance.view"), serve().handler);
    expect(await screen.findByRole("tab", { name: "Money" })).toHaveAttribute("aria-selected", "true");
    await screen.findByText("INV-0021");
    expect(screen.queryByRole("button", { name: /Record payment/ })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Actions INV-0021" }));
    await user.click(await screen.findByRole("menuitem", { name: "View invoice" }));
    const detail = within(await screen.findByRole("dialog", { name: /^Invoice INV-0021/ }));
    expect(detail.queryByRole("toolbar", { name: "Invoice actions" })).toBeNull();
  });

  it("finance.manage alone: the contract and invoices, no payment, balance or paid figure, and no payments request", async () => {
    const { fetch } = renderApp("/clients/c1?tab=money", meWith("clients.view", "finance.manage"), serve().handler);
    await screen.findByText("INV-0021");
    const strip = screen.getByText("Contract value").closest("div.border-y")!;
    expect(text(strip)).toBe("Contract value XXX 30,000 Lifetime Standard Overdue XXX 1,850 1 invoice · 13 days");
    expect(screen.queryByRole("heading", { name: "Payments" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/payments/"))).toEqual([]);
  });

  it("finance.record_payment alone: the paid figure and the payments, and nothing from contracts or invoices", async () => {
    const { fetch } = renderApp("/clients/c1?tab=money", meWith("clients.view", "finance.record_payment"), serve().handler);
    expect(await screen.findByRole("heading", { name: "Payments" })).toBeVisible();
    await screen.findByText("Refund");
    expect(screen.getByText("Paid")).toBeVisible();
    expect(screen.getByRole("button", { name: /Record payment/ })).toBeVisible();
    expect(screen.queryByText("Contract value")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Invoices" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/contracts/") || line.includes("/invoices/"))).toEqual([]);
  });
});

describe("Client hub: Money tab flows", () => {
  it("View invoice opens the finance page's invoice dialog; finance.manage sees its actions", async () => {
    const user = userEvent.setup();
    renderApp("/clients/c1?tab=money", ALL, serve().handler);
    await screen.findByText("INV-0021");
    await user.click(screen.getByRole("button", { name: "Actions INV-0021" }));
    await user.click(await screen.findByRole("menuitem", { name: "View invoice" }));
    const detail = within(await screen.findByRole("dialog", { name: /^Invoice INV-0021, Nov 2026/ }));
    expect(await detail.findByRole("toolbar", { name: "Invoice actions" })).toBeVisible();
  });

  it("Record payment opens the finance page's form and records the payment with a fresh code", async () => {
    const user = userEvent.setup();
    const success = vi.spyOn(toast, "success");
    const { handler, writes } = serve();
    renderApp("/clients/c1?tab=money", ALL, handler);
    await user.click(await screen.findByRole("button", { name: /Record payment/ }));
    const dialog = within(await screen.findByRole("dialog", { name: "Record payment" }));
    expect(dialog.getByLabelText("Currency")).toHaveValue("XXX");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Kind" }), "Payment received");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Method" }), "InstaPay");
    await user.type(dialog.getByLabelText("Amount"), "1500");
    await user.click(dialog.getByLabelText("Received on"));
    await chooseDay(user, "2026-12-01");
    await user.click(dialog.getByRole("button", { name: "Record" }));
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    await user.type(stepUp.getByLabelText("Authenticator code"), "135790");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(writes).toEqual([{
      path: "/api/finance/clients/c1/payments/",
      body: { kind: "payment", method: "instapay", amount_minor: 150_000, currency: "XXX", received_on: "2026-12-01", reference: null, note: "" },
    }]));
    await waitFor(() => expect(success).toHaveBeenCalledWith("Payment recorded."));
  });
});

describe("Client hub: Money tab in Arabic", () => {
  it("every word it writes has an Egyptian Arabic entry (status words, payment words, the overdue sentence)", async () => {
    const { BOARD_AR } = await import("@/i18n/designBoards");
    for (const word of [
      "Money", "Contract value", "Paid", "Balance", "Overdue", "Revenue share", "Invoices", "Contract", "Payments", "Draft", "Open · state", "Overdue · state", "Void",
      "Bank transfer", "InstaPay", "Mobile wallet", "Cash", "Other", "Refund", "Reversal", "Reversed", "Base fee", "Adjustment", "View invoice", "Contract details",
      "{number} is {days} overdue.", "{count} invoices are overdue. The oldest is {days} late.", "1 day", "2 days", "{n} days", "{n} days · rule", "1 invoice", "2 invoices", "{n} invoices",
      "Student bands", "Flat monthly fee", "Minimum or percent", "Percent of sales", "Hidden for your role", "Upfront minus payments", "Payments minus refunds",
    ]) expect(BOARD_AR[word], word).toBeTruthy();
  });
});
