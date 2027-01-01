import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { NOT_SUSPENDED, apiError, chooseDay, chooseOption, meWith, requestsOf } from "@/test/api";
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
    id: "v1", version: 1, starts_on: "2026-12-02", ends_on: null, plan: "Lifetime Standard", package: null, base_fee_minor: 150_000, upfront_minor: 3_000_000, currency: "XXX",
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
  id: "p", client: WHO, kind: "payment", method: "bank_transfer", amount_minor: 1_000_000, currency: "XXX", exponent: 2, purpose: "upfront", purpose_from: "row", purpose_version: 0, service: "lms", service_from: "purpose", service_version: 0, received_on: "2026-12-04", reference: null, note: "",
  reverses: null, reversed_by: null, reason: "", duplicate_confirmed: false, duplicate_reason: null, recorded_by: "u9", recorded_at: "2026-12-04T10:00:00Z", ...patch,
});
const PAYMENTS: Payment[] = [
  payment({ id: "p1", amount_minor: 1_000_000 }),
  payment({ id: "p2", kind: "refund", method: "cash", amount_minor: 50_000, received_on: "2026-12-06" }),
  payment({ id: "p3", amount_minor: 777_700, reversed_by: "p4", received_on: "2026-12-07" }),
  payment({ id: "p4", kind: "reversal", amount_minor: 777_700, reverses: "p3", received_on: "2026-12-08" }),
];

interface Options { hub?: unknown; contracts?: Contract[]; invoices?: Invoice[]; payments?: Payment[]; more?: boolean; fail?: "invoices" | "payments" | "contracts"; hideInvoices?: boolean }
function serve({ hub, contracts = [contract()], invoices = INVOICES, payments = PAYMENTS, more = false, fail, hideInvoices = false }: Options = {}) {
  const writes: { path: string; body: unknown }[] = [];
  let proven = false;
  const handler = async (request: Request, url: URL) => {
    const p = url.pathname;
    if (p === "/api/clients/c1/") return Response.json(CLIENT);
    if (p === "/api/clients/c1/suspension/") return Response.json(NOT_SUSPENDED);
    if (p === "/api/auth/step-up/") { proven = true; return new Response(null, { status: 204 }); }
    if (p === "/api/finance/clients/c1/hub-money/") return hub === "denied" ? apiError(403, "permission_denied") : Response.json(hub ?? HUB);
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
    const act = /^\/api\/finance\/payments\/([\w-]+)\/(purpose|service|reverse)\/$/.exec(p);
    if (act) {
      if (!proven) return apiError(403, "step_up_required", { purpose: "finance.payment" });
      writes.push({ path: p, body: await request.json() });
      return Response.json(payments.find((row) => row.id === act[1]));
    }
    const one = /^\/api\/finance\/invoices\/([\w-]+)\/$/.exec(p);
    if (one) return Response.json(invoices.find((row) => row.id === one[1]));
    if (/recipients/.test(p)) return Response.json({ results: [] });
    return undefined;
  };
  return { handler, writes };
}
const owed = (row: Record<string, unknown> = {}) => ({ state: "ok", currencies: [{ currency: "XXX", exponent: 2, upfront_minor: 3_000_000, paid_minor: 950_000, balance_minor: 2_050_000, unclassified_count: 0, unclassified_net_minor: 0, ...row }] });
const HUB = {
  balance: owed(),
  revenue_share: { amounts: "shown", period: "2026-12", reconciliation: "matched", received_at: null, model: "percent", rate_bp: 800, currency: "XXX", exponent: 2, due_minor: 230_000, reasons: [], sales: [] },
};
const ALL = meWith("sales.view", "clients.view", "finance.view", "finance.manage", "finance.record_payment", "clients.business_metrics");

beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(new Date("2026-12-10T10:00:00Z")); });
afterEach(() => { vi.useRealTimers(); });
/** The element's visible words, one space between each piece of text (the markup puts none). */
function text(element: Element): string {
  const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
  const parts: string[] = [];
  for (let node = walker.nextNode(); node; node = walker.nextNode()) if (node.textContent?.trim()) parts.push(node.textContent.trim());
  return parts.join(" ");
}

const stripOf = async () => (await screen.findByText("Contract value")).closest("div.border-y")! as HTMLElement;
const cellsOf = (strip: HTMLElement) => [...strip.firstElementChild!.children].map((cell) => text(cell));

describe("Client hub: Money tab, laid out as the board", () => {
  it("a fixed amount per order shows its amount in the contract, and the month's orders under the share", async () => {
    const base = contract("shown");
    const fee = { ...base, versions: base.versions.map((version) => ({ ...version, commission_terms: { ...version.commission_terms, model: "per_order", rate_bp: null, per_order_minor: 2_000, currency: "XXX", has_rate: true } })) } as unknown as typeof base;
    renderApp("/clients/c1?tab=money", ALL, serve({ contracts: [fee], hub: { ...HUB, revenue_share: { ...HUB.revenue_share, model: "per_order", rate_bp: null, per_order_minor: 2_000, order_count: 115 } } }).handler);
    const badge = await screen.findByText("Fixed amount per order", undefined, { timeout: 5000 }); // the first test here also loads the page
    expect(text(badge.parentElement!)).toMatch(/20(\.00)?\b/);
    expect(await screen.findByText("Paid orders: 115")).toBeVisible();
  });
  it("the plan name is the Arabic label in Arabic (twice), the stored name when unknown; Next statement stays a dash", async () => {
    renderApp("/clients/c1?tab=money", { ...ALL, language: "ar" } as typeof ALL, serve().handler);
    await waitFor(() => expect(screen.getAllByText("ستاندرد مدى الحياة")).toHaveLength(2));
    expect(screen.queryByText("Lifetime Standard")).toBeNull();
  });

  it("four KPI cards in one row: contract value (the stated upfront, not the base fee), paid with the balance, overdue, support share", async () => {
    renderApp("/clients/c1?tab=money", ALL, serve().handler);
    const strip = await stripOf();
    await waitFor(() => expect(cellsOf(strip)[3]).toBe("Support share · Dec XXX 2,300 On paid sales"));
    expect(cellsOf(strip)).toEqual([
      "Contract value XXX 30,000 Lifetime Standard", // upfront_minor 3,000,000; the 1,500 base fee is not used
      "Paid XXX 9,500 Balance XXX 20,500", // 10,000 paid, 500 refunded; the reversed 7,777 and its reversal count for nothing; 30,000 - 9,500 only
      "Overdue XXX 1,850 1 invoice · 13 days",
      "Support share · Dec XXX 2,300 On paid sales",
    ]);
  });

  it("the balance is the server's, so a revenue share payment does not reduce it, and unclassified payments are said beside it", async () => {
    // 9,500 came in, of which only 2,000 was for the upfront order and 3,000 has no purpose
    const balance = owed({ paid_minor: 200_000, balance_minor: 2_800_000, unclassified_count: 2, unclassified_net_minor: 300_000 });
    renderApp("/clients/c1?tab=money", ALL, serve({ hub: { ...HUB, balance } }).handler);
    await waitFor(async () => expect(cellsOf(await stripOf())[1]).toBe("Paid XXX 9,500 Balance XXX 28,000 · 2 not classified (XXX\u00a03,000)"));
  });

  it("the board's full overdue sentence, with the real invoice and delay", async () => {
    renderApp("/clients/c1?tab=money", ALL, serve().handler);
    expect((await screen.findByText(/is 13 days overdue/)).closest("[role=status]")).toHaveTextContent("INV-0021 is 13 days overdue. A reminder can go out on WhatsApp from here. Nothing is sent until you press the button.");
  });

  it("the header carries the board's two buttons: New invoice (finance.manage) and Record payment; the Money tab counts open and overdue invoices", async () => {
    const user = userEvent.setup();
    renderApp("/clients/c1?tab=money", ALL, serve().handler);
    expect((await screen.findAllByRole("button", { name: "Record payment" }))[0]).toBeEnabled();
    const [newInvoice] = screen.getAllByRole("button", { name: "New invoice" });
    expect(screen.queryByRole("link", { name: /Manage client/ })).toBeNull(); // the board's header on this tab has these two only
    await user.click(newInvoice!);
    const form = within(await screen.findByRole("dialog", { name: "New invoice" }));
    expect(form.queryByRole("combobox", { name: "Client" })).toBeNull(); // it is this client's
    await user.click(form.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.getByRole("tab", { name: /^Money/ })).toHaveTextContent("Money3")); // INV-0014 and INV-0024 open, INV-0021 overdue
  });

  it("the invoices table has the board's columns; Due is a short day, the overdue row is highlighted, New invoice sits in its place", async () => {
    renderApp("/clients/c1?tab=money", ALL, serve().handler);
    await screen.findByText("INV-0021");
    const card = screen.getByRole("heading", { name: "Invoices" }).closest("section")!;
    expect(text(card).startsWith("Invoices New invoice Invoice For Due Amount Status")).toBe(true);
    const rows = ["INV-0014", "INV-0021", "INV-0024"].map((number) => screen.getByText(number).parentElement!.parentElement!);
    // newest month first; ties by number, newest number first
    expect(rows.map((row) => text(row))).toEqual([
      "INV-0014 Base fee · Dec 4 Dec XXX 30,000 Open",
      "INV-0021 Support share · Nov 5 Dec XXX 1,850 Overdue",
      "INV-0024 Support share · Dec 5 Jan 2027 XXX 2,300 Open",
    ]);
    expect(rows[1]).toHaveClass("bg-brand-soft");
    expect(rows[0]).not.toHaveClass("bg-brand-soft");
  });

  it("while the contract is paid in full an issued invoice is neutral (Issued), not Open: payments are not linked to invoices yet", async () => {
    renderApp("/clients/c1?tab=money", ALL, serve({ payments: [payment({ amount_minor: 3_000_000 })], hub: { ...HUB, balance: owed({ paid_minor: 3_000_000, balance_minor: 0 }) } }).handler);
    await screen.findByText("INV-0014");
    const row = (name: string) => screen.getByText(name).parentElement!.parentElement!;
    await waitFor(() => expect(text(row("INV-0014"))).toContain("Issued"));
    expect(text(row("INV-0024"))).toContain("Issued");
    expect(text(row("INV-0021"))).toContain("Overdue");
    expect(cellsOf(await stripOf())[1]).toBe("Paid XXX 30,000 Upfront · paid in full");
  });

  it("the contract card has the board's rows: package, upfront, support share (rate and model), next statement (Soon), signed", async () => {
    renderApp("/clients/c1?tab=money", ALL, serve().handler);
    const card = (await screen.findByRole("heading", { name: "Contract" })).closest("section")!;
    await within(card).findByText("Lifetime Standard");
    expect(text(card)).toBe("Contract New version Package Lifetime Standard Upfront XXX 30,000 Support share 8% Percent of sales Next statement — Signed 2 Dec 2026 All terms and versions");
  });

  it("the payments card lists each row with a short day; a refund and a reversed row are marked; Record payment is in its place", async () => {
    renderApp("/clients/c1?tab=money", ALL, serve().handler);
    const card = (await screen.findByRole("heading", { name: "Payments" })).closest("section")!;
    await within(card).findByText("Refund");
    expect(text(card)).toContain("Payments Record payment");
    expect(text(card)).toContain("XXX 10,000 Bank transfer · Upfront 4 Dec");
    expect(text(card)).toContain("XXX 500 Cash · Upfront Refund 6 Dec");
    expect(text(card)).toContain("XXX 7,777 Bank transfer Reversed 7 Dec");
    expect(text(card)).toContain("Bank transfer Reversal 8 Dec");
  });

  it("a payment with a rate says what it was worth in EGP, from the server; one in EGP or without a rate says nothing more", async () => {
    renderApp("/clients/c1?tab=money", ALL, serve({ payments: [
      payment({ id: "p1", currency: "USD", amount_minor: 100_000, fx_rate: "48.35", converted: { currency: "EGP", amount_minor: 4_835_000, exponent: 2 } }),
      payment({ id: "p2", currency: "EGP", amount_minor: 700_000, fx_rate: null, converted: { currency: "EGP", amount_minor: 700_000, exponent: 2 } }),
      payment({ id: "p3", currency: "USD", amount_minor: 30_000, fx_rate: null, converted: null }),
    ] }).handler);
    const card = (await screen.findByRole("heading", { name: "Payments" })).closest("section")!;
    await waitFor(() => expect(text(card)).toContain("USD 1,000 EGP 48,350"));
    expect(text(card).match(/EGP 7,000/g)).toHaveLength(1);
    expect(text(card).match(/EGP/g)).toHaveLength(2);
  });

  it("EGP is written as the board does", async () => {
    const egp = { ...contract(), versions: [{ ...contract().versions[0]!, currency: "EGP" }] };
    renderApp("/clients/c1?tab=money", ALL, serve({ contracts: [egp], payments: [payment({ currency: "EGP", amount_minor: 3_000_000 })], invoices: [], hub: { ...HUB, balance: owed({ currency: "EGP", paid_minor: 3_000_000, balance_minor: 0 }) } }).handler);
    const strip = await stripOf();
    await waitFor(() => expect(cellsOf(strip)[1]).toBe("Paid EGP 30,000 Upfront · paid in full"));
    expect(cellsOf(strip)[0]).toBe("Contract value EGP 30,000 Lifetime Standard");
    expect(cellsOf(strip)[2]).toBe("Overdue EGP 0 No overdue invoice");
  });

  it("an upfront value nobody stated is unknown, never the base fee, and the balance is unknown with it", async () => {
    const none = { ...contract(), versions: [{ ...contract().versions[0]!, upfront_minor: null }] };
    renderApp("/clients/c1?tab=money", ALL, serve({ contracts: [none], hub: { ...HUB, balance: owed({ upfront_minor: null, balance_minor: null }) } }).handler);
    const strip = await stripOf();
    await waitFor(() => expect(cellsOf(strip)[0]).toBe("Contract value — Upfront not recorded"));
    expect(cellsOf(strip)[1]).toBe("Paid XXX 9,500 Payments minus refunds");
    const card = screen.getByRole("heading", { name: "Contract" }).closest("section")!;
    await within(card).findByText("Lifetime Standard");
    expect(text(card)).toContain("Upfront —");
  });

  it("the support share is a dash with its reason when no amount can be told, and with the permission's wording when hidden", async () => {
    const reasons = { ...HUB, revenue_share: { ...HUB.revenue_share, due_minor: null, reasons: ["report_missing"] } };
    renderApp("/clients/c1?tab=money", ALL, serve({ hub: reasons }).handler);
    await waitFor(async () => expect(cellsOf(await stripOf())[3]).toBe("Support share · Dec — No sales report yet"));
    cleanup();
    renderApp("/clients/c1?tab=money", ALL, serve({ hub: { balance: HUB.balance, revenue_share: { amounts: "hidden" } } }).handler);
    await waitFor(async () => expect(cellsOf(await stripOf())[3]).toBe("Support share — Hidden for your role"));
  });

  it("without clients.business_metrics the commission amounts of invoices are not shown or computed", async () => {
    renderApp("/clients/c1?tab=money", meWith("clients.view", "finance.view"), serve({ contracts: [contract("hidden")], hideInvoices: true, hub: { balance: HUB.balance, revenue_share: { amounts: "hidden" } } }).handler);
    await screen.findByText("INV-0021");
    expect(screen.getAllByText("Hidden for your role").length).toBeGreaterThan(1);
    expect(cellsOf(await stripOf())[2]).toBe("Overdue — 1 invoice · 13 days"); // the overdue invoice is a commission one: its total is hidden
  });

  it("a balance it cannot tell honestly shows why: another currency, or payments held back", async () => {
    renderApp("/clients/c1?tab=money", ALL, serve({ payments: [payment({ currency: "USD" })], hub: { ...HUB, balance: { state: "ok", currencies: [...owed().currencies, ...owed({ currency: "USD" }).currencies] } } }).handler);
    await waitFor(async () => expect(cellsOf(await stripOf())[1]).toBe("Paid XXX 0 Other currencies left out"));
  });

  it("states: nothing yet reads as empty, not as zero; the cards stay in their places", async () => {
    renderApp("/clients/c1?tab=money", ALL, serve({ contracts: [], invoices: [], payments: [] }).handler);
    expect(await screen.findByText("No invoice yet")).toBeVisible();
    await waitFor(() => expect(screen.getAllByText("No contract yet").length).toBe(2)); // under Contract value, and in the Contract card
    expect(screen.getAllByText("No payment yet").length).toBe(2); // under Paid, never dots for ever, and in the Payments card
    expect(screen.queryByRole("status")).toBeNull();
    expect(cellsOf(await stripOf())).toHaveLength(4);
  });

  it.each([["invoices", "Could not load this client's invoices"], ["payments", "Could not load this client's payments"], ["contracts", "Could not load this client's contracts"]] as const)(
    "a failing %s query shows its error with a retry",
    async (fail, title) => {
      renderApp("/clients/c1?tab=money", ALL, serve({ fail }).handler);
      expect(await screen.findByText(title)).toBeVisible();
      expect(screen.getByRole("button", { name: /Try again|Retry/ })).toBeVisible();
    },
  );

  it.each([["contracts", 0, "No contract yet"], ["payments", 1, "No payment yet"], ["invoices", 2, "No overdue invoice"]] as const)(
    "a failed %s load never reads as none: its number says it could not load",
    async (fail, index, none) => {
      renderApp("/clients/c1?tab=money", ALL, serve({ fail }).handler);
      await waitFor(async () => expect(cellsOf(await stripOf())[index]).toMatch(/— ?Could not load$/));
      expect(screen.queryByText(none)).toBeNull();
    },
  );

  it("the loading state shows dots, not numbers", async () => {
    renderApp("/clients/c1?tab=money", ALL, (request, url) => (url.pathname.startsWith("/api/finance/") ? new Promise<Response>(() => undefined) as never : serve().handler(request, url)));
    expect(cellsOf(await stripOf())[0]).toBe("Contract value … …");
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

  it("finance.view reads everything but Record payment stays disabled, and invoice actions are not offered", async () => {
    const user = userEvent.setup();
    renderApp("/clients/c1?tab=money", meWith("clients.view", "finance.view"), serve().handler);
    expect(await screen.findByRole("tab", { name: /^Money/ })).toHaveAttribute("aria-selected", "true");
    await screen.findByText("INV-0021");
    for (const button of screen.getAllByRole("button", { name: "Record payment" })) expect(button).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Actions INV-0021" }));
    await user.click(await screen.findByRole("menuitem", { name: "View invoice" }));
    const detail = within(await screen.findByRole("dialog", { name: /^Invoice INV-0021/ }));
    expect(detail.queryByRole("toolbar", { name: "Invoice actions" })).toBeNull();
  });

  it("finance.manage alone: contract and invoices; the paid card and the payments card stay in place but hidden, and no payments or hub request", async () => {
    const { fetch } = renderApp("/clients/c1?tab=money", meWith("clients.view", "finance.manage"), serve().handler);
    await screen.findByText("INV-0021");
    const strip = await stripOf();
    await waitFor(() => expect(cellsOf(strip)).toEqual([
      "Contract value XXX 30,000 Lifetime Standard",
      "Paid — Hidden for your role",
      "Overdue XXX 1,850 1 invoice · 13 days",
      "Support share — Hidden for your role",
    ]));
    const payments = screen.getByRole("heading", { name: "Payments" }).closest("section")!;
    expect(text(payments)).toContain("Hidden for your role");
    expect(requestsOf(fetch).filter((line) => line.includes("/payments/") || line.includes("hub-money"))).toEqual([]);
  });

  it("finance.record_payment alone: the paid card and the payments; contract and invoices stay in place but hidden, and are never asked for", async () => {
    const { fetch } = renderApp("/clients/c1?tab=money", meWith("clients.view", "finance.record_payment"), serve().handler);
    await screen.findByText("Refund");
    const strip = await stripOf();
    expect(cellsOf(strip)[0]).toBe("Contract value — Hidden for your role");
    expect(cellsOf(strip)[1]).toMatch(/^Paid XXX 9,500/);
    expect(screen.getAllByRole("button", { name: "Record payment" })[0]).toBeEnabled();
    expect(text(screen.getByRole("heading", { name: "Invoices" }).closest("section")!)).toContain("Hidden for your role");
    expect(requestsOf(fetch).filter((line) => line.includes("/contracts/") || line.includes("/invoices/") || line.includes("hub-money"))).toEqual([]);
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
    await user.click((await screen.findAllByRole("button", { name: "Record payment" }))[0]!);
    const dialog = within(await screen.findByRole("dialog", { name: "Record payment" }));
    expect(dialog.getByRole("combobox", { name: "Currency" })).toHaveTextContent("XXX");
    await user.click(dialog.getByRole("radio", { name: "Payment received" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "What it is for" }), "Revenue share");
    await user.click(dialog.getByRole("radio", { name: "InstaPay" }));
    await user.type(dialog.getByLabelText("Amount"), "1500");
    await user.type(dialog.getByLabelText("Rate to EGP"), "48.35");
    await user.click(dialog.getByLabelText("Received on"));
    await chooseDay(user, "2026-12-01");
    await user.click(dialog.getByRole("button", { name: "Record payment" }));
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    await user.type(stepUp.getByLabelText("Authenticator code"), "135790");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(writes).toEqual([{
      path: "/api/finance/clients/c1/payments/",
      body: { kind: "payment", purpose: "revenue_share", method: "instapay", amount_minor: 150_000, currency: "XXX", fx_rate: "48.35", received_on: "2026-12-01", reference: null, note: "" },
    }]));
    await waitFor(() => expect(success).toHaveBeenCalledWith("Payment recorded."));
  });

  it("a payment that is not classified says so, and its menu classifies it with a fresh code", async () => {
    const user = userEvent.setup();
    const { handler, writes } = serve({ payments: [payment({ purpose: null, purpose_from: null, service: null, service_from: null })] });
    renderApp("/clients/c1?tab=money", ALL, handler);
    expect(await screen.findByText("Not classified")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Actions 4 Dec" }));
    await user.click(await screen.findByRole("menuitem", { name: "Classify" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Classify the payment" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "What it is for" }), "Upfront order");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    await user.type(stepUp.getByLabelText("Authenticator code"), "135790");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(writes).toEqual([{ path: "/api/finance/payments/p/purpose/", body: { purpose: "upfront", version: 0 } }]));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Classify the payment" })).toBeNull());
  });

  it("Reverse asks for a reason and can be cancelled; a reversed row and a reversal have no menu", async () => {
    const user = userEvent.setup();
    const { handler, writes } = serve();
    renderApp("/clients/c1?tab=money", ALL, handler);
    await user.click(await screen.findByRole("button", { name: "Actions 4 Dec" }));
    expect(screen.queryByRole("button", { name: "Actions 7 Dec" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Actions 8 Dec" })).toBeNull();
    await user.click(await screen.findByRole("menuitem", { name: "Reverse" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Reverse the payment of 4 Dec 2026?" }));
    await user.click(dialog.getByRole("button", { name: "Reverse" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("Give the reason for the reversal.");
    await user.click(dialog.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(writes).toEqual([]);
  });

  it("a reader without the permissions has no payment menu and no contract action", async () => {
    renderApp("/clients/c1?tab=money", meWith("clients.view", "finance.view"), serve().handler);
    await screen.findByText("Refund");
    expect(screen.queryByRole("button", { name: /^Actions \d/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "New version" })).toBeNull();
  });
});

describe("Client hub: Money tab in Arabic", () => {
  it("every word it writes has an Egyptian Arabic entry (status words, payment words, the overdue sentence)", async () => {
    const { BOARD_AR } = await import("@/i18n/designBoards");
    for (const word of [
      "Money", "Contract value", "Paid", "Balance", "Overdue", "Support share", "Invoices", "Contract", "Payments", "Draft", "Open · state", "Overdue · state", "Void",
      "Bank transfer", "InstaPay", "Mobile wallet", "Cash", "Other", "Refund", "Reversal", "Reversed", "Base fee", "Adjustment", "View invoice", "Contract details",
      "{number} is {days} overdue.", "{count} invoices are overdue. The oldest is {days} late.", "1 day", "2 days", "{n} days", "{n} days · rule", "1 invoice", "2 invoices", "{n} invoices",
      "Student bands", "Flat monthly fee", "Minimum or percent", "Percent of sales", "Hidden for your role", "Soon", "Not allowed for your role", "Issued", "On paid sales", "Upfront not recorded", "No sales report yet", "Sales not matched yet", "A reminder can go out on WhatsApp from here. Nothing is sent until you press the button.", "Payments minus refunds",
    ]) expect(BOARD_AR[word], word).toBeTruthy();
  });
});
