import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { apiError, chooseOption, meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

// Made-up clients and numbers.
const EGP = { currency: "EGP", exponent: 2 };
const client = (n: number) => ({ id: `c${n}`, name: `Demo Client ${n}`, slug: `demo-${n}` });
const contract = (n: number, status: string, patch: object = {}, more: object = {}) => ({
  id: `k${n}`, client: client(n), number: `K-${n}`, ends_on: null, end_reason: "", ended_at: null, version: 1, created_at: "2026-01-01T00:00:00Z", commission: "shown", versions: [], status, status_notes: [],
  current: { version: 1, plan: "Lifetime deal", currency: "EGP", value_minor: 3_000_000, value_kind: "upfront", value_currency: "EGP", value_exponent: 2, billing_period: "month", starts_on: "2020-01-01", signed_on: "2020-01-01", ends_on: null, ...patch }, ...more,
});
const CONTRACTS = {
  results: [contract(1, "awaiting_first_payment"), contract(2, "active", { value_kind: "base_fee", value_minor: 250_000 }, { status_notes: ["payments_hidden"] })],
  more: false, total: 2, plans: ["Lifetime deal", "Monthly"], counts: { all: 2, active: 2, draft: 0, ended: 0, awaiting_first_payment: 1 },
};
const TOTAL = { ...EGP, sales_paid_minor: 8_625_000, sales_reversed_minor: 0, sales_left_out: 0, share_minor: 690_000, source: "estimated", billed_minor: 0, estimated_minor: 690_000, base_minor: 8_625_000, rate_bp: 800, incomplete_clients: 0 };
const COUNTS = { total: 5, reconciled: 4, needs_review: 1, pending: 0, not_reported: 0 };
const OVERVIEW = {
  collected: { month: "2026-12", from: "2026-12-01", to: "2026-12-24", compared_with: { basis: "same_days", month: "2026-11", from: "2026-11-01", to: "2026-11-24", whole_month: false }, currencies: [{ ...EGP, amount_minor: 3_850_000, previous_minor: 3_104_800, change_bp: 2400 }] },
  owed: { amounts: "shown", currencies: [{ ...EGP, due: { amount_minor: 415_000, invoices: 2 }, overdue: { amount_minor: 185_000, invoices: 1, oldest_days: 13 } }] },
  revenue_share: { amounts: "shown", month: "2026-12", clients: COUNTS, currencies: [TOTAL] },
};
const payment = (id: string, n: number, patch: object = {}) => ({
  id, client: client(n), kind: "payment", method: "cash", amount_minor: 500_000, ...EGP, received_on: "2020-03-05", reference: null, note: "", reverses: null, reversed_by: null, reason: "", purpose: "upfront", purpose_from: "row", purpose_version: 0,
  service: "lms", service_from: "row", service_version: 0, duplicate_confirmed: false, duplicate_reason: null, recorded_by: "u1", recorded_at: "2020-03-05T10:00:00Z", allocations: [], allocations_hidden: false, unallocated_minor: 500_000, ...patch,
});
const link = { id: "a1", invoice: { id: "i2", number: "INV-2020-0002", period: "2020-02", status: "issued" }, amount_minor: 200_000, ...EGP, state: "counted", cancelled: null, recorded_by: "u1", recorded_at: "2020-03-05T10:00:00Z" };
const PAYMENTS = [
  payment("p1", 1, { allocations: [link], unallocated_minor: 300_000 }), payment("p2", 2, { reversed_by: "r2" }), payment("r2", 2, { kind: "reversal", reverses: "p2", reason: "Entered twice" }),
  payment("p3", 3, { kind: "refund", purpose: "other", note: "Deposit back" }), payment("p4", 4, { purpose: null, service: null }),
];
const invoice = (id: string, n: number, patch: object = {}) => ({
  id, client: client(n), contract_version: "v1", period: "2020-02", period_start: "2020-02-01", period_end: "2020-02-29", number: `INV-2020-000${n}`, status: "issued", ...EGP, subtotal_minor: 400_000, total_minor: 400_000, commission: "none", commission_notes: [],
  report: null, newer_data: false, edited_at: null, built_at: "2020-03-01T04:00:00Z", issued_on: "2020-03-01", due_on: "2020-03-15", payment_terms_days: 14, days_overdue: 0, snapshot_sha256: null, voided_at: null, void_reason: null, void_reason_code: null, version: 2,
  credit_notes: [], sends: [], snapshot: null, lines: [], settlement: "unpaid", paid_minor: 0, open_minor: 400_000, overpaid_minor: 0, ...patch,
});
const INVOICES = [
  invoice("i1", 1, { number: null, status: "draft", due_on: null, settlement: null }), invoice("i2", 2, { status: "overdue", days_overdue: 13 }), invoice("i3", 3, { settlement: "partly_paid", paid_minor: 100_000, open_minor: 300_000 }),
  invoice("i4", 4, { status: "overdue", settlement: "paid", paid_minor: 400_000, open_minor: 0 }), // paid late: the stored status stays overdue
];
const shareRow = (n: number, reconciliation: string, patch: object = {}) => ({
  client: client(n), sales: [{ ...EGP, paid_minor: 1_000_000, reversed_minor: 0 }], totals_received_at: null, totals_final: null, reconciliation, gap: reconciliation === "mismatch" ? [{ ...EGP, amount_minor: -120_000 }] : null,
  share: { source: "estimated", ...EGP, amount_minor: 80_000, base_minor: 1_000_000, rate_bp: 800, reasons: [], incomplete: false, invoice: null, corrected: false, ...patch },
});
const SHARE = {
  amounts: "shown", month: "2026-12", closed: false, clients: COUNTS, totals: [TOTAL], results: [shareRow(1, "matched"), shareRow(2, "mismatch"), shareRow(3, "no_report", { amount_minor: null, reasons: ["report_missing"] })],
  series: [{ ...EGP, points: [{ month: "2026-11", share_minor: null, source: null }, { month: "2026-12", share_minor: 690_000, source: "estimated" }] }],
};
const READ = ["finance.view", "clients.view", "sales.view", "clients.business_metrics"];
const ALL = [...READ, "finance.manage", "finance.record_payment"];

function serve(over: Record<string, unknown> = {}, write?: (path: string, body: Record<string, unknown>) => Response) {
  const sent: [string, Record<string, unknown>][] = [];
  const bodies: Record<string, unknown> = {
    "/api/finance/overview/": OVERVIEW, "/api/finance/contracts/": CONTRACTS, "/api/finance/payments/": { results: PAYMENTS, more: false, total: 5 }, "/api/finance/invoices/": { results: INVOICES, more: false },
    "/api/finance/revenue-share/": SHARE, "/api/clients/": page([{ id: "c3", name: "Demo Client 3" }]), "/api/finance/clients/c3/payments/": { results: [], more: false },
    "/api/finance/clients/c3/open-invoices/": { results: [{ id: "i3", number: "INV-2020-0003", period: "2020-02", due_on: null, days_overdue: 0, ...EGP, settlement: "partly_paid", open_minor: 300_000, exact: false }] }, ...over,
  };
  const handler = async (request: Request, url: URL) => {
    if (request.method === "POST") {
      const body = (request.headers.get("content-type")?.includes("json") ? await request.json() : {}) as Record<string, unknown>;
      sent.push([url.pathname, body]);
      return write?.(url.pathname, body) ?? Response.json(payment("new", 3), { status: 201 });
    }
    const body = bodies[url.pathname];
    return body instanceof Response ? body.clone() : body ? Response.json(body) : undefined;
  };
  return { handler, sent };
}
const rows = (name: string) => within(screen.getByRole("table", { name })).getAllByRole("row").slice(1);
const figure = (name: string) => screen.getByRole("group", { name });

describe("Finance, Contracts", () => {
  it("shows the four figures, each with what it is compared with, and every contract with its state", async () => {
    renderApp("/finance/contracts", meWith(...ALL), serve().handler);
    await waitFor(() => expect(figure("Collected this month")).toHaveTextContent("EGP 38,500"));
    expect(figure("Collected this month")).toHaveTextContent(/\+24% vs the same days of Nov/); // half a month is never "vs November"
    expect(figure("Due")).toHaveTextContent(/EGP 4,150.*2 invoices/);
    expect(figure("Overdue")).toHaveTextContent(/EGP 1,850.*1 invoice · 13 days late/);
    expect(figure("Revenue share this month")).toHaveTextContent(/EGP 6,900.*8% of EGP 86,250 reported · estimate/);
    await waitFor(() => expect(rows("Contracts")).toHaveLength(2));
    const [first, second] = rows("Contracts");
    expect(first).toHaveTextContent(/Demo Client 1.*EGP 30,000.*No end date.*Awaiting first payment/);
    expect(second).toHaveTextContent(/EGP 2,500.*per month/); // a monthly fee is never shown as the contract's whole value
    expect(second).toHaveTextContent("Your role does not see the payments, so a first payment is not checked.");
    expect(within(screen.getByRole("radiogroup", { name: "Contract state" })).getAllByRole("radio").map((tab) => tab.textContent)).toEqual(["All2", "Active2", "Draft0", "Ended0"]);
  });

  it("the state, the plan and the search are the API's, kept in the address", async () => {
    const user = userEvent.setup();
    const { fetch, router } = renderApp("/finance/contracts", meWith(...READ), serve().handler);
    await user.click(await screen.findByRole("radio", { name: /^Ended/ }));
    await chooseOption(user, screen.getByRole("combobox", { name: "Plan" }), "Monthly");
    await user.keyboard("/"); // the key the field shows
    await user.type(screen.getByRole("searchbox", { name: "Search by client" }), "demo");
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/finance/contracts/?status=ended&plan=Monthly&search=demo"));
    expect(router.state.location.search).toBe("?status=ended&plan=Monthly&search=demo");
  });

  it("amounts the role may not see are never shown as zero", async () => {
    const hidden = { ...OVERVIEW, owed: { amounts: "hidden", currencies: [{ ...EGP, due: { amount_minor: null, invoices: 2 }, overdue: { amount_minor: null, invoices: 1, oldest_days: 13 } }] }, revenue_share: { amounts: "hidden" } };
    renderApp("/finance/contracts", meWith("finance.view"), serve({ "/api/finance/overview/": hidden }).handler);
    await waitFor(() => expect(figure("Due")).toHaveTextContent(/—.*2 invoices · amount hidden/));
    expect(figure("Revenue share this month")).toHaveTextContent(/—.*Hidden for your role/);
    expect(screen.queryByText("EGP 0")).toBeNull();
    expect(screen.getByRole("button", { name: "Record payment" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "New invoice" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "New contract" })).toBeNull();
  });

  it("empty says so in the board's words", async () => {
    const none = { results: [], more: false, total: 0, plans: [], counts: { all: 0, active: 0, draft: 0, ended: 0, awaiting_first_payment: 0 } };
    renderApp("/finance/contracts", meWith(...ALL), serve({ "/api/finance/contracts/": none }).handler);
    expect(await screen.findByText("No contracts yet")).toBeVisible();
  });

  it("a failure says so, prints no number and pauses recording", async () => {
    renderApp("/finance/contracts", meWith(...ALL), serve({ "/api/finance/overview/": apiError(500, "server_error"), "/api/finance/contracts/": apiError(500, "server_error") }).handler);
    expect(await screen.findByRole("alert")).toHaveTextContent("We could not load finance");
    for (const button of screen.getAllByRole("button", { name: "Record payment" })) expect(button).toBeDisabled();
    expect(figure("Due")).toHaveTextContent("—Could not load");
  });
});

describe("Finance, Payments", () => {
  it("strikes out a reversed payment with its reason and marks a refund; the reversal is no row of its own", async () => {
    renderApp("/finance/payments", meWith(...ALL), serve().handler);
    await waitFor(() => expect(rows("Payments")).toHaveLength(4));
    const [linked, reversed, refund, plain] = rows("Payments");
    expect(linked).toHaveTextContent(/EGP 5,000.*Invoice INV-2020-0002/);
    expect(reversed).toHaveTextContent(/Entered twice.*Reversed/);
    expect(refund).toHaveTextContent(/−EGP 5,000.*Deposit back.*Refund/);
    expect(plain).toHaveTextContent("Not classified");
  });

  it("the sheet shows the invoices it pays; a link is cancelled with a reason", async () => {
    const user = userEvent.setup();
    const { handler, sent } = serve();
    renderApp("/finance/payments?payment=p1", meWith(...ALL), handler);
    const sheet = within(await screen.findByRole("dialog", { name: "Payment of 5 Mar 2020" }));
    expect(sheet.getByText("INV-2020-0002")).toBeVisible();
    expect(sheet.getByText(/3,000.* is linked to no invoice/)).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Cancel the link" }));
    const confirm = within(await screen.findByRole("dialog", { name: "Cancel the link to INV-2020-0002?" }));
    await user.click(confirm.getByRole("button", { name: "Cancel the link" }));
    expect(sent).toEqual([]); // no reason, nothing sent
    await user.type(confirm.getByLabelText("Reason"), "Wrong invoice");
    await user.click(confirm.getByRole("button", { name: "Cancel the link" }));
    await waitFor(() => expect(sent).toEqual([["/api/finance/allocations/a1/cancel/", { reason: "Wrong invoice" }]]));
  });

  it("a payment recorder without finance.view reads the payments, with no invoice link to make", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/finance/payments", meWith("finance.record_payment"), serve().handler);
    await waitFor(() => expect(rows("Payments")).toHaveLength(4));
    await user.click(screen.getByRole("button", { name: /^Actions Demo Client 4/ }));
    expect((await screen.findAllByRole("menuitem")).map((item) => item.textContent)).toEqual(["Open the payment", "Classify", "Reverse"]);
    expect(requestsOf(fetch).filter((line) => line.includes("invoices"))).toEqual([]);
  });

  it("Record payment asks for the client, then offers its open invoices and chooses none", async () => {
    const user = userEvent.setup();
    const { handler, sent } = serve();
    renderApp("/finance/payments", meWith(...ALL), handler);
    await user.click(await screen.findByRole("button", { name: "Record payment" }));
    const form = within(await screen.findByRole("dialog", { name: "Record payment" }));
    await chooseOption(user, await form.findByRole("combobox", { name: "Client" }), "Demo Client 3");
    expect(await form.findByRole("combobox", { name: "Which invoice it pays" })).toHaveTextContent("No invoice yet");
    expect(sent).toEqual([]);
  });

  describe("the receipt", () => {
    const RECEIPT = { id: "f1", type: "pdf", size: 2048, added_at: "2026-12-03T10:00:00Z", withdrawn: false, withdrawn_reason: "" };
    const PDF = () => new File(["%PDF-1.7 made up"], "transfer.pdf");

    async function fill(user: ReturnType<typeof userEvent.setup>) {
      await user.click(await screen.findByRole("button", { name: "Record payment" }));
      const form = within(await screen.findByRole("dialog", { name: "Record payment" }));
      await chooseOption(user, await form.findByRole("combobox", { name: "Client" }), "Demo Client 3");
      await user.type(form.getByLabelText("Amount"), "3500");
      await chooseOption(user, form.getByRole("combobox", { name: "What it is for" }), "Upfront order");
      await user.click(form.getByRole("radio", { name: "Cash" }));
      await user.click(form.getByLabelText("Received on"));
      await user.click((await screen.findAllByRole("button", { name: /^Today/ }))[0]!);
      return form;
    }

    it("goes up after the payment is recorded, which is said before the second code", async () => {
      const user = userEvent.setup();
      const said = vi.spyOn(toast, "success");
      const { handler, sent } = serve();
      renderApp("/finance/payments", meWith(...ALL), handler);
      const form = await fill(user);
      await user.upload(form.getByLabelText("Receipt", { selector: "input" }), PDF());
      expect(form.getByText("transfer.pdf")).toBeVisible();
      expect(form.getByText(/You will confirm twice/)).toBeVisible();
      await user.click(form.getByRole("button", { name: "Record payment" }));
      await waitFor(() => expect(sent.map(([path]) => path)).toEqual(["/api/finance/clients/c3/payments/", "/api/finance/payments/new/receipts/"]));
      expect(said).toHaveBeenNthCalledWith(1, "Payment recorded.", { description: "One more code, for the receipt." });
      await waitFor(() => expect(said).toHaveBeenLastCalledWith("Receipt attached"));
    });

    it("a refused file never records the payment twice: the form closes and says so", async () => {
      const user = userEvent.setup();
      const warning = vi.spyOn(toast, "warning");
      const { handler, sent } = serve({}, (path) => (path.endsWith("/receipts/") ? apiError(400, "receipt_mixed") : Response.json(payment("new", 3), { status: 201 })));
      renderApp("/finance/payments", meWith(...ALL), handler);
      const form = await fill(user);
      await user.upload(form.getByLabelText("Receipt", { selector: "input" }), PDF());
      await user.click(form.getByRole("button", { name: "Record payment" }));
      await waitFor(() => expect(warning).toHaveBeenCalledWith("The payment is saved, but the receipt is not attached", expect.objectContaining({ description: expect.stringMatching(/more than one format.*Do not record it again/) as string })));
      await waitFor(() => expect(screen.queryByRole("dialog", { name: "Record payment" })).toBeNull());
      expect(sent.filter(([path]) => path === "/api/finance/clients/c3/payments/")).toHaveLength(1);
    });

    it("is attached to, and withdrawn from, a payment already recorded", async () => {
      const user = userEvent.setup();
      const list = { results: [payment("p1", 1, { receipts: [RECEIPT, { ...RECEIPT, id: "f0", withdrawn: true, withdrawn_reason: "Wrong month" }] })], more: false, total: 1 };
      const { handler, sent } = serve({ "/api/finance/payments/": list });
      renderApp("/finance/payments?payment=p1", meWith(...ALL), handler);
      const receipts = within(await screen.findByRole("region", { name: "Receipt" }));
      expect(receipts.getByText("Wrong month")).toBeVisible();
      await user.upload(receipts.getByLabelText("Receipt", { selector: "input" }), PDF());
      await waitFor(() => expect(sent[0]?.[0]).toBe("/api/finance/payments/p1/receipts/"));
      await user.click(receipts.getByRole("button", { name: "Withdraw…" }));
      const dialog = within(await screen.findByRole("dialog", { name: "Withdraw this receipt?" }));
      expect(dialog.getByText(/It stays with the payment/)).toBeVisible();
      await user.type(dialog.getByLabelText(/Why are you withdrawing it/), "Wrong file");
      await user.click(dialog.getByRole("button", { name: "Withdraw receipt" }));
      await waitFor(() => expect(sent[1]).toEqual(["/api/finance/payments/p1/receipts/f1/withdraw/", { reason: "Wrong file" }]));
    });

    it("a reader sees it and changes nothing; a payment without one says so", async () => {
      renderApp("/finance/payments?payment=p1", meWith(...READ), serve().handler);
      const receipts = within(await screen.findByRole("region", { name: "Receipt" }));
      expect(receipts.getByText("No receipt attached")).toBeVisible();
      expect(receipts.queryByLabelText("Receipt", { selector: "input" })).toBeNull();
      expect(receipts.queryByRole("button", { name: "Withdraw…" })).toBeNull();
    });
  });
});

describe("Finance, Invoices", () => {
  it("what was paid comes before the stored status, and each state has its next step", async () => {
    renderApp("/finance/invoices", meWith(...ALL), serve().handler);
    await waitFor(() => expect(rows("Invoices")).toHaveLength(4));
    const [draft, overdue, partly, paid] = rows("Invoices").map((row) => within(row));
    expect(draft!.getAllByRole("button", { name: "Issue" }).length).toBeGreaterThan(0);
    expect(overdue!.getAllByText("Overdue").length).toBeGreaterThan(0);
    expect(partly!.getAllByRole("button", { name: "Mark paid" }).length).toBeGreaterThan(0);
    expect(paid!.getAllByText("Paid").length).toBeGreaterThan(0);
    expect(paid!.queryByText("Overdue")).toBeNull();
    expect(paid!.queryByRole("button", { name: "Mark paid" })).toBeNull();
  });

  it("each issued invoice says what was paid of it and what is left; a draft and a hidden amount say nothing", async () => {
    // the backend's rule: open - overpaid = total - credit notes - paid
    const credited = invoice("i6", 6, { settlement: "partly_paid", total_minor: 450_000, paid_minor: 0, open_minor: 405_000, overpaid_minor: 0 });
    const overpaid = invoice("i7", 7, { settlement: "paid", total_minor: 450_000, paid_minor: 420_000, open_minor: 0, overpaid_minor: 15_000 });
    const hidden = invoice("i5", 5, { commission: "hidden", total_minor: null, paid_minor: null, open_minor: null });
    const { handler } = serve({ "/api/finance/invoices/": { results: [...INVOICES, hidden, credited, overpaid], more: false } });
    renderApp("/finance/invoices", meWith(...ALL), handler);
    const table = within(await screen.findByRole("table", { name: "Invoices" }));
    const lines = (await table.findAllByText(/^Paid .* left$/)).map((line) => line.textContent);
    expect(lines).toEqual(["Paid 0 of 4,000 · 4,000 left", "Paid 1,000 of 4,000 · 3,000 left", "Paid 4,000 of 4,000 · 0 left",
      "Paid 0 of 4,500 · 450 taken off · 4,050 left", "Paid 4,200 of 4,500 · 450 taken off · 0 left"]);
  });

  it("Mark paid fills what is still open, and a bigger amount links only the open part", async () => {
    const user = userEvent.setup();
    const { handler, sent } = serve();
    renderApp("/finance/invoices", meWith(...ALL), handler);
    await waitFor(() => expect(rows("Invoices")).toHaveLength(4));
    await user.click(within(rows("Invoices")[2]!).getAllByRole("button", { name: "Mark paid" })[0]!);
    const form = within(await screen.findByRole("dialog", { name: "Mark INV-2020-0003 paid" }));
    const amount = form.getByLabelText("Amount");
    expect(amount).toHaveValue("3000.00");
    await user.clear(amount);
    await user.type(amount, "3500");
    expect(form.getByText(/This is more than the invoice has open/)).toBeVisible();
    await chooseOption(user, form.getByRole("combobox", { name: "What it is for" }), "Upfront order");
    await user.click(form.getByRole("radio", { name: "Cash" }));
    await user.click(form.getByLabelText("Received on"));
    await user.click((await screen.findAllByRole("button", { name: /^Today/ }))[0]!);
    await user.click(form.getByRole("button", { name: "Record payment" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]![1]).toMatchObject({ kind: "payment", amount_minor: 350_000, currency: "EGP", invoice: "i3", allocate_minor: 300_000 });
  });

  it("New invoice builds a closed month's draft; one that is already there can be opened", async () => {
    const user = userEvent.setup();
    const { handler, sent } = serve({ "/api/finance/invoices/i3/": INVOICES[2] }, () => apiError(409, "already_issued", { invoice: "i3" }));
    const { router } = renderApp("/finance/invoices", meWith(...ALL), handler);
    await user.click(await screen.findByRole("button", { name: "New invoice" }));
    const form = within(await screen.findByRole("dialog", { name: "New invoice" }));
    await chooseOption(user, await form.findByRole("combobox", { name: "Client" }), "Demo Client 3");
    await user.click(form.getByRole("combobox", { name: "Month" }));
    await user.click((await screen.findAllByRole("option"))[1]!);
    await user.click(form.getByRole("button", { name: "Build the draft" }));
    await user.click(await form.findByRole("button", { name: "Open that invoice" }));
    expect(sent[0]).toEqual(["/api/finance/invoices/", { client: "c3", period: expect.stringMatching(/^\d{4}-\d{2}$/) }]);
    expect(router.state.location.search).toBe("?invoice=i3");
  });
});

describe("Finance, Revenue", () => {
  it("shows our share, what is not known as words, and a mismatch with its gap", async () => {
    renderApp("/finance/revenue", meWith(...READ), serve().handler);
    await waitFor(() => expect(rows("Our share per client")).toHaveLength(3));
    const [, mismatch, unknown] = rows("Our share per client");
    expect(mismatch).toHaveTextContent(/Mismatch.*EGP 1,200 gap/);
    expect(within(mismatch!).getByRole("button", { name: "Review" })).toBeVisible();
    expect(unknown).toHaveTextContent(/No sales report yet.*No report/);
    expect(screen.getByText("4 of 5 clients")).toBeVisible();
    expect(within(screen.getByRole("list", { name: "Our share per month" })).getByText("Nov · not known")).toBeInTheDocument();
  });

  it("without the business permission it says the numbers are hidden", async () => {
    renderApp("/finance/revenue", meWith("finance.view"), serve({ "/api/finance/revenue-share/": { amounts: "hidden" } }).handler);
    expect(await screen.findByText("Hidden for your role")).toBeVisible();
  });
});
