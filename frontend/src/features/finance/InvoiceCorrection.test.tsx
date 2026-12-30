import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, chooseOption, meWith } from "@/test/api";
import { readFrontendFile } from "@/test/files";
import { renderApp } from "@/test/renderApp";
import { BOARD_AR } from "@/i18n/designBoards";
import { FINANCE_PAGE_AR } from "@/i18n/designBoardsFinancePage";

import { INVOICE_REFUSAL_TEXT } from "./codes";

// Made-up clients and numbers.
const EGP = { currency: "EGP", exponent: 2 };
const CLIENT = { id: "c1", name: "Demo Client 1", slug: "demo-1" };
const note = (id: string, number: string, patch: object = {}) => ({ id, number, issued_on: "2020-04-11", amount_minor: 12_000, currency: "EGP", reason: "Corrected sales", snapshot_sha256: "a".repeat(64), for_reversed_orders: false, ...patch });
const line = (adjustment: string, amount_minor: number) => ({ position: 1, kind: "adjustment", description: "Correction", amount_minor, basis: null, adjustment });
const invoice = (id: string, patch: object = {}) => ({
  id, client: CLIENT, contract_version: "v1", period: "2020-02", period_start: "2020-02-01", period_end: "2020-02-29", number: "INV-2020-0001", status: "issued", ...EGP, subtotal_minor: 80_000, total_minor: 80_000, commission: "shown", commission_notes: [],
  report: null, newer_data: false, edited_at: null, built_at: "2020-03-01T04:00:00Z", issued_on: "2020-03-01", due_on: "2020-03-15", payment_terms_days: 14, days_overdue: 0, snapshot_sha256: null, voided_at: null, void_reason: null, void_reason_code: null, version: 2,
  credit_notes: [], sends: [], snapshot: null, lines: [], settlement: "unpaid", paid_minor: 0, open_minor: 80_000, overpaid_minor: 0, correction: null, ...patch,
});
const correction = (patch: object = {}) => ({
  id: "x1", version: 5, state: "open", since: "2020-04-10T08:00:00Z", found_at: "2020-04-10T08:00:00Z", ...EGP, figures: "shown", invoiced: { sales_minor: 1_000_000, orders: 10, commission_minor: 80_000 }, now: { sales_minor: 850_000, orders: 8, commission_minor: 68_000 },
  order_credits_minor: 0, settled_minor: 0, difference_minor: -12_000, report: null, closed: null, ...patch,
});
const TOO_LITTLE = { now: { sales_minor: 1_150_000, orders: 12, commission_minor: 92_000 }, difference_minor: 12_000 };
const READ = ["finance.view", "clients.view", "clients.business_metrics"];
const ALL = [...READ, "finance.manage"];

function serve({ row = correction() as object, others = [] as object[], open = [] as object[], more = false, answer }: { row?: object; others?: object[]; open?: object[]; more?: boolean; answer?: () => Response } = {}) {
  const sent: [string, unknown][] = [];
  const shown = invoice("i1", { correction: row });
  const handler = async (request: Request, url: URL) => {
    if (request.method === "POST") {
      sent.push([url.pathname, await request.json()]);
      return answer?.() ?? Response.json(shown);
    }
    if (url.pathname === "/api/finance/invoices/i1/") return Response.json(shown);
    if (url.pathname === "/api/finance/invoices/i1/recipients/") return Response.json({ results: [] });
    if (url.pathname === "/api/finance/invoices/") return Response.json({ results: [shown, ...others], more: false });
    if (url.pathname === "/api/finance/corrections/") return Response.json({ results: open, more });
    return undefined;
  };
  return { handler, sent };
}
const section = async () => within(await screen.findByRole("region", { name: "Corrected after it went out" }));

describe("an issued invoice corrected after it went out", () => {
  it("says how much, beside what was invoiced and what the data says now", async () => {
    renderApp("/finance/invoices?invoice=i1", meWith(...ALL), serve().handler);
    const block = await section();
    expect(block.getByText("Needs a decision")).toBeVisible();
    expect(block.getByText(/EGP 120.00 too much was invoiced/)).toBeVisible();
    const [, sales, orders, share] = within(block.getByRole("table", { name: "As invoiced and now" })).getAllByRole("row");
    expect(sales).toHaveTextContent(/EGP 10,000.*EGP 8,500/);
    expect(orders).toHaveTextContent(/10.*8/);
    expect(share).toHaveTextContent(/EGP 800.*EGP 680/);
  });

  it("in Arabic its badge speaks of an invoice, not of two reports that differ", async () => {
    renderApp("/finance/invoices?invoice=i1", { ...meWith(...ALL), language: "ar" }, serve().handler);
    expect(await screen.findByText("محتاجة قرار")).toBeVisible();
    expect(FINANCE_PAGE_AR["Needs a decision"]).toBe("محتاج قرار"); // the conflict page's
  });

  it.each([
    ["a share of the sales has no order count", { orders: null }, ["The month's sales", "Our share of them"]],
    ["an amount per order has no sales", { sales_minor: null }, ["Orders counted", "Our share of them"]],
  ])("%s, so that row is left out", async (_name, none, shown) => {
    const row = correction();
    renderApp("/finance/invoices?invoice=i1", meWith(...ALL), serve({ row: { ...row, invoiced: { ...row.invoiced, ...none }, now: { ...row.now, ...none } } }).handler);
    const table = within((await section()).getByRole("table", { name: "As invoiced and now" }));
    expect(table.getAllByRole("row").slice(1).map((line) => within(line).getAllByRole("cell")[0]!.textContent)).toEqual(shown);
    expect(table.queryByText(/null|—/)).toBeNull();
  });

  it("offers only what can settle it, and names the correction's version", async () => {
    const user = userEvent.setup();
    const { handler, sent } = serve({ others: [invoice("i2", {
      period: "2020-04", lines: [line("a-down", -12_000), line("a-up", 12_000)],
      credit_notes: [note("n1", "CN-1"), note("n2", "CN-2", { issued_on: "2020-04-09" }), note("n3", "CN-3", { for_reversed_orders: true })],
    }), invoice("i3", { currency: "USD", lines: [line("a-usd", -500)] })] });
    renderApp("/finance/invoices?invoice=i1", meWith(...ALL), handler);
    await user.click((await section()).getByRole("button", { name: "Settle the difference" }));
    const form = within(await screen.findByRole("dialog", { name: "Settle EGP 120.00" }));
    await user.click(form.getByRole("button", { name: "Mark as settled" }));
    expect(form.getByText("Choose the credit note or the adjustment that settles it.")).toBeVisible();
    expect(sent).toEqual([]);
    await user.click(form.getByRole("combobox", { name: "Settled by" }));
    expect((await screen.findAllByRole("option")).slice(1).map((option) => option.textContent)).toEqual(["Credit note CN-1, EGP 120.00", "Adjustment of EGP -120.00 on Apr 2020"]);
    await user.keyboard("{Escape}");
    await chooseOption(user, form.getByRole("combobox", { name: "Settled by" }), "Credit note CN-1, EGP 120.00");
    await user.click(form.getByRole("button", { name: "Mark as settled" }));
    await waitFor(() => expect(sent).toEqual([["/api/finance/invoices/i1/correction/close/", { version: 5, outcome: "settled", credit_note: "n1" }]]));
  });

  it("too little invoiced is settled by an added amount only", async () => {
    const user = userEvent.setup();
    const { handler, sent } = serve({ row: correction(TOO_LITTLE), others: [invoice("i2", { period: "2020-04", lines: [line("a-down", -12_000), line("a-up", 12_000)], credit_notes: [note("n1", "CN-1")] })] });
    renderApp("/finance/invoices?invoice=i1", meWith(...ALL), handler);
    const block = await section();
    expect(block.getByText(/EGP 120.00 too little was invoiced/)).toBeVisible();
    await user.click(block.getByRole("button", { name: "Settle the difference" }));
    const form = within(await screen.findByRole("dialog", { name: "Settle EGP 120.00" }));
    await chooseOption(user, form.getByRole("combobox", { name: "Settled by" }), "Adjustment of EGP 120.00 on Apr 2020");
    await user.click(form.getByRole("button", { name: "Mark as settled" }));
    await waitFor(() => expect(sent[0]?.[1]).toEqual({ version: 5, outcome: "settled", adjustment: "a-up" }));
  });

  it("with nothing to choose it says what to make first, and a refusal is in plain words", async () => {
    const user = userEvent.setup();
    renderApp("/finance/invoices?invoice=i1", meWith(...ALL), serve({ answer: () => apiError(409, "correction_not_open") }).handler);
    const block = await section();
    await user.click(block.getByRole("button", { name: "Settle the difference" }));
    expect(await screen.findByText(/^There is nothing to choose yet\. Write a credit note on this invoice/)).toBeVisible();
    await user.keyboard("{Escape}");
    await user.click((await section()).getByRole("button", { name: "Leave it" }));
    const form = within(await screen.findByRole("dialog", { name: "Leave the difference as it is" }));
    await user.type(form.getByRole("textbox", { name: "Reason" }), "Agreed");
    await user.click(form.getByRole("button", { name: "Leave it as it is" }));
    expect(await form.findByText(/has been decided already, or it is gone/)).toBeVisible();
  });

  it("is left as it is only with a reason", async () => {
    const user = userEvent.setup();
    const { handler, sent } = serve();
    renderApp("/finance/invoices?invoice=i1", meWith(...ALL), handler);
    await user.click((await section()).getByRole("button", { name: "Leave it" }));
    const form = within(await screen.findByRole("dialog", { name: "Leave the difference as it is" }));
    await user.click(form.getByRole("button", { name: "Leave it as it is" }));
    expect(form.getByText("Give the reason.")).toBeVisible();
    await user.type(form.getByRole("textbox", { name: "Reason" }), " Agreed with the client ");
    await user.click(form.getByRole("button", { name: "Leave it as it is" }));
    await waitFor(() => expect(sent.map(([, body]) => body)).toEqual([{ version: 5, outcome: "dismissed", reason: "Agreed with the client" }]));
  });

  it("a reader decides nothing, and hidden figures are never zero", async () => {
    renderApp("/finance/invoices?invoice=i1", meWith("finance.view", "finance.manage"), serve({ row: correction({ figures: "hidden", invoiced: null, now: null, difference_minor: null, order_credits_minor: null, settled_minor: null }) }).handler);
    const block = await section();
    expect(block.getByText(/The figures show with access to the client's business numbers/)).toBeVisible();
    expect(block.queryByRole("table")).toBeNull();
    expect(block.queryByRole("button")).toBeNull();
    expect(block.queryByText(/EGP/)).toBeNull();
  });

  it("without finance.manage there is no button; a decided one says how", async () => {
    renderApp("/finance/invoices?invoice=i1", meWith(...READ), serve({ row: correction({ state: "settled", closed: { outcome: "settled", at: "2020-04-12T09:00:00Z", by: "u1", credit_note: { id: "n1", number: "CN-1", amount_minor: 12_000 }, adjustment: null, reason: null } }) }).handler);
    const block = await section();
    expect(block.getByText("Difference settled")).toBeVisible();
    expect(block.getByText(/Settled by credit note CN-1 \(EGP 120.00\)\./)).toBeVisible();
    expect(block.queryByRole("button")).toBeNull();
    expect(block.queryByText(/too much was invoiced/)).toBeNull();
  });
});

describe("the corrections waiting for a decision", () => {
  const listed = (n: number, patch: object = {}) => ({ ...correction(patch), id: `x${n}`, client: { ...CLIENT, name: `Demo Client ${n}` }, invoice: { id: `i${n}`, number: `INV-2020-000${n}`, status: "issued" }, period: "2020-02" });

  it("are listed above the invoices, and a press opens the invoice", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/finance/invoices", meWith(...READ), serve({ open: [listed(1), listed(2, TOO_LITTLE), listed(3, { difference_minor: null }), listed(4)], more: true }).handler);
    const block = within(await screen.findByRole("region", { name: /waiting for a decision: 4\+$/ }));
    expect(block.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
      "INV-2020-0001Demo Client 1Feb 2020EGP 120.00 too much", "INV-2020-0002Demo Client 2Feb 2020EGP 120.00 too little", "INV-2020-0003Demo Client 3Feb 2020Amount hidden",
    ]);
    await user.click(block.getByRole("button", { name: "Show all of them" }));
    expect(block.getAllByRole("listitem")).toHaveLength(4);
    await user.click(block.getByRole("button", { name: /INV-2020-0001/ }));
    expect(router.state.location.search).toBe("?invoice=i1");
  });

  it("show nothing when there are none", async () => {
    renderApp("/finance/invoices", meWith(...READ), serve().handler);
    await screen.findByRole("table", { name: "Invoices" });
    expect(screen.queryByText(/waiting for a decision/)).toBeNull();
  });
});

it("every sentence of the screen and of its refusals has its Arabic", () => {
  const files = ["src/features/finance/InvoiceCorrection.tsx", "src/features/finance/page/OpenCorrections.tsx"].map(readFrontendFile).join("\n");
  const code = files.replace(/^import .*$/gm, "").replace(/\/\*[\s\S]*?\*\//g, "").replace(/(className|id|aria-labelledby|variant|size|type|dir)="[^"]*"/g, "").replace(/className=\{[^}]*\}/g, "");
  const words = [...code.matchAll(/"([A-Z{][^"]*[a-z.}][^"]*)"/g)].map((match) => match[1]!);
  expect(words.length).toBeGreaterThan(35);
  const refusals = Object.entries(INVOICE_REFUSAL_TEXT).filter(([code]) => /^document_|^unknown_document$|^invalid_outcome$|^correction_/.test(code)).map(([, text]) => text);
  expect([...words, ...refusals].filter((text) => !Object.hasOwn(FINANCE_PAGE_AR, text) && !Object.hasOwn(BOARD_AR, text))).toEqual([]);
});
