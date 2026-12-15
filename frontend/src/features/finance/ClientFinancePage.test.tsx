import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { apiError, chooseDay, chooseOption, meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { Contract, Invoice, Payment } from "./financeApi";

// Made-up client, invoices and payments, in the test currency XXX. Amounts are whole minor units.
const CLIENT = { id: "c1", name: "Demo Client A", slug: "demo-a" };
const CONTRACT: Contract = {
  id: "k1", client: CLIENT, number: "A-001", ends_on: null, end_reason: "", ended_at: null, version: 1, created_at: "2019-12-20T10:00:00Z",
  versions: [{
    id: "v1", version: 1, starts_on: "2020-01-01", ends_on: null, plan: "Standard", package: null, base_fee_minor: 150_000, currency: "XXX",
    billing_period: "month", payment_terms_days: null, signed_on: "2019-12-20", created_at: "2019-12-20T10:00:00Z", commission_terms: null,
  }],
};
const INVOICE = (patch: Partial<Invoice>): Invoice => ({
  id: "i", client: CLIENT, contract_version: "v1", period: "2026-10", period_start: "2026-10-01", period_end: "2026-10-31", number: null,
  status: "draft", currency: "XXX", exponent: 2, subtotal_minor: 150_000, total_minor: 150_000, commission: "none", commission_notes: [],
  report: null, newer_data: false, edited_at: null, built_at: "2026-11-03T04:00:00Z", issued_on: null, due_on: null,
  payment_terms_days: null, days_overdue: 0, snapshot_sha256: null, voided_at: null, void_reason: null, void_reason_code: null,
  version: 1, credit_notes: [],
  lines: [{ position: 1, kind: "base_fee", description: "Base fee, October 2026", amount_minor: 150_000, basis: null, adjustment: null }],
  ...patch,
});
const SNAPSHOT = JSON.stringify({
  schema: "edtech-invoice/1", number: "INV-2026-0007", issued_on: "2026-10-03", due_on: "2026-10-17", payment_terms_days: 14,
  client: { id: "c1", name: "Demo Client A (as issued)", slug: "demo-a" }, contract: { id: "k1", version_id: "v1", version: 1 },
  period: "2026-09", currency: "XXX", exponent: 2, subtotal_minor: 175_050, total_minor: 175_050,
  lines: [
    { kind: "base_fee", description: "Base fee, September 2026", amount_minor: 150_000, basis: null },
    { kind: "commission", description: "Commission, September 2026", amount_minor: 25_050, basis: null },
  ],
  report: null, salt: "made-up",
});
const DRAFT = INVOICE({ id: "i-draft", version: 3 });
const ISSUED = INVOICE({
  id: "i-issued", period: "2026-09", period_start: "2026-09-01", period_end: "2026-09-30", number: "INV-2026-0007", status: "issued",
  issued_on: "2026-10-03", due_on: "2026-12-17", payment_terms_days: 14, subtotal_minor: 175_050, total_minor: 175_050,
  commission: "shown", snapshot_sha256: "a".repeat(64), version: 2,
  lines: [
    { position: 1, kind: "base_fee", description: "Base fee, September 2026", amount_minor: 150_000, basis: null, adjustment: null },
    { position: 2, kind: "commission", description: "Commission, September 2026", amount_minor: 25_050, basis: {}, adjustment: null },
  ],
  credit_notes: [{ id: "cn1", number: "CN-2026-0001", issued_on: "2026-10-20", amount_minor: 5_000, currency: "XXX", reason: "Made-up goodwill.", snapshot_sha256: "b".repeat(64) }],
});
const OVERDUE = INVOICE({
  id: "i-overdue", period: "2026-08", number: "INV-2026-0005", status: "overdue", issued_on: "2026-09-03", due_on: "2026-09-17",
  payment_terms_days: 14, days_overdue: 84, snapshot_sha256: "c".repeat(64), version: 4,
});
const VOID = INVOICE({
  id: "i-void", period: "2026-07", number: "INV-2026-0003", status: "void", issued_on: "2026-08-03", due_on: "2026-08-17",
  void_reason_code: "wrong_amount", void_reason: "Made-up: typed the wrong fee.", snapshot_sha256: "d".repeat(64), version: 3,
});
/** As the API answers a reader without clients.business_metrics: the commission and the totals that reveal it are null. */
const HIDDEN = (invoice: Invoice): Invoice => ({
  ...invoice, commission: "hidden", subtotal_minor: null, total_minor: null, snapshot: null,
  lines: invoice.lines.map((line) => (line.kind === "commission" ? { ...line, amount_minor: null, basis: null } : line)),
  credit_notes: invoice.credit_notes.map((note) => ({ ...note, amount_minor: null })),
});
const PAYMENT = (patch: Partial<Payment>): Payment => ({
  id: "p", client: CLIENT, kind: "payment", method: "bank_transfer", amount_minor: 150_000, currency: "XXX", exponent: 2,
  received_on: "2026-11-20", reference: null, note: "", reverses: null, reversed_by: null, reason: "", duplicate_confirmed: false,
  duplicate_reason: null, recorded_by: "u9", recorded_at: "2026-11-20T10:00:00Z", ...patch,
});
const PAYMENTS = [
  PAYMENT({ id: "p-rev", kind: "reversal", received_on: "2026-11-25", reverses: "p-wrong", reason: "Made-up: entered for the wrong client." }),
  PAYMENT({ id: "p-dup", received_on: "2026-11-22", reference: "TRX 9AB", duplicate_confirmed: true, duplicate_reason: "separate_payment" }),
  PAYMENT({ id: "p-refund", kind: "refund", method: "instapay", amount_minor: 6_500, received_on: "2026-11-21", note: "Made-up refund note." }),
  PAYMENT({ id: "p-wrong", received_on: "2026-11-20", reversed_by: "p-rev", method: "cash" }),
  PAYMENT({ id: "p-first", received_on: "2026-11-01", reference: "TRX9ab" }),
];

interface Options {
  invoices?: Invoice[];
  payments?: Payment[];
  hide?: boolean;
  write?: (request: Request, url: URL, body: Record<string, unknown>) => Response | undefined;
  stepped?: boolean;
}

function serve({ invoices = [DRAFT, ISSUED, OVERDUE, VOID], payments = PAYMENTS, hide = false, write, stepped = false }: Options = {}) {
  const state = { invoices: invoices.map((row) => ({ ...row, snapshot: row.number ? SNAPSHOT : null })), stepUps: 0, writes: [] as { path: string; body: Record<string, unknown> }[] };
  let proven = stepped;
  const shown = (row: Invoice) => (hide && row.commission !== "none" ? HIDDEN(row) : row);
  const handler = async (request: Request, url: URL) => {
    if (url.pathname === "/api/auth/step-up/") {
      state.stepUps += 1;
      proven = true;
      return new Response(null, { status: 204 });
    }
    if (url.pathname === "/api/finance/contracts/") return Response.json({ results: [CONTRACT] });
    if (url.pathname === "/api/finance/invoices/" && request.method === "GET") {
      // the list carries no snapshot: only one invoice's answer does
      return Response.json({ results: state.invoices.map((row) => ({ ...shown(row), snapshot: undefined })), more: false });
    }
    const one = /^\/api\/finance\/invoices\/([\w-]+)\/$/.exec(url.pathname);
    if (one && request.method === "GET") {
      const row = state.invoices.find((invoice) => invoice.id === one[1]);
      return row ? Response.json(shown(row)) : undefined;
    }
    if (url.pathname === "/api/finance/clients/c1/payments/" && request.method === "GET") return Response.json({ results: payments, more: false });
    if (request.method === "POST" && url.pathname.startsWith("/api/finance/")) {
      const body = await request.json() as Record<string, unknown>;
      // an answer of `write` comes before the code is asked for, as the server's own checks do (version, duplicates)
      const early = write?.(request, url, body);
      if (early) return early;
      if (!proven) return apiError(403, "step_up_required", { purpose: url.pathname.includes("payments") ? "finance.payment" : "finance.invoice" });
      proven = false;
      state.writes.push({ path: url.pathname, body });
      return Response.json(url.pathname.includes("payments") ? PAYMENTS[0] : state.invoices[0], { status: 201 });
    }
    return undefined;
  };
  return { handler, state };
}

async function confirmStepUp(user: ReturnType<typeof userEvent.setup>, purpose: RegExp) {
  const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
  expect(stepUp.getByText(purpose)).toBeVisible();
  await user.type(stepUp.getByLabelText("Authenticator code"), "135790");
  await user.click(stepUp.getByRole("button", { name: "Confirm" }));
}

function tabNames() {
  return within(screen.getByRole("tablist", { name: "Finance sections" })).getAllByRole("tab").map((tab) => tab.textContent);
}

function rowsOf(name: string) {
  return within(screen.getByRole("table", { name })).getAllByRole("row").slice(1).map((row) => row.textContent);
}

async function openInvoice(user: ReturnType<typeof userEvent.setup>, number: string, title: RegExp) {
  const row = (await screen.findByRole("cell", { name: number })).closest("tr")!;
  await user.click(within(row).getByRole("button", { name: "View" }));
  return within(await screen.findByRole("dialog", { name: title }));
}

// every toast a test raised, kept for the last test: none carries an amount (design/finance.md §9.4)
const toasts: string[] = [];
let success = vi.spyOn(toast, "success");
beforeEach(() => {
  success = vi.spyOn(toast, "success");
});
afterEach(() => {
  toasts.push(...success.mock.calls.map(([text]) => String(text)));
});

describe("A client's finance page: the tabs", () => {
  it("shows Contract, Invoices and Payments to finance.view, keeps the tab in the address, and offers no write", async () => {
    const user = userEvent.setup();
    const { router, fetch } = renderApp("/finance/contracts/c1", meWith("finance.view"), serve().handler);
    expect(await screen.findByRole("heading", { name: "Demo Client A: finance" })).toBeVisible();
    expect(tabNames()).toEqual(["Contract", "Invoices", "Payments"]);
    expect(await screen.findByRole("table", { name: "Versions of contract A-001" })).toBeVisible();

    await user.click(screen.getByRole("tab", { name: "Invoices" }));
    expect(router.state.location.search).toBe("?tab=invoices");
    expect(await screen.findByRole("table", { name: "Invoices" })).toBeVisible();
    await user.click(screen.getByRole("tab", { name: "Payments" }));
    expect(router.state.location.search).toBe("?tab=payments");
    expect(await screen.findByRole("table", { name: "Payments" })).toBeVisible();
    expect(screen.queryByRole("button", { name: /Record payment/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Reverse" })).toBeNull();
    await user.click(screen.getByRole("tab", { name: "Contract" }));
    expect(router.state.location.search).toBe("");

    await user.click(screen.getByRole("tab", { name: "Invoices" }));
    const detail = await openInvoice(user, "INV-2026-0007", /^Invoice INV-2026-0007/);
    expect(detail.queryByRole("toolbar", { name: "Invoice actions" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.startsWith("POST"))).toEqual([]);
  });

  it("opens the tab the address names, and the first tab for an unknown one", async () => {
    renderApp("/finance/contracts/c1?tab=payments", meWith("finance.view"), serve().handler);
    expect(await screen.findByRole("table", { name: "Payments" })).toBeVisible();
    expect(screen.getByRole("tab", { name: "Payments" })).toHaveAttribute("aria-selected", "true");
  });

  it("an unknown tab in the address falls back to the Contract tab", async () => {
    renderApp("/finance/contracts/c1?tab=transactions", meWith("finance.view"), serve().handler);
    expect(await screen.findByRole("table", { name: "Versions of contract A-001" })).toBeVisible();
  });

  it("finance.record_payment alone reads and records payments, and nothing else", async () => {
    const { fetch } = renderApp("/finance/contracts/c1", meWith("finance.record_payment"), serve().handler);
    expect(await screen.findByRole("table", { name: "Payments" })).toBeVisible();
    expect(tabNames()).toEqual(["Payments"]);
    expect(screen.getByRole("button", { name: /Record payment/ })).toBeVisible();
    expect(screen.getAllByRole("button", { name: "Reverse" }).length).toBe(3); // not the reversal, not the reversed row
    expect(requestsOf(fetch).filter((line) => line.includes("/contracts/") || line.includes("/invoices/"))).toEqual([]);
  });

  it("finance.manage alone has no Payments tab (the API's payment readers are finance.view and the recorder)", async () => {
    const { fetch } = renderApp("/finance/contracts/c1", meWith("finance.manage"), serve().handler);
    expect(await screen.findByRole("table", { name: "Versions of contract A-001" })).toBeVisible();
    expect(tabNames()).toEqual(["Contract", "Invoices"]);
    expect(requestsOf(fetch).filter((line) => line.includes("/payments/"))).toEqual([]);
  });

  it("refuses the page without a finance permission, and reads nothing", async () => {
    const { fetch } = renderApp("/finance/contracts/c1?tab=invoices", meWith("clients.view", "clients.business_metrics"), serve().handler);
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/finance/"))).toEqual([]);
  });

  it("links back to the client's page for a client reader", async () => {
    renderApp("/finance/contracts/c1", meWith("finance.view", "clients.view"), serve().handler);
    expect(await screen.findByRole("link", { name: "Client page" })).toHaveAttribute("href", "/clients?client=c1");
  });
});

describe("A client's finance page: invoices", () => {
  it("lists each invoice with its number or Draft, month, dates, status, total and days overdue", async () => {
    renderApp("/finance/contracts/c1?tab=invoices", meWith("finance.view", "clients.business_metrics"), serve().handler);
    await screen.findByRole("table", { name: "Invoices" });
    expect(rowsOf("Invoices")).toEqual([
      "DraftOct 2026——DraftXXX 1,500.00—View",
      "INV-2026-0007Sep 20263 Oct 202617 Dec 2026IssuedXXX 1,750.50—View",
      "INV-2026-0005Aug 20263 Sep 202617 Sep 2026OverdueXXX 1,500.0084View",
      "INV-2026-0003Jul 20263 Aug 202617 Aug 2026VoidXXX 1,500.00—View",
    ]);
  });

  it("renders an issued invoice from its snapshot, with its credit notes; the invoice id is in the address", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/finance/contracts/c1?tab=invoices", meWith("finance.view", "clients.business_metrics"), serve().handler);
    const detail = await openInvoice(user, "INV-2026-0007", /^Invoice INV-2026-0007, Sep 2026/);
    expect(router.state.location.search).toBe("?tab=invoices&invoice=i-issued");
    const issued = within(await detail.findByRole("table", { name: "Issued lines" }));
    expect(issued.getAllByRole("row").slice(1).map((row) => row.textContent)).toEqual([
      "Base feeBase fee, September 2026XXX 1,500.00", "CommissionCommission, September 2026XXX 250.50", "TotalXXX 1,750.50",
    ]);
    expect(detail.getByText("Demo Client A (as issued)")).toBeVisible(); // the snapshot's name, not the live client's
    expect(detail.getByText(/^SHA-256 aaaaaaaaaaaa…/)).toBeVisible();
    expect(within(detail.getByRole("table", { name: "Credit notes" })).getAllByRole("row")[1]).toHaveTextContent("CN-2026-000120 Oct 2026XXX 50.00Made-up goodwill.");
    await user.keyboard("{Escape}");
    await waitFor(() => expect(router.state.location.search).toBe("?tab=invoices"));
  });

  it("opens an invoice from the address, and shows a void one's reason", async () => {
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-void", meWith("finance.manage", "finance.view"), serve().handler);
    const detail = within(await screen.findByRole("dialog", { name: /^Invoice INV-2026-0003/ }));
    expect(await detail.findByText("Wrong amount: Made-up: typed the wrong fee.")).toBeVisible();
    expect(detail.queryByRole("button", { name: "Void" })).toBeNull(); // void already: no action
    expect(detail.queryByRole("button", { name: "Credit note" })).toBeNull();
  });

  it("without clients.business_metrics: the commission and the totals it reveals are hidden, never computed", async () => {
    const user = userEvent.setup();
    renderApp("/finance/contracts/c1?tab=invoices", meWith("finance.view", "finance.manage"), serve({ hide: true }).handler);
    await screen.findByRole("table", { name: "Invoices" });
    const row = screen.getByRole("cell", { name: "INV-2026-0007" }).closest("tr")!;
    expect(row).toHaveTextContent("Hidden: commission");
    expect(row).not.toHaveTextContent("1,500.00"); // the base fee is not offered as if it were the total
    const detail = await openInvoice(user, "INV-2026-0007", /^Invoice INV-2026-0007/);
    const lines = within(await detail.findByRole("table", { name: "Lines" }));
    expect(lines.getAllByRole("row").slice(1).map((line) => line.textContent)).toEqual([
      "Base feeBase fee, September 2026XXX 1,500.00", "CommissionCommission, September 2026Hidden", "TotalHidden: commission",
    ]);
    expect(detail.getByText(/^Commission: hidden\./)).toBeVisible();
    expect(detail.queryByRole("table", { name: "Issued lines" })).toBeNull();
    expect(within(detail.getByRole("table", { name: "Credit notes" })).getAllByRole("row")[1]).toHaveTextContent("Hidden: commission");
    // the server refuses issue and credit without the business numbers: not offered; void stays (no total involved)
    expect(detail.queryByRole("button", { name: "Credit note" })).toBeNull();
    expect(detail.queryByRole("button", { name: "Void" })).toBeNull(); // it has a credit note
  });

  it("issues a draft after a fresh code, naming the version it was shown", async () => {
    const user = userEvent.setup();
    const { handler, state } = serve();
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-draft", meWith("finance.view", "finance.manage", "clients.business_metrics"), handler);
    const detail = within(await screen.findByRole("dialog", { name: /^Invoice Draft, Oct 2026/ }));
    expect(within(await detail.findByRole("table", { name: "Lines" })).getAllByRole("row")).toHaveLength(3);
    expect(detail.queryByRole("button", { name: "Void" })).toBeNull();
    await user.click(detail.getByRole("button", { name: "Issue" }));
    const confirm = within(await screen.findByRole("dialog", { name: "Issue the Oct 2026 invoice?" }));
    await user.click(confirm.getByRole("button", { name: "Issue invoice" }));
    await confirmStepUp(user, /Issue, void or adjust an invoice/);
    await waitFor(() => expect(state.writes).toEqual([{ path: "/api/finance/invoices/i-draft/issue/", body: { version: 3 } }]));
    await waitFor(() => expect(success).toHaveBeenCalledWith("Invoice issued."));
  });

  it("a draft whose commission is hidden is not offered Issue, only an adjustment", async () => {
    const commissioned = INVOICE({ id: "i-draft", commission: "shown", lines: [...DRAFT.lines, { position: 2, kind: "commission", description: "Commission", amount_minor: 1, basis: {}, adjustment: null }] });
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-draft", meWith("finance.view", "finance.manage"), serve({ invoices: [commissioned], hide: true }).handler);
    const detail = within(await screen.findByRole("dialog", { name: /^Invoice Draft/ }));
    expect(await detail.findByRole("button", { name: "Adjustment" })).toBeVisible();
    expect(detail.queryByRole("button", { name: "Issue" })).toBeNull();
  });

  it("someone else's change meanwhile: the refusal in words, the invoice reloaded, and the next try names its new version", async () => {
    const user = userEvent.setup();
    let calls = 0;
    const { handler, state } = serve({
      stepped: true,
      write: () => {
        calls += 1;
        if (calls === 1) {
          state.invoices = state.invoices.map((row) => (row.id === "i-draft" ? { ...row, version: 4 } : row));
          return apiError(409, "stale_version", { version: 4 });
        }
        return undefined;
      },
    });
    const { fetch } = renderApp("/finance/contracts/c1?tab=invoices&invoice=i-draft", meWith("finance.view", "finance.manage", "clients.business_metrics"), handler);
    const detail = within(await screen.findByRole("dialog", { name: /^Invoice Draft/ }));
    await user.click(await detail.findByRole("button", { name: "Issue" }));
    const confirm = within(await screen.findByRole("dialog", { name: "Issue the Oct 2026 invoice?" }));
    await user.click(confirm.getByRole("button", { name: "Issue invoice" }));
    expect(await confirm.findByText(/Someone else changed this invoice meanwhile/)).toBeVisible();
    await waitFor(() => expect(requestsOf(fetch).filter((line) => line === "GET /api/finance/invoices/i-draft/").length).toBeGreaterThan(1));
    await act(async () => {
      await Promise.all(fetch.mock.results.map((result) => result.value));
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    await user.click(confirm.getByRole("button", { name: "Issue invoice" }));
    await waitFor(() => expect(state.writes.map((write) => write.body)).toEqual([{ version: 4 }]));
  });

  it("voids an issued invoice with a reason code and words, after a fresh code", async () => {
    const user = userEvent.setup();
    const { handler, state } = serve();
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-overdue", meWith("finance.view", "finance.manage", "clients.business_metrics"), handler);
    const detail = within(await screen.findByRole("dialog", { name: /^Invoice INV-2026-0005/ }));
    await user.click(await detail.findByRole("button", { name: "Void" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Void invoice INV-2026-0005?" }));
    await user.click(dialog.getByRole("button", { name: "Void invoice" }));
    expect(dialog.getByText("Choose why the invoice is void.")).toBeVisible();
    expect(dialog.getByText("Give the reason.")).toBeVisible();
    expect(state.writes).toEqual([]);
    await chooseOption(user, dialog.getByRole("combobox", { name: "Why" }), "Wrong client");
    await user.type(dialog.getByLabelText("Reason, in words"), "Made-up: billed to the wrong client.");
    await user.click(dialog.getByRole("button", { name: "Void invoice" }));
    await confirmStepUp(user, /Issue, void or adjust an invoice/);
    await waitFor(() => expect(state.writes).toEqual([{
      path: "/api/finance/invoices/i-overdue/void/", body: { version: 4, reason_code: "wrong_client", reason: "Made-up: billed to the wrong client." },
    }]));
  });

  it("issues a credit note in whole minor units, and says the server's refusal in words", async () => {
    const user = userEvent.setup();
    let refuse = true;
    const { handler, state } = serve({
      stepped: true,
      write: () => {
        if (refuse) {
          refuse = false;
          return apiError(409, "credit_exceeds_total");
        }
        return undefined;
      },
    });
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-issued", meWith("finance.view", "finance.manage", "clients.business_metrics"), handler);
    const detail = within(await screen.findByRole("dialog", { name: /^Invoice INV-2026-0007/ }));
    expect(detail.queryByRole("button", { name: "Void" })).toBeNull(); // a credit note exists: credit the rest instead
    await user.click(await detail.findByRole("button", { name: "Credit note" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Credit note on invoice INV-2026-0007" }));
    await user.type(dialog.getByLabelText("Amount (XXX)"), "12.345");
    await user.type(dialog.getByLabelText("Reason"), "Made-up: a day of downtime.");
    await user.click(dialog.getByRole("button", { name: "Issue credit note" }));
    expect(dialog.getByText("XXX has 2 decimal places at most.")).toBeVisible();
    await user.clear(dialog.getByLabelText("Amount (XXX)"));
    await user.type(dialog.getByLabelText("Amount (XXX)"), "1,200.5");
    await user.click(dialog.getByRole("button", { name: "Issue credit note" }));
    expect(await dialog.findByText("The credit notes would add up to more than the invoice's total.")).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Issue credit note" }));
    await waitFor(() => expect(state.writes).toEqual([{
      path: "/api/finance/invoices/i-issued/credit-notes/", body: { version: 2, amount_minor: 120_050, reason: "Made-up: a day of downtime." },
    }]));
    await waitFor(() => expect(success).toHaveBeenCalledWith("Credit note issued."));
  });

  it("adds an adjustment that takes an amount off a draft, as a negative whole number", async () => {
    const user = userEvent.setup();
    const { handler, state } = serve({ stepped: true });
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-draft", meWith("finance.view", "finance.manage"), handler);
    const detail = within(await screen.findByRole("dialog", { name: /^Invoice Draft/ }));
    await user.click(await detail.findByRole("button", { name: "Adjustment" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Adjust the Oct 2026 draft" }));
    await user.click(dialog.getByRole("button", { name: "Add adjustment" }));
    expect(dialog.getByText("Choose whether it adds to or takes off the invoice.")).toBeVisible();
    await chooseOption(user, dialog.getByRole("combobox", { name: "Direction" }), "Takes off the invoice");
    await user.type(dialog.getByLabelText("Amount (XXX)"), "100");
    await user.type(dialog.getByLabelText("Reason"), "Made-up: corrected report.");
    await user.click(dialog.getByRole("button", { name: "Add adjustment" }));
    await waitFor(() => expect(state.writes).toEqual([{
      path: "/api/finance/invoices/i-draft/adjustments/", body: { version: 3, amount_minor: -10_000, reason: "Made-up: corrected report." },
    }]));
  });
});

describe("A client's finance page: payments", () => {
  it("lists payments, refunds and reversals with the duplicate mark and the reversal links", async () => {
    renderApp("/finance/contracts/c1?tab=payments", meWith("finance.view"), serve().handler);
    await screen.findByRole("table", { name: "Payments" });
    expect(rowsOf("Payments")).toEqual([
      "25 Nov 2026ReversalBank transfer—XXX 1,500.00Reverses the payment of 20 Nov 2026Reason: Made-up: entered for the wrong client.",
      "22 Nov 2026PaymentBank transferTRX 9ABXXX 1,500.00Duplicate confirmedIt is a separate payment",
      "21 Nov 2026RefundInstaPay—XXX 65.00Made-up refund note.",
      "20 Nov 2026PaymentCash—XXX 1,500.00Reversedby the reversal of 25 Nov 2026",
      "1 Nov 2026PaymentBank transferTRX9abXXX 1,500.00",
    ]);
    expect(screen.getByRole("link", { name: "Reverses the payment of 20 Nov 2026" })).toHaveAttribute("href", "#payment-p-wrong");
    expect(screen.getByRole("link", { name: "by the reversal of 25 Nov 2026" })).toHaveAttribute("href", "#payment-p-rev");
  });

  it("records a payment in whole minor units after a fresh code", async () => {
    const user = userEvent.setup();
    const { handler, state } = serve();
    renderApp("/finance/contracts/c1?tab=payments", meWith("finance.view", "finance.record_payment"), handler);
    await user.click(await screen.findByRole("button", { name: /Record payment/ }));
    const dialog = within(await screen.findByRole("dialog", { name: "Record payment" }));
    expect(dialog.getByLabelText("Currency")).toHaveValue("XXX"); // the contract's currency, a starting point only
    await user.click(dialog.getByRole("button", { name: "Record" }));
    expect(dialog.getByText("Choose a payment or a refund.")).toBeVisible();
    expect(dialog.getByText("Choose how the money came.")).toBeVisible();
    expect(dialog.getByText("Choose the day the money was received.")).toBeVisible();
    await chooseOption(user, dialog.getByRole("combobox", { name: "Kind" }), "Payment received");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Method" }), "InstaPay");
    await user.type(dialog.getByLabelText("Amount"), "1,500.5");
    await user.click(dialog.getByLabelText("Received on"));
    await chooseDay(user, "2026-12-01");
    await user.type(dialog.getByLabelText("Reference"), "  TRX-77  ");
    await user.click(dialog.getByRole("button", { name: "Record" }));
    await confirmStepUp(user, /Record a client's payment or refund, or reverse one/);
    await waitFor(() => expect(state.writes).toEqual([{
      path: "/api/finance/clients/c1/payments/",
      body: { kind: "payment", method: "instapay", amount_minor: 150_050, currency: "XXX", received_on: "2026-12-01", reference: "TRX-77", note: "" },
    }]));
    await waitFor(() => expect(success).toHaveBeenCalledWith("Payment recorded."));
    expect(screen.queryByRole("dialog", { name: "Record payment" })).toBeNull();
  });

  it("a possible duplicate: shows the server's warning, asks for a reason, and records it with a new code", async () => {
    const user = userEvent.setup();
    const { handler, state } = serve({
      write: (_request, _url, body) => (body.confirm_duplicate ? undefined : apiError(409, "duplicate_reference", {
        message: "Another payment with the same reference was received on 2026-11-01: confirm this is a separate one, with a reason.",
        payments: ["p-first", "p-dup"],
      })),
    });
    renderApp("/finance/contracts/c1?tab=payments", meWith("finance.view", "finance.record_payment"), handler);
    await user.click(await screen.findByRole("button", { name: /Record payment/ }));
    const dialog = within(await screen.findByRole("dialog", { name: "Record payment" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Kind" }), "Payment received");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Method" }), "Bank transfer");
    await user.type(dialog.getByLabelText("Amount"), "1500");
    await user.click(dialog.getByLabelText("Received on"));
    await chooseDay(user, "2026-12-01");
    await user.type(dialog.getByLabelText("Reference"), "trx 9ab");
    await user.click(dialog.getByRole("button", { name: "Record" }));

    const warning = within(await dialog.findByRole("alert", { name: "Possible duplicate" }));
    // the 409 gives the first match's day (written as the panel writes days) and the matching rows' ids, nothing more
    expect(warning.getByText("Another payment with the same reference was received on 1 Nov 2026: confirm this is a separate one, with a reason.")).toBeVisible();
    expect(warning.getByText(/^2 earlier rows match\./)).toBeVisible();
    expect(state.stepUps).toBe(0); // the warning comes before any code is asked for
    expect(state.writes).toEqual([]);

    await user.click(dialog.getByRole("button", { name: "Record anyway" }));
    expect(dialog.getByText("Choose why this is not a duplicate.")).toBeVisible();
    await chooseOption(user, warning.getByRole("combobox", { name: "Why it is not a duplicate" }), "Other (explain in the note)");
    await user.click(dialog.getByRole("button", { name: "Record anyway" }));
    expect(dialog.getByText("Explain the reason in the note.")).toBeVisible();
    await user.type(dialog.getByLabelText("Note"), "Made-up: the bank reused the reference.");
    await user.click(dialog.getByRole("button", { name: "Record anyway" }));
    await confirmStepUp(user, /Record a client's payment or refund/);
    await waitFor(() => expect(state.writes).toEqual([{
      path: "/api/finance/clients/c1/payments/",
      body: {
        kind: "payment", method: "bank_transfer", amount_minor: 150_000, currency: "XXX", received_on: "2026-12-01", reference: "trx 9ab",
        note: "Made-up: the bank reused the reference.", confirm_duplicate: true, duplicate_reason: "other",
      },
    }]));
    expect(state.stepUps).toBe(1);
  });

  it("changing the money's details after the warning takes it away: a confirmation never covers other values", async () => {
    const user = userEvent.setup();
    const { handler } = serve({ write: () => apiError(409, "possible_duplicate", { payments: ["p-first"] }) });
    renderApp("/finance/contracts/c1?tab=payments", meWith("finance.record_payment"), handler);
    await user.click(await screen.findByRole("button", { name: /Record payment/ }));
    const dialog = within(await screen.findByRole("dialog", { name: "Record payment" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Kind" }), "Payment received");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Method" }), "Cash");
    await user.type(dialog.getByLabelText("Amount"), "1500");
    await user.click(dialog.getByLabelText("Received on"));
    await chooseDay(user, "2026-12-01");
    await user.click(dialog.getByRole("button", { name: "Record" }));
    expect(await dialog.findByRole("alert", { name: "Possible duplicate" })).toBeVisible();
    expect(dialog.getByText(/^1 earlier row matches\./)).toBeVisible();
    await user.type(dialog.getByLabelText("Amount"), "0");
    expect(dialog.queryByRole("alert", { name: "Possible duplicate" })).toBeNull();
    expect(dialog.getByRole("button", { name: "Record" })).toBeVisible();
  });

  it("a double click records once: the button is off while the request runs", async () => {
    const user = userEvent.setup();
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => { release = resolve; });
    const { handler, state } = serve({ stepped: true });
    const slow = async (request: Request, url: URL) => {
      if (request.method === "POST") await gate;
      return handler(request, url);
    };
    const { fetch } = renderApp("/finance/contracts/c1?tab=payments", meWith("finance.record_payment"), slow);
    await user.click(await screen.findByRole("button", { name: /Record payment/ }));
    const dialog = within(await screen.findByRole("dialog", { name: "Record payment" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Kind" }), "Refund paid out");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Method" }), "Cash");
    await user.type(dialog.getByLabelText("Amount"), "65");
    await user.click(dialog.getByLabelText("Received on"));
    await chooseDay(user, "2026-12-01");
    await user.dblClick(dialog.getByRole("button", { name: "Record" }));
    expect(dialog.getByRole("button", { name: "Record" })).toBeDisabled();
    release();
    await waitFor(() => expect(success).toHaveBeenCalledWith("Refund recorded."));
    expect(requestsOf(fetch).filter((line) => line.startsWith("POST"))).toHaveLength(1);
    expect(state.writes).toHaveLength(1);
  });

  it("reverses a payment with a reason after a fresh code, and says a refusal in words", async () => {
    const user = userEvent.setup();
    let refuse = true;
    const { handler, state } = serve({
      write: () => {
        if (refuse) {
          refuse = false;
          return apiError(409, "already_reversed");
        }
        return undefined;
      },
    });
    const { fetch } = renderApp("/finance/contracts/c1?tab=payments", meWith("finance.view", "finance.record_payment"), handler);
    const row = (await screen.findByRole("cell", { name: "TRX9ab" })).closest("tr")!;
    await user.click(within(row).getByRole("button", { name: "Reverse" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Reverse the payment of 1 Nov 2026?" }));
    await user.click(dialog.getByRole("button", { name: "Reverse" }));
    expect(dialog.getByText("Give the reason for the reversal.")).toBeVisible();
    await user.type(dialog.getByLabelText("Reason"), "Made-up: recorded on the wrong client.");
    await user.click(dialog.getByRole("button", { name: "Reverse" }));
    expect(await dialog.findByText("This payment has already been reversed. The list has been reloaded.")).toBeVisible();
    await waitFor(() => expect(requestsOf(fetch).filter((line) => line === "GET /api/finance/clients/c1/payments/").length).toBe(2));
    await user.click(dialog.getByRole("button", { name: "Reverse" }));
    await confirmStepUp(user, /Record a client's payment or refund, or reverse one/);
    await waitFor(() => expect(state.writes).toEqual([{ path: "/api/finance/payments/p-first/reverse/", body: { reason: "Made-up: recorded on the wrong client." } }]));
    await waitFor(() => expect(success).toHaveBeenCalledWith("Payment reversed."));
  });

  it("never puts an amount in a toast", () => {
    expect(toasts.length).toBeGreaterThanOrEqual(5);
    expect(toasts.filter((text) => /\d/.test(text))).toEqual([]);
  });
});

describe("A client's finance page: on a phone", () => {
  /** A window narrower than md: the media query for it matches. */
  function phone() {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query === "(max-width: 767px)", media: query, addEventListener() {}, removeEventListener() {} }));
  }
  afterEach(() => vi.unstubAllGlobals());
  const heads = (name: string) => within(screen.getByRole("table", { name })).getAllByRole("columnheader").map((cell) => cell.textContent?.trim());

  it("puts the invoices' Total second, so it shows without scrolling; a desktop keeps the order", async () => {
    phone();
    renderApp("/finance/contracts/c1?tab=invoices", meWith("finance.view", "clients.business_metrics"), serve().handler);
    await screen.findByRole("table", { name: "Invoices" });
    expect(heads("Invoices")).toEqual(["Number", "Total", "Month", "Issued on", "Due on", "Status", "Days overdue", "Open"]);
    expect(rowsOf("Invoices")[1]).toBe("INV-2026-0007XXX 1,750.50Sep 20263 Oct 202617 Dec 2026Issued—View");
  });

  it("puts the payments' Amount second", async () => {
    phone();
    renderApp("/finance/contracts/c1?tab=payments", meWith("finance.view"), serve().handler);
    await screen.findByRole("table", { name: "Payments" });
    expect(heads("Payments")).toEqual(["Received on", "Amount", "Kind", "Method", "Reference", "Details"]);
    expect(rowsOf("Payments")[4]).toBe("1 Nov 2026XXX 1,500.00PaymentBank transferTRX9ab");
  });

  it("keeps the desktop order of both tables", async () => {
    const user = userEvent.setup();
    renderApp("/finance/contracts/c1?tab=invoices", meWith("finance.view", "clients.business_metrics"), serve().handler);
    await screen.findByRole("table", { name: "Invoices" });
    expect(heads("Invoices")).toEqual(["Number", "Month", "Issued on", "Due on", "Status", "Total", "Days overdue", "Open"]);
    await user.click(screen.getByRole("tab", { name: "Payments" }));
    await screen.findByRole("table", { name: "Payments" });
    expect(heads("Payments")).toEqual(["Received on", "Kind", "Method", "Reference", "Amount", "Details"]);
  });
});
