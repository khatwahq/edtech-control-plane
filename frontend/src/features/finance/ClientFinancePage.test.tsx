import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { apiError, chooseDay, chooseOption, meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { ClientDetail } from "@/features/fleet/fleetApi";

import type { Contract, Invoice, InvoiceSend, Payment, Recipient } from "./financeApi";

// Made-up client, invoices and payments, in the test currency XXX. Amounts are whole minor units.
const CLIENT = { id: "c1", name: "Demo Client A", slug: "demo-a" };
const CONTRACT: Contract = {
  id: "k1", client: CLIENT, number: "A-001", ends_on: null, end_reason: "", ended_at: null, version: 1, created_at: "2019-12-20T10:00:00Z", commission: "shown",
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
  id: "p", client: CLIENT, kind: "payment", purpose: "upfront", purpose_from: "row", purpose_version: 0, service: "lms", service_from: "purpose", service_version: 0,
  method: "bank_transfer", amount_minor: 150_000, currency: "XXX", exponent: 2,
  received_on: "2026-11-20", reference: null, note: "", reverses: null, reversed_by: null, reason: "", duplicate_confirmed: false,
  duplicate_reason: null, recorded_by: "u9", recorded_at: "2026-11-20T10:00:00Z", ...patch,
});
const PAYMENTS = [
  PAYMENT({ id: "p-rev", kind: "reversal", received_on: "2026-11-25", reverses: "p-wrong", reason: "Made-up: entered for the wrong client." }),
  PAYMENT({ id: "p-dup", purpose: null, purpose_from: null, service: null, service_from: null, received_on: "2026-11-22", reference: "TRX 9AB", duplicate_confirmed: true, duplicate_reason: "separate_payment" }),
  PAYMENT({ id: "p-refund", kind: "refund", method: "instapay", amount_minor: 6_500, received_on: "2026-11-21", note: "Made-up refund note." }),
  PAYMENT({ id: "p-wrong", received_on: "2026-11-20", reversed_by: "p-rev", method: "cash" }),
  PAYMENT({ id: "p-first", received_on: "2026-11-01", reference: "TRX9ab" }),
];

/** The client's contacts with an email, masked as the API sends them (made-up names; never a real address). */
const RECIPIENTS: Recipient[] = [
  { id: "ct1", name: "Made-up Billing Person", role_label: "Accounts", email: "m•••@•••" },
  { id: "ct2", name: "Made-up Owner", role_label: "", email: "o•••@•••" },
];

/** The client page's own read: a client reader is sent from the old address to that page's Money tab. */
const DETAIL: ClientDetail = {
  ...CLIENT, kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: null, contract_end: null, notes: "", domain: "", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z", contacts: [],
};

interface Options {
  invoices?: Invoice[];
  payments?: Payment[];
  hide?: boolean;
  write?: (request: Request, url: URL, body: Record<string, unknown>) => Response | undefined;
  stepped?: boolean;
  /** The Send dialog's contacts, or a refusal of the client's contacts (403 contacts_hidden). */
  recipients?: Recipient[] | "hidden";
  /** What the mail server does with a send (PR F9): the answer is a 201 record either way. */
  outcome?: "sent" | "failed";
}

const FAILED_TEXT = "The mail server refused the email or could not be reached: nothing was sent. Try again later.";

function serve({
  invoices = [DRAFT, ISSUED, OVERDUE, VOID], payments = PAYMENTS, hide = false, write, stepped = false, recipients = RECIPIENTS, outcome = "sent",
}: Options = {}) {
  const state = { invoices: invoices.map((row) => ({ ...row, snapshot: row.number ? SNAPSHOT : null })), stepUps: 0, writes: [] as { path: string; body: Record<string, unknown> }[] };
  let proven = stepped;
  const shown = (row: Invoice) => (hide && row.commission !== "none" ? HIDDEN(row) : row);
  const handler = async (request: Request, url: URL) => {
    if (url.pathname === "/api/auth/step-up/") {
      state.stepUps += 1;
      proven = true;
      return new Response(null, { status: 204 });
    }
    if (url.pathname === "/api/clients/c1/") return Response.json(DETAIL);
    if (url.pathname === "/api/finance/contracts/") return Response.json({ results: [CONTRACT] });
    if (url.pathname === "/api/finance/invoices/" && request.method === "GET") {
      // the list carries no snapshot: only one invoice's answer does
      return Response.json({ results: state.invoices.map((row) => ({ ...shown(row), snapshot: undefined })), more: false });
    }
    const listed = /^\/api\/finance\/invoices\/([\w-]+)\/recipients\/$/.exec(url.pathname);
    if (listed && request.method === "GET") {
      return recipients === "hidden" ? apiError(403, "contacts_hidden") : Response.json({ results: recipients });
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
      const purpose = url.pathname.includes("payments") ? "finance.payment" : url.pathname.endsWith("/send/") ? "finance.send" : "finance.invoice";
      if (!proven) return apiError(403, "step_up_required", { purpose });
      proven = false;
      state.writes.push({ path: url.pathname, body });
      const sent = /^\/api\/finance\/invoices\/([\w-]+)\/send\/$/.exec(url.pathname);
      if (sent) {
        const record: InvoiceSend = {
          id: `s${state.writes.length}`, credit_note: (body.credit_note as string | null) ?? null, contact: body.contact as string,
          sent_by: "Made-up Sender", sent_at: "2026-12-14T09:30:00Z", outcome, message: outcome === "failed" ? FAILED_TEXT : null,
        };
        state.invoices = state.invoices.map((row) => (row.id === sent[1] ? { ...row, sends: [record, ...(row.sends ?? [])] } : row));
        return Response.json(record, { status: 201 });
      }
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
  it("shows Contract, Plan, Transactions, Invoices and Payments to finance.view, keeps the tab in the address, and offers no write", async () => {
    const user = userEvent.setup();
    const { router, fetch } = renderApp("/finance/contracts/c1", meWith("finance.view"), serve().handler);
    expect(await screen.findByRole("heading", { name: "Demo Client A: finance" })).toBeVisible();
    expect(tabNames()).toEqual(["Contract", "Plan", "Transactions", "Invoices", "Payments"]);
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
    renderApp("/finance/contracts/c1?tab=ledger", meWith("finance.view"), serve().handler);
    expect(await screen.findByRole("table", { name: "Versions of contract A-001" })).toBeVisible();
  });

  it("finance.record_payment alone reads and records payments, and nothing else", async () => {
    const { fetch } = renderApp("/finance/contracts/c1?tab=payments", meWith("finance.record_payment"), serve().handler);
    expect(await screen.findByRole("table", { name: "Payments" })).toBeVisible();
    expect(tabNames()).toEqual(["Transactions", "Payments"]);
    expect(screen.getByRole("button", { name: /Record payment/ })).toBeVisible();
    expect(screen.getAllByRole("button", { name: "Reverse" }).length).toBe(3); // not the reversal, not the reversed row
    expect(requestsOf(fetch).filter((line) => line.includes("/contracts/") || line.includes("/invoices/"))).toEqual([]);
  });

  it("finance.manage alone has no Payments tab (the API's payment readers are finance.view and the recorder)", async () => {
    const { fetch } = renderApp("/finance/contracts/c1", meWith("finance.manage"), serve().handler);
    expect(await screen.findByRole("table", { name: "Versions of contract A-001" })).toBeVisible();
    expect(tabNames()).toEqual(["Contract", "Plan", "Transactions", "Invoices"]);
    expect(requestsOf(fetch).filter((line) => line.includes("/payments/"))).toEqual([]);
  });

  it("refuses the page without a finance permission, and reads nothing", async () => {
    const { fetch } = renderApp("/finance/contracts/c1?tab=invoices", meWith("clients.view", "clients.business_metrics"), serve().handler);
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/finance/"))).toEqual([]);
  });

  it.each([
    ["", "?tab=money"],
    ["?tab=payments", "?tab=money"],
    ["?tab=invoices&invoice=i-issued", "?tab=money&invoice=i-issued"],
  ])("sends a client reader from %s to the client's Money tab", async (from, to) => {
    const { router } = renderApp(`/finance/contracts/c1${from}`, meWith("finance.view", "clients.view"), serve().handler);
    await waitFor(() => expect(router.state.location.pathname).toBe("/clients/c1"));
    expect(router.state.location.search).toBe(to);
    if (from.includes("invoice=")) expect(await screen.findByRole("dialog", { name: /^Invoice INV-2026-0007/ })).toBeVisible();
  });

  it("sends someone who records payments and reads clients to the Money tab, with the payments and no invoice read", async () => {
    const { fetch, router } = renderApp("/finance/contracts/c1?tab=payments", meWith("finance.record_payment", "clients.view"), serve().handler);
    await waitFor(() => expect(router.state.location.pathname + router.state.location.search).toBe("/clients/c1?tab=money"));
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/finance/clients/c1/payments/"));
    expect(requestsOf(fetch).filter((line) => line.includes("/finance/invoices/"))).toEqual([]);
  });

  it("links back to the client's page for a client reader", async () => {
    renderApp("/finance/contracts/c1?tab=contract", meWith("finance.view", "clients.view"), serve().handler);
    expect(await screen.findByRole("link", { name: "Client page" })).toHaveAttribute("href", "/clients/c1");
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

  it("an out-of-date draft is not issued: the dialog says so, rebuilds it, and Issue comes back on the new draft", async () => {
    const user = userEvent.setup();
    const { handler, state } = serve({
      stepped: true,
      write: (_request, url) => {
        if (url.pathname.endsWith("/issue/")) {
          state.invoices = state.invoices.map((row) => (row.id === "i-draft" ? { ...row, version: 4, newer_data: true } : row));
          return apiError(409, "stale_draft");
        }
        state.invoices = state.invoices.map((row) => (row.id === "i-draft" ? { ...row, version: 5, newer_data: false } : row));
        return undefined;
      },
    });
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-draft", meWith("finance.view", "finance.manage", "clients.business_metrics"), handler);
    const detail = within(await screen.findByRole("dialog", { name: /^Invoice Draft/ }));
    await user.click(await detail.findByRole("button", { name: "Issue" }));
    await user.click(within(await screen.findByRole("dialog", { name: "Issue the Oct 2026 invoice?" })).getByRole("button", { name: "Issue invoice" }));
    const again = within(await screen.findByRole("dialog", { name: "Rebuild the Oct 2026 draft?" }));
    expect(again.getByText(/^This draft is out of date/)).toBeVisible();
    expect(again.queryByRole("button", { name: "Issue invoice" })).toBeNull();
    await waitFor(() => expect(screen.getByText("Newer data available")).toBeInTheDocument()); // the reloaded draft, version 4
    await user.click(again.getByRole("button", { name: "Rebuild draft" }));
    await waitFor(() => expect(state.writes).toEqual([{ path: "/api/finance/invoices/i-draft/rebuild/", body: { version: 4 } }]));
    await waitFor(() => expect(success).toHaveBeenCalledWith("Draft rebuilt. Look at it again before you issue it."));
    expect(await screen.findByRole("button", { name: "Issue" })).toBeVisible();
  });

  it("a draft without its revenue share is issued only after that is confirmed, naming the reason", async () => {
    const user = userEvent.setup();
    const missing = INVOICE({ id: "i-draft", version: 3, commission_notes: [{ code: "not_reconciled", text: "the sales events do not match" }] });
    const { handler, state } = serve({ stepped: true, invoices: [missing] });
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-draft", meWith("finance.view", "finance.manage", "clients.business_metrics"), handler);
    const detail = within(await screen.findByRole("dialog", { name: /^Invoice Draft/ }));
    await user.click(await detail.findByRole("button", { name: "Issue" }));
    const confirm = within(await screen.findByRole("dialog", { name: "Issue the Oct 2026 invoice?" }));
    await user.click(confirm.getByRole("button", { name: "Issue invoice" }));
    expect(confirm.getByText("Confirm it, or wait until the revenue share can be counted.")).toBeVisible();
    expect(state.writes).toEqual([]);
    await user.click(confirm.getByRole("checkbox", { name: /will not be billed on this invoice/ }));
    await user.click(confirm.getByRole("button", { name: "Issue invoice" }));
    await waitFor(() => expect(state.writes).toEqual([{ path: "/api/finance/invoices/i-draft/issue/", body: { version: 3, confirm_missing_commission: ["not_reconciled"] } }]));
  });

  it("a missing revenue share the page did not know of yet: the refusal asks for the confirmation", async () => {
    const user = userEvent.setup();
    const { handler, state } = serve({ stepped: true, write: (_request, _url, body) => (body.confirm_missing_commission ? undefined : apiError(409, "orders_not_reported")) });
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-draft", meWith("finance.view", "finance.manage", "clients.business_metrics"), handler);
    const detail = within(await screen.findByRole("dialog", { name: /^Invoice Draft/ }));
    await user.click(await detail.findByRole("button", { name: "Issue" }));
    const confirm = within(await screen.findByRole("dialog", { name: "Issue the Oct 2026 invoice?" }));
    await user.click(confirm.getByRole("button", { name: "Issue invoice" }));
    await user.click(await confirm.findByRole("checkbox", { name: /will not be billed on this invoice/ }));
    await user.click(confirm.getByRole("button", { name: "Issue invoice" }));
    await waitFor(() => expect(state.writes.map((write) => write.body)).toEqual([{ version: 3, confirm_missing_commission: ["orders_not_reported"] }]));
  });

  it("shows every reason the revenue share is missing with where to fix it, sends them all, and asks again for a new one", async () => {
    const user = userEvent.setup();
    const missing = INVOICE({ id: "i-draft", version: 3, commission_notes: [{ code: "no_terms", text: "" }, { code: "rate_not_set", text: "" }] });
    const all = ["rate_not_set", "student_count_source_not_chosen"];
    const { handler, state } = serve({ stepped: true, invoices: [missing], write: (_request, _url, body) =>
      ((body.confirm_missing_commission as string[]).length === 2 ? undefined : apiError(409, "student_count_source_not_chosen", { missing_commission: all })) });
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-draft", meWith("finance.view", "finance.manage", "clients.business_metrics"), handler);
    const detail = within(await screen.findByRole("dialog", { name: /^Invoice Draft/ }));
    await user.click(await detail.findByRole("button", { name: "Issue" }));
    const confirm = within(await screen.findByRole("dialog", { name: "Issue the Oct 2026 invoice?" }));
    expect(confirm.getAllByRole("listitem")).toHaveLength(1); // a contract with no terms owes no share: never asked
    expect(confirm.getByRole("link", { name: "Open the contract" })).toHaveAttribute("href", "/finance/contracts/c1?tab=contract");
    await user.click(confirm.getByRole("checkbox"));
    await user.click(confirm.getByRole("button", { name: "Issue invoice" }));
    expect(await confirm.findByRole("link", { name: "Open finance settings" })).toHaveAttribute("href", "/finance/settings");
    expect(confirm.getByRole("checkbox")).not.toBeChecked();
    await user.click(confirm.getByRole("checkbox"));
    await user.click(confirm.getByRole("button", { name: "Issue invoice" }));
    await waitFor(() => expect(state.writes.map((write) => write.body)).toEqual([{ version: 3, confirm_missing_commission: all }]));
  });

  it.each([["The reversed orders: it is taken off that automatic credit", true], ["Something else: that automatic credit stays", false]] as const)(
    "a credit note while reversed orders are still to credit says whether it is for them: %s", async (answer, value) => {
      const user = userEvent.setup();
      const billed = { ...ISSUED, credit_notes: [], order_credits: { billed_count: 12, reversed_count: 2, credited_minor: 0, open_minor: 500 } };
      const { handler, state } = serve({ stepped: true, invoices: [billed] });
      renderApp("/finance/contracts/c1?tab=invoices&invoice=i-issued", meWith("finance.view", "finance.manage", "clients.business_metrics"), handler);
      await user.click(await screen.findByRole("button", { name: "Credit note" }));
      const dialog = within(await screen.findByRole("dialog", { name: /^Credit note on invoice/ }));
      await user.type(dialog.getByRole("textbox", { name: "Amount (XXX)" }), "6");
      await user.type(dialog.getByRole("textbox", { name: "Reason" }), "Agreed");
      await user.click(dialog.getByRole("button", { name: "Issue credit note" }));
      expect(dialog.getByText("Choose what this credit note is for.")).toBeVisible();
      await user.click(await dialog.findByRole("radio", { name: answer }));
      if (value) {
        await user.click(dialog.getByRole("button", { name: "Issue credit note" }));
        expect(dialog.getByText("For the reversed orders, give at most XXX 5.00.")).toBeVisible();
        await user.clear(dialog.getByRole("textbox", { name: "Amount (XXX)" }));
        await user.type(dialog.getByRole("textbox", { name: "Amount (XXX)" }), "5");
      }
      await user.click(dialog.getByRole("button", { name: "Issue credit note" }));
      await waitFor(() => expect(state.writes.map((write) => write.body)).toEqual([{ version: 2, amount_minor: value ? 500 : 600, reason: "Agreed", for_reversed_orders: value }]));
    });

  it("asks it too when only the refusal says reversed orders are still to credit", async () => {
    const user = userEvent.setup();
    const { handler, state } = serve({ stepped: true, write: (_request, _url, body) => ("for_reversed_orders" in body ? undefined : apiError(409, "order_credit_open", { open_minor: 500 })) });
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-issued", meWith("finance.view", "finance.manage", "clients.business_metrics"), handler);
    await user.click(await screen.findByRole("button", { name: "Credit note" }));
    const dialog = within(await screen.findByRole("dialog", { name: /^Credit note on invoice/ }));
    await user.type(dialog.getByRole("textbox", { name: "Amount (XXX)" }), "6");
    await user.type(dialog.getByRole("textbox", { name: "Reason" }), "Agreed");
    await user.click(dialog.getByRole("button", { name: "Issue credit note" }));
    await user.click(await dialog.findByRole("radio", { name: "Something else: that automatic credit stays" }));
    await user.click(dialog.getByRole("button", { name: "Issue credit note" }));
    await waitFor(() => expect(state.writes.at(-1)?.body).toMatchObject({ amount_minor: 600, for_reversed_orders: false }));
  });

  it("keeps that question, and the answer given, when the next refusal is about something else", async () => {
    const user = userEvent.setup();
    const { handler } = serve({
      stepped: true,
      write: (_request, _url, body) => ("for_reversed_orders" in body ? apiError(400, "too_long") : apiError(409, "order_credit_open", { open_minor: 500 })),
    });
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-issued", meWith("finance.view", "finance.manage", "clients.business_metrics"), handler);
    await user.click(await screen.findByRole("button", { name: "Credit note" }));
    const dialog = within(await screen.findByRole("dialog", { name: /^Credit note on invoice/ }));
    await user.type(dialog.getByRole("textbox", { name: "Amount (XXX)" }), "6");
    await user.type(dialog.getByRole("textbox", { name: "Reason" }), "Agreed");
    await user.click(dialog.getByRole("button", { name: "Issue credit note" }));
    await user.click(await dialog.findByRole("radio", { name: "Something else: that automatic credit stays" }));
    await user.click(dialog.getByRole("button", { name: "Issue credit note" }));
    expect(await dialog.findByText("The reason is too long: at most 500 characters.")).toBeVisible();
    expect(dialog.getByRole("radio", { name: "Something else: that automatic credit stays" })).toBeChecked();
  });

  it("a billed invoice says how many of its orders were reversed, and what is still to credit", async () => {
    const billed = { ...ISSUED, order_credits: { billed_count: 12, reversed_count: 2, credited_minor: 1000, credit_notes_minor: 300, open_minor: 500 } };
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-issued", meWith("finance.view", "finance.manage", "clients.business_metrics"), serve({ invoices: [billed] }).handler);
    expect(await screen.findByText("2 of the 12 orders billed here were reversed later. Credited on later invoices: XXX 10.00. Credited by credit notes: XXX 3.00. XXX 5.00 more comes off the client's next invoice by itself.")).toBeVisible();
  });

  it("a commission of a fixed amount per order says how many orders it counted, at how much, and when a limit changed it", async () => {
    const line = (position: number, count: number, amount_minor: number) => ({ position, kind: "commission" as const, description: `Commission ${position}`, amount_minor, basis: { model: "per_order", order_count: count, per_order_minor: 2_000 }, adjustment: null });
    const billed = INVOICE({ id: "i-draft", commission: "shown", lines: [line(1, 115, 230_000), line(2, 1, 5_000)] });
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-draft", meWith("finance.view", "clients.business_metrics"), serve({ invoices: [billed] }).handler);
    expect(await screen.findByText("115 paid orders × XXX 20.00")).toBeVisible();
    expect(screen.getByText("1 paid order × XXX 20.00 · changed by the month's minimum or cap")).toBeVisible();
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
          state.invoices = state.invoices.map((row) => (row.id === "i-draft" ? { ...row, version: 4, period: "2026-11" } : row));
          return apiError(409, "stale_version", { version: 4 });
        }
        return undefined;
      },
    });
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-draft", meWith("finance.view", "finance.manage", "clients.business_metrics"), handler);
    const detail = within(await screen.findByRole("dialog", { name: /^Invoice Draft/ }));
    await user.click(await detail.findByRole("button", { name: "Issue" }));
    const confirm = within(await screen.findByRole("dialog", { name: "Issue the Oct 2026 invoice?" }));
    await user.click(confirm.getByRole("button", { name: "Issue invoice" }));
    expect(await confirm.findByText(/Someone else changed this invoice meanwhile/)).toBeVisible();
    // The dialog itself shows the reloaded invoice (its month is in the title) before the next try: the version it sends
    // comes from the same render, so a click after this cannot name the old one.
    expect(await screen.findByRole("dialog", { name: "Issue the Nov 2026 invoice?" })).toBeVisible();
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
    await user.click(dialog.getByRole("radio", { name: "Takes off the invoice" }));
    await user.type(dialog.getByLabelText("Amount (XXX)"), "100");
    await user.type(dialog.getByLabelText("Reason"), "Made-up: corrected report.");
    await user.click(dialog.getByRole("button", { name: "Add adjustment" }));
    await waitFor(() => expect(state.writes).toEqual([{
      path: "/api/finance/invoices/i-draft/adjustments/", body: { version: 3, amount_minor: -10_000, reason: "Made-up: corrected report." },
    }]));
  });
});

describe("A client's finance page: the invoice's email (PR F9)", () => {
  const SENDER = ["finance.view", "finance.manage", "clients.view", "clients.business_metrics"] as const;

  async function openSend(user: ReturnType<typeof userEvent.setup>, invoice = "i-issued", number = "INV-2026-0007") {
    const detail = within(await screen.findByRole("dialog", { name: new RegExp(`^Invoice ${number}`) }));
    await user.click(await detail.findByRole("button", { name: "Send" }));
    return { detail, dialog: within(await screen.findByRole("dialog", { name: `Email invoice ${number}` })), invoice };
  }

  it("emails the issued invoice to the contact chosen, masked, after a fresh code; the send is listed, the address never", async () => {
    const user = userEvent.setup();
    const { handler, state } = serve();
    const { fetch } = renderApp("/finance/contracts/c1?tab=invoices&invoice=i-issued", meWith(...SENDER), handler);
    const { detail, dialog } = await openSend(user);
    expect(dialog.getByText(/no attachment and no link/)).toBeVisible();
    const to = await dialog.findByRole("combobox", { name: "To" });
    await user.click(dialog.getByRole("button", { name: "Send email" }));
    expect(dialog.getByText("Choose who receives it.")).toBeVisible();
    expect(state.writes).toEqual([]);
    await chooseOption(user, to, "Made-up Billing Person (Accounts), m•••@•••");
    expect(dialog.getByText("Invoice INV-2026-0007 goes to Made-up Billing Person, m•••@•••.")).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Send email" }));
    await confirmStepUp(user, /Email an invoice or a credit note to a client contact/);
    await waitFor(() => expect(success).toHaveBeenCalledWith("Email sent."));
    expect(state.writes).toEqual([{ path: "/api/finance/invoices/i-issued/send/", body: { contact: "ct1", credit_note: null } }]);
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Email invoice INV-2026-0007" })).toBeNull());
    const rows = await detail.findByRole("table", { name: "Emails" });
    expect(within(rows).getAllByRole("row")[1]).toHaveTextContent(/Invoice INV-2026-0007Made-up Billing PersonMade-up SenderSent/);
    expect(requestsOf(fetch).join("\n")).not.toContain("135790");
  });

  it("sends a credit note the same way, and again: each send is its own record", async () => {
    const user = userEvent.setup();
    const { handler, state } = serve({ stepped: true });
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-issued", meWith(...SENDER), handler);
    let { dialog } = await openSend(user);
    await chooseOption(user, await dialog.findByRole("combobox", { name: "Document" }), "Credit note CN-2026-0001");
    await chooseOption(user, await dialog.findByRole("combobox", { name: "To" }), "Made-up Owner, o•••@•••");
    expect(dialog.getByText("Credit note CN-2026-0001 goes to Made-up Owner, o•••@•••.")).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Send email" }));
    await waitFor(() => expect(state.writes).toHaveLength(1));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Email invoice INV-2026-0007" })).toBeNull());
    ({ dialog } = await openSend(user));
    await chooseOption(user, await dialog.findByRole("combobox", { name: "To" }), "Made-up Owner, o•••@•••");
    await user.click(dialog.getByRole("button", { name: "Send email" }));
    await confirmStepUp(user, /Email an invoice/);
    await waitFor(() => expect(state.writes.map((write) => write.body)).toEqual([
      { contact: "ct2", credit_note: "cn1" }, { contact: "ct2", credit_note: null },
    ]));
    const detail = within(screen.getByRole("dialog", { name: /^Invoice INV-2026-0007/ }));
    await waitFor(() => expect(within(detail.getByRole("table", { name: "Emails" })).getAllByRole("row")).toHaveLength(3));
  });

  it("a mail server that refused it: the dialog says so plainly and stays open; the send is listed as not sent", async () => {
    const user = userEvent.setup();
    const { handler, state } = serve({ stepped: true, outcome: "failed" });
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-overdue", meWith(...SENDER), handler);
    const { detail, dialog } = await openSend(user, "i-overdue", "INV-2026-0005");
    await chooseOption(user, await dialog.findByRole("combobox", { name: "To" }), "Made-up Owner, o•••@•••");
    await user.click(dialog.getByRole("button", { name: "Send email" }));
    expect(await dialog.findByText(FAILED_TEXT)).toBeVisible();
    expect(dialog.getByRole("button", { name: "Try again" })).toBeEnabled();
    expect(state.writes).toHaveLength(1);
    expect(success).not.toHaveBeenCalledWith("Email sent.");
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Email invoice INV-2026-0005" })).toBeNull());
    const row = within(await detail.findByRole("table", { name: "Emails" })).getAllByRole("row")[1]!;
    expect(row).toHaveTextContent("Not sent");
    expect(detail.getByText(`Not sent: ${FAILED_TEXT}`)).toBeVisible();
  });

  it("a client with no contact that has an email: Send is off, and the page says what to do", async () => {
    const { handler } = serve({ recipients: [] });
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-issued", meWith(...SENDER), handler);
    const detail = within(await screen.findByRole("dialog", { name: /^Invoice INV-2026-0007/ }));
    await waitFor(() => expect(detail.getByRole("button", { name: "Send" })).toBeDisabled());
    expect(detail.getByText("Add a contact with an email to this client first.")).toBeVisible();
  });

  it("without the client's contact permission the server refuses the list, and the dialog says so plainly", async () => {
    const user = userEvent.setup();
    const { handler, state } = serve({ recipients: "hidden" });
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-issued", meWith("finance.view", "finance.manage", "clients.business_metrics"), handler);
    const { dialog } = await openSend(user);
    expect(await dialog.findByText(/You need the clients.view permission to see this client's contacts/)).toBeVisible();
    expect(dialog.getByRole("button", { name: "Send email" })).toBeDisabled();
    expect(state.writes).toEqual([]);
  });

  it("says a refusal in words: the company name not set", async () => {
    const user = userEvent.setup();
    const { handler } = serve({ write: (_request, url) => (url.pathname.endsWith("/send/") ? apiError(409, "company_name_missing") : undefined) });
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-issued", meWith(...SENDER), handler);
    const { dialog } = await openSend(user);
    await chooseOption(user, await dialog.findByRole("combobox", { name: "To" }), "Made-up Owner, o•••@•••");
    await user.click(dialog.getByRole("button", { name: "Send email" }));
    expect(await dialog.findByText("Set the company name in the finance settings first: the email names who it is from.")).toBeVisible();
  });

  const EARLIER: InvoiceSend = {
    id: "s0", credit_note: null, contact: "ct1", sent_by: "Made-up Sender", sent_at: "2026-12-01T08:00:00Z", outcome: "sent", message: null,
  };
  it("a send still being recorded reads as sending; one cut short says to check the mailbox", async () => {
    const UNKNOWN = "Not confirmed: the panel stopped before it recorded how this send went. Check the mailbox before sending again.";
    const sending: InvoiceSend[] = [
      { ...EARLIER, id: "s2", sent_at: "2026-12-14T09:30:00Z", outcome: "sending" },
      { ...EARLIER, id: "s1", sent_at: "2026-12-10T09:30:00Z", outcome: "sending", message: UNKNOWN },
    ];
    const { handler } = serve({ invoices: [DRAFT, { ...ISSUED, sends: sending }, VOID] });
    renderApp("/finance/contracts/c1?tab=invoices&invoice=i-issued", meWith(...SENDER), handler);
    const detail = within(await screen.findByRole("dialog", { name: /^Invoice INV-2026-0007/ }));
    const rows = within(await detail.findByRole("table", { name: "Emails" })).getAllByRole("row");
    expect(rows[1]).toHaveTextContent(/Sending…$/);
    expect(rows[2]).toHaveTextContent(/Not confirmed$/);
    expect(detail.getByText(UNKNOWN)).toBeVisible();
  });

  it.each([
    ["a draft", "i-draft", [...SENDER], false],
    ["a void invoice", "i-void", [...SENDER], false],
    ["an invoice whose commission is hidden", "i-issued", ["finance.view", "finance.manage", "clients.view"], true],
    ["a reader without finance.manage", "i-issued", ["finance.view", "clients.view", "clients.business_metrics"], false],
  ] as const)("no Send on %s, and no contact list read; an earlier send still reads", async (_name, id, permissions, hide) => {
    const { handler } = serve({ invoices: [DRAFT, { ...ISSUED, sends: [EARLIER] }, VOID], hide });
    const { fetch } = renderApp(`/finance/contracts/c1?tab=invoices&invoice=${id}`, meWith(...permissions), handler);
    const detail = within(await screen.findByRole("dialog", { name: /^Invoice / }));
    await detail.findByRole("list", { name: "Invoice details" });
    expect(detail.queryByRole("button", { name: "Send" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/recipients/"))).toEqual([]);
    if (id === "i-issued") {
      // without the sender's list of contacts: who sent it and when, and "a client contact", never an address
      expect(within(detail.getByRole("table", { name: "Emails" })).getAllByRole("row")[1]).toHaveTextContent("A client contact");
    }
  });
});

describe("A client's finance page: payments", () => {
  it("lists payments, refunds and reversals with the duplicate mark and the reversal links", async () => {
    renderApp("/finance/contracts/c1?tab=payments", meWith("finance.view"), serve().handler);
    await screen.findByRole("table", { name: "Payments" });
    expect(rowsOf("Payments")).toEqual([
      "25 Nov 2026XXX 1,500.00ReversalUpfront orderLMSBank transfer—Reverses the payment of 20 Nov 2026Reason: Made-up: entered for the wrong client.",
      "22 Nov 2026XXX 1,500.00PaymentNot classifiedBank transferTRX 9ABDuplicate confirmedIt is a separate payment",
      "21 Nov 2026XXX 65.00RefundUpfront orderLMSInstaPay—Made-up refund note.",
      "20 Nov 2026XXX 1,500.00PaymentUpfront orderLMSCash—Reversedby the reversal of 25 Nov 2026",
      "1 Nov 2026XXX 1,500.00PaymentUpfront orderLMSBank transferTRX9ab",
    ]);
    expect(screen.getByRole("link", { name: "Reverses the payment of 20 Nov 2026" })).toHaveAttribute("href", "#payment-p-wrong");
    expect(screen.getByRole("link", { name: "by the reversal of 25 Nov 2026" })).toHaveAttribute("href", "#payment-p-rev");
  });

  it("is in Arabic: the table, and classifying a payment", async () => {
    const user = userEvent.setup();
    renderApp("/finance/contracts/c1?tab=payments", { ...meWith("finance.view", "finance.record_payment"), language: "ar" }, serve().handler);
    const table = within(await screen.findByRole("table", { name: "المدفوعات" }));
    for (const name of ["يوم الاستلام", "المبلغ", "النوع", "الغرض", "الطريقة", "المرجع", "التفاصيل"]) expect(table.getByRole("columnheader", { name })).toBeVisible();
    expect(table.getByRole("link", { name: /إلغاء لدفعة 20 نوفمبر 2026/ })).toBeVisible();
    await user.click(table.getByRole("button", { name: "صنّفها" }));
    const dialog = within(await screen.findByRole("dialog", { name: "صنّف الدفعة" }));
    await user.click(dialog.getByRole("button", { name: "احفظ" }));
    expect(await dialog.findByText("اختار الفلوس دي عشان إيه.")).toBeVisible();
  });

  it("is in Arabic around it too: the title, the tabs from the right, months, dates and money", async () => {
    renderApp("/finance/contracts/c1?tab=invoices", { ...meWith("finance.view", "clients.business_metrics"), language: "ar" }, serve().handler);
    const table = await screen.findByRole("table", { name: "الفواتير" });
    const row = within(table).getByTitle("INV-2026-0007").closest("tr")!;
    const plain = row.textContent!.replace(/[\u2066-\u2069]/g, "");
    for (const text of ["سبتمبر 2026", "3 أكتوبر 2026", "17 ديسمبر 2026", "صادرة", "1,750.50 XXX", "عرض"]) expect(plain).toContain(text);
    expect(screen.getByRole("heading", { name: /: المالية$/ })).toBeVisible();
    const tabs = screen.getByRole("tablist", { name: "أقسام المالية" });
    expect(tabs.closest("[dir]")).toHaveAttribute("dir", "rtl");
    expect(within(tabs).getAllByRole("tab").map((tab) => tab.textContent)).toEqual(["العقد", "الباقة", "الحركات", "الفواتير", "المدفوعات"]);
  });

  it("records a payment in whole minor units after a fresh code", async () => {
    const user = userEvent.setup();
    const { handler, state } = serve();
    renderApp("/finance/contracts/c1?tab=payments", meWith("finance.view", "finance.record_payment"), handler);
    await user.click(await screen.findByRole("button", { name: /Record payment/ }));
    const dialog = within(await screen.findByRole("dialog", { name: "Record payment" }));
    expect(dialog.getByRole("combobox", { name: "Currency" })).toHaveTextContent("XXX"); // the contract's currency, a starting point only
    await user.click(dialog.getByRole("button", { name: "Record payment" }));
    expect(dialog.getByRole("radio", { name: "Payment received" })).toBeChecked();
    expect(dialog.getByText("Choose what the money is for.")).toBeVisible();
    expect(dialog.getByText("Choose how the money came.")).toBeVisible();
    expect(dialog.getByText("Write what one unit of the currency was worth in EGP that day.")).toBeVisible();
    expect(dialog.getByText("Choose the day the money was received.")).toBeVisible();
    await user.click(dialog.getByRole("radio", { name: "Payment received" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "What it is for" }), "Upfront order");
    await user.click(dialog.getByRole("radio", { name: "InstaPay" }));
    await user.type(dialog.getByLabelText("Amount"), "1,500.5");
    await user.type(dialog.getByLabelText("Rate to EGP"), "48.35");
    await user.click(dialog.getByLabelText("Received on"));
    await chooseDay(user, "2026-12-01");
    await user.type(dialog.getByLabelText("Reference"), "  TRX-77  ");
    await user.click(dialog.getByRole("button", { name: "Record payment" }));
    await confirmStepUp(user, /Record a client's payment or refund, or reverse one/);
    await waitFor(() => expect(state.writes).toEqual([{
      path: "/api/finance/clients/c1/payments/",
      body: { kind: "payment", purpose: "upfront", method: "instapay", amount_minor: 150_050, currency: "XXX", fx_rate: "48.35", received_on: "2026-12-01", reference: "TRX-77", note: "" },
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
    await user.click(dialog.getByRole("radio", { name: "Payment received" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "What it is for" }), "Upfront order");
    await user.click(dialog.getByRole("radio", { name: "Bank transfer" }));
    await user.type(dialog.getByLabelText("Amount"), "1500");
    await user.type(dialog.getByLabelText("Rate to EGP"), "48.35");
    await user.click(dialog.getByLabelText("Received on"));
    await chooseDay(user, "2026-12-01");
    await user.type(dialog.getByLabelText("Reference"), "trx 9ab");
    await user.click(dialog.getByRole("button", { name: "Record payment" }));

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
        kind: "payment", purpose: "upfront", method: "bank_transfer", amount_minor: 150_000, currency: "XXX", fx_rate: "48.35", received_on: "2026-12-01", reference: "trx 9ab",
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
    await user.click(dialog.getByRole("radio", { name: "Payment received" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "What it is for" }), "Upfront order");
    await user.click(dialog.getByRole("radio", { name: "Cash" }));
    await user.type(dialog.getByLabelText("Amount"), "1500");
    await user.type(dialog.getByLabelText("Rate to EGP"), "48.35");
    await user.click(dialog.getByLabelText("Received on"));
    await chooseDay(user, "2026-12-01");
    await user.click(dialog.getByRole("button", { name: "Record payment" }));
    expect(await dialog.findByRole("alert", { name: "Possible duplicate" })).toBeVisible();
    expect(dialog.getByText(/^1 earlier row matches\./)).toBeVisible();
    await user.type(dialog.getByLabelText("Amount"), "0");
    expect(dialog.queryByRole("alert", { name: "Possible duplicate" })).toBeNull();
    expect(dialog.getByRole("button", { name: "Record payment" })).toBeVisible();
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
    await user.click(dialog.getByRole("radio", { name: "Refund paid out" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "What it is for" }), "Revenue share");
    await user.click(dialog.getByRole("radio", { name: "Cash" }));
    await user.type(dialog.getByLabelText("Amount"), "65");
    await user.type(dialog.getByLabelText("Rate to EGP"), "48.35");
    await user.click(dialog.getByLabelText("Received on"));
    await chooseDay(user, "2026-12-01");
    await user.dblClick(dialog.getByRole("button", { name: "Record refund" }));
    expect(dialog.getByRole("button", { name: "Record refund" })).toBeDisabled();
    release();
    await waitFor(() => expect(success).toHaveBeenCalledWith("Refund recorded."));
    expect(requestsOf(fetch).filter((line) => line.startsWith("POST"))).toHaveLength(1);
    expect(state.writes).toEqual([expect.objectContaining({ body: expect.objectContaining({ kind: "refund", purpose: "revenue_share" }) })]);
  });

  it("asks for the service of other money, and a refund starts from the payment it likely returns", async () => {
    const user = userEvent.setup();
    const { handler, state } = serve({ stepped: true, payments: [PAYMENT({ id: "p-ai", purpose: "other", service: "khatwa_ai", service_from: "tag", service_version: 1 })] });
    renderApp("/finance/contracts/c1?tab=payments", meWith("finance.record_payment"), handler);
    await user.click(await screen.findByRole("button", { name: /Record payment/ }));
    const dialog = within(await screen.findByRole("dialog", { name: "Record payment" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "What it is for" }), "Upfront order");
    expect(dialog.queryByRole("combobox", { name: "Service" })).toBeNull(); // it is the LMS by itself
    await user.click(dialog.getByRole("radio", { name: "Payment received" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "What it is for" }), "Other");
    await user.click(dialog.getByRole("button", { name: "Record payment" }));
    expect(dialog.getByText("Choose the service, or that it is for none.")).toBeVisible();
    await user.click(dialog.getByRole("radio", { name: "Refund paid out" }));
    expect(dialog.getByText(/^Taken from the payment of 20 Nov 2026\./)).toBeVisible();
    await user.click(dialog.getByRole("radio", { name: "Cash" }));
    await user.type(dialog.getByLabelText("Amount"), "65");
    await user.type(dialog.getByLabelText("Rate to EGP"), "48.35");
    await user.click(dialog.getByLabelText("Received on"));
    await chooseDay(user, "2026-12-01");
    await user.click(dialog.getByRole("button", { name: "Record refund" }));
    await waitFor(() => expect(state.writes).toEqual([expect.objectContaining({ body: expect.objectContaining({ kind: "refund", purpose: "other", service: "khatwa_ai" }) })]));
  });

  it("asks what other money was worth in EGP: the month's entered rate to start from, or a typed one; EGP is never asked", async () => {
    const user = userEvent.setup();
    const { handler, state } = serve({ stepped: true });
    const rate = (month: string, value: string, current: boolean) => ({ id: month + value, month, from_currency: "USD", to_currency: "EGP", rate: value, source_note: "", entered_by: { id: "u", name: "A" }, entered_at: "2026-12-01T10:00:00Z", current });
    renderApp("/finance/contracts/c1?tab=payments", meWith("finance.view", "finance.record_payment"), (request, url) =>
      (url.pathname === "/api/finance/fx-rates/" ? Response.json({ results: [rate("2026-12-01", "48.5000000000", true), rate("2026-12-01", "47.0000000000", false), rate("2026-11-01", "50.0000000000", true)], more: false }) : handler(request, url)));
    await user.click(await screen.findByRole("button", { name: /Record payment/ }));
    const dialog = within(await screen.findByRole("dialog", { name: "Record payment" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Currency" }), "EGP");
    expect(dialog.queryByLabelText("Rate to EGP")).toBeNull();
    await chooseOption(user, dialog.getByRole("combobox", { name: "Currency" }), "USD");
    expect(dialog.getByLabelText("Rate to EGP")).toHaveValue(""); // no day yet, so no month's rate
    await chooseOption(user, dialog.getByRole("combobox", { name: "What it is for" }), "Upfront order");
    await user.click(dialog.getByRole("radio", { name: "Cash" }));
    await user.type(dialog.getByLabelText("Amount"), "1000");
    await user.click(dialog.getByLabelText("Received on"));
    await chooseDay(user, "2026-12-01");
    await waitFor(() => expect(dialog.getByLabelText("Rate to EGP")).toHaveValue("48.5"));
    expect(dialog.getByRole("status", { name: "Worth in EGP" })).toHaveTextContent("EGP 48,500.00");
    await user.clear(dialog.getByLabelText("Rate to EGP"));
    await user.type(dialog.getByLabelText("Rate to EGP"), "0");
    await user.click(dialog.getByRole("button", { name: "Record payment" }));
    expect(dialog.getByText("Give the exchange rate as a number above zero, with at most 10 decimals.")).toBeVisible();
    await user.clear(dialog.getByLabelText("Rate to EGP"));
    await user.type(dialog.getByLabelText("Rate to EGP"), "48,5");
    expect(dialog.getByRole("status", { name: "Worth in EGP" })).toHaveTextContent("—");
    await user.click(dialog.getByRole("button", { name: "Record payment" }));
    expect(dialog.getByText("Write the rate with a dot before any decimals, like 48.5, and no commas.")).toBeVisible();
    expect(state.writes).toEqual([]);
    await user.clear(dialog.getByLabelText("Rate to EGP"));
    await user.type(dialog.getByLabelText("Rate to EGP"), "48.72");
    await user.click(dialog.getByRole("button", { name: "Record payment" }));
    await waitFor(() => expect(state.writes).toEqual([expect.objectContaining({ body: expect.objectContaining({ currency: "USD", amount_minor: 100_000, fx_rate: "48.72" }) })]));
  });

  it("sends no rate with a payment in EGP, even after one was typed for another currency", async () => {
    const user = userEvent.setup();
    const { handler, state } = serve({ stepped: true });
    renderApp("/finance/contracts/c1?tab=payments", meWith("finance.record_payment"), handler);
    await user.click(await screen.findByRole("button", { name: /Record payment/ }));
    const dialog = within(await screen.findByRole("dialog", { name: "Record payment" }));
    await user.type(dialog.getByLabelText("Rate to EGP"), "48.35");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Currency" }), "EGP");
    await chooseOption(user, dialog.getByRole("combobox", { name: "What it is for" }), "Upfront order");
    await user.click(dialog.getByRole("radio", { name: "Cash" }));
    await user.type(dialog.getByLabelText("Amount"), "1000");
    await user.click(dialog.getByLabelText("Received on"));
    await chooseDay(user, "2026-12-01");
    await user.click(dialog.getByRole("button", { name: "Record payment" }));
    await waitFor(() => expect(state.writes).toHaveLength(1));
    expect((state.writes[0] as { body: object }).body).not.toHaveProperty("fx_rate");
  });

  it("classifies an old payment: its purpose, then its service, each with its own version and code", async () => {
    const user = userEvent.setup();
    const { handler, state } = serve();
    renderApp("/finance/contracts/c1?tab=payments", meWith("finance.record_payment"), handler);
    await user.click(await screen.findByRole("button", { name: "Classify" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Classify the payment" }));
    await user.click(dialog.getByRole("button", { name: "Save" }));
    expect(dialog.getByText("Choose what the money is for.")).toBeVisible();
    await chooseOption(user, dialog.getByRole("combobox", { name: "What it is for" }), "Other");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Service" }), "VStream");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    await confirmStepUp(user, /Record a client's payment or refund/);
    await waitFor(() => expect(state.writes).toEqual([{ path: "/api/finance/payments/p-dup/purpose/", body: { purpose: "other", version: 0 } }]));
    await confirmStepUp(user, /Record a client's payment or refund/);
    await waitFor(() => expect(state.writes[1]).toEqual({ path: "/api/finance/payments/p-dup/service/", body: { service: "vstream", version: 0 } }));
    await waitFor(() => expect(success).toHaveBeenCalledWith("Classification saved."));
  });

  it("says when the purpose was saved and the service was not", async () => {
    const user = userEvent.setup();
    const { handler } = serve({ stepped: true, write: (_request, url) => (url.pathname.endsWith("/service/") ? apiError(409, "stale_version", { version: 3 }) : undefined) });
    renderApp("/finance/contracts/c1?tab=payments", meWith("finance.record_payment"), handler);
    await user.click(await screen.findByRole("button", { name: "Classify" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Classify the payment" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "What it is for" }), "Other");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Service" }), "LMS");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    expect(await dialog.findByText("What it is for was saved. The service was not:")).toBeVisible();
    expect(success).not.toHaveBeenCalled();
  });

  it("after someone else's correction, the form shows what they saved and saving again does not undo it", async () => {
    const user = userEvent.setup();
    const rows = PAYMENTS.map((row) => ({ ...row }));
    const { handler, state } = serve({
      stepped: true,
      payments: rows,
      write: () => {
        rows.splice(0, rows.length, ...rows.map((row) => (row.id === "p-dup" ? { ...row, purpose: "upfront" as const, purpose_version: 2, service: "vstream" as const, service_from: "tag" as const, service_version: 2 } : row)));
        return apiError(409, "stale_version", { version: 2 });
      },
    });
    renderApp("/finance/contracts/c1?tab=payments", meWith("finance.record_payment"), handler);
    await user.click(await screen.findByRole("button", { name: "Classify" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Classify the payment" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "What it is for" }), "Revenue share");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    expect(await dialog.findByText(/The form now shows the payment as it is saved/)).toBeVisible();
    await waitFor(() => expect(dialog.getByRole("combobox", { name: "Service" })).toHaveTextContent("VStream"));
    expect(dialog.getByRole("combobox", { name: "What it is for" })).toHaveTextContent("Upfront order");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    expect(dialog.getByText("Nothing is changed.")).toBeVisible();
    expect(state.writes).toEqual([]);
  });

  it("asks for the service when a payment becomes other money", async () => {
    const user = userEvent.setup();
    renderApp("/finance/contracts/c1?tab=payments", meWith("finance.record_payment"), serve({ stepped: true }).handler);
    await user.click(await screen.findByRole("button", { name: "Classify" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Classify the payment" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "What it is for" }), "Other");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    expect(dialog.getByText("Choose the service, or that it is for none.")).toBeVisible();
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

  it("cuts a long invoice number below 480 px (full text in title) and keeps the Total whole", async () => {
    phone();
    renderApp("/finance/contracts/c1?tab=invoices", meWith("finance.view", "clients.business_metrics"), serve().handler);
    const table = await screen.findByRole("table", { name: "Invoices" });
    const label = within(table).getByTitle("INV-2026-0007");
    expect(label).toHaveClass("max-[480px]:truncate", "max-[480px]:max-w-[28vw]");
    const total = within(table).getAllByText("XXX 1,750.50")[0]?.closest("td");
    expect(total).toHaveClass("whitespace-nowrap", "max-[480px]:px-2");
  });

  it("shows each payment as a card with its amount, purpose and Reverse button, without a table to scroll", async () => {
    phone();
    renderApp("/finance/contracts/c1?tab=payments", meWith("finance.view", "finance.record_payment"), serve().handler);
    const cards = await screen.findByRole("list", { name: "Payments" });
    expect(screen.queryByRole("table", { name: "Payments" })).toBeNull();
    const card = within(cards).getByText("TRX9ab").closest("li")!;
    expect(card).toHaveTextContent("Received on1 Nov 2026");
    expect(card).toHaveTextContent("PurposeUpfront order");
    expect(card).toHaveTextContent("XXX 1,500.00");
    expect(within(card).getByRole("button", { name: "Reverse" })).toBeVisible();
  });

  it("keeps the desktop order of the invoices, and shows a payment's amount beside its day at every width", async () => {
    const user = userEvent.setup();
    renderApp("/finance/contracts/c1?tab=invoices", meWith("finance.view", "clients.business_metrics"), serve().handler);
    await screen.findByRole("table", { name: "Invoices" });
    expect(heads("Invoices")).toEqual(["Number", "Month", "Issued on", "Due on", "Status", "Total", "Days overdue", "Open"]);
    await user.click(screen.getByRole("tab", { name: "Payments" }));
    await screen.findByRole("table", { name: "Payments" });
    expect(heads("Payments")).toEqual(["Received on", "Amount", "Kind", "Purpose", "Method", "Reference", "Details"]);
  });
});
