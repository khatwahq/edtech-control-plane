import type { Invoice, Payment } from "./financeApi";
import { balanceOf, netPaid, overdueOf, upfrontOf } from "./moneyTotals";

const CLIENT = { id: "c1", name: "Demo", slug: "demo" };
const pay = (patch: Partial<Payment>): Payment => ({
  id: "p", client: CLIENT, kind: "payment", method: "cash", amount_minor: 1000, currency: "XXX", exponent: 2, received_on: "2026-12-01", reference: null, note: "",
  reverses: null, reversed_by: null, reason: "", duplicate_confirmed: false, duplicate_reason: null, recorded_by: "u", recorded_at: "2026-12-01T10:00:00Z", ...patch,
});
const inv = (patch: Partial<Invoice>): Invoice => ({
  id: "i", client: CLIENT, contract_version: "v", period: "2026-12", period_start: "2026-12-01", period_end: "2026-12-31", number: "N", status: "issued", currency: "XXX",
  exponent: 2, subtotal_minor: 500, total_minor: 500, commission: "none", commission_notes: [], report: null, newer_data: false, edited_at: null, built_at: null,
  issued_on: null, due_on: null, payment_terms_days: null, days_overdue: 0, snapshot_sha256: null, voided_at: null, void_reason: null, void_reason_code: null,
  version: 1, lines: [], credit_notes: [], ...patch,
});

describe("netPaid", () => {
  it("adds payments, takes refunds off, and counts a reversed row and its reversal for nothing", () => {
    const rows = [pay({ id: "a", amount_minor: 3000 }), pay({ id: "b", kind: "refund", amount_minor: 500 }),
      pay({ id: "c", amount_minor: 700, reversed_by: "d" }), pay({ id: "d", kind: "reversal", amount_minor: 700, reverses: "c" })];
    expect(netPaid(rows, "XXX", false)).toEqual({ minor: 2500, mixed: false, complete: true });
  });

  it("never adds another currency (it says so), and says when older rows were held back", () => {
    expect(netPaid([pay({ amount_minor: 100 }), pay({ currency: "USD", amount_minor: 9000 })], "XXX", true)).toEqual({ minor: 100, mixed: true, complete: false });
  });
});

describe("balanceOf: the upfront total minus payments, and nothing else", () => {
  it("subtracts what was paid", () => {
    expect(balanceOf(3000, { minor: 1000, mixed: false, complete: true })).toBe(2000);
    expect(balanceOf(3000, { minor: 3500, mixed: false, complete: true })).toBe(-500);
  });

  it("is null without an upfront total, with another currency paid, or with payments held back", () => {
    expect(balanceOf(null, { minor: 0, mixed: false, complete: true })).toBeNull();
    expect(balanceOf(3000, { minor: 0, mixed: true, complete: true })).toBeNull();
    expect(balanceOf(3000, { minor: 0, mixed: false, complete: false })).toBeNull();
  });
});

describe("overdueOf", () => {
  it("sums the overdue totals and finds the longest delay; a hidden total makes the sum unknown", () => {
    const rows = [inv({ status: "overdue", total_minor: 100, days_overdue: 4 }), inv({ status: "overdue", total_minor: 250, days_overdue: 13 }), inv({ total_minor: 999 })];
    expect(overdueOf(rows, "XXX")).toEqual({ count: 2, minor: 350, days: 13, mixed: false });
    expect(overdueOf([...rows, inv({ status: "overdue", total_minor: null, days_overdue: 1 })], "XXX").minor).toBeNull();
    expect(overdueOf([inv({ status: "overdue", currency: "USD" })], "XXX").mixed).toBe(true);
  });
});

describe("upfrontOf: the stated upfront value, never the base fee", () => {
  const version = (patch: Record<string, unknown>) => ({ id: "v", version: 1, starts_on: "2026-01-01", ends_on: null, plan: "P", package: null, base_fee_minor: 999, currency: "XXX",
    billing_period: "month", payment_terms_days: null, signed_on: null, created_at: "", commission_terms: null, ...patch });
  const contract = (versions: unknown[]) => ({ id: "k", client: CLIENT, number: "A", ends_on: null, end_reason: "", ended_at: null, version: 1, created_at: "", commission: "shown", versions }) as never;

  it("is the newest version that states one; a later version that states none keeps it", () => {
    expect(upfrontOf([contract([version({ upfront_minor: 3000 }), version({ version: 2, upfront_minor: null })])], "XXX")).toBe(3000);
    expect(upfrontOf([contract([version({ upfront_minor: 3000 }), version({ version: 2, upfront_minor: 4000 })])], "XXX")).toBe(4000);
  });

  it("sums contracts, and is unknown (null) without a stated value, even with a base fee", () => {
    expect(upfrontOf([contract([version({ upfront_minor: 100 })]), contract([version({ upfront_minor: 50 })])], "XXX")).toBe(150);
    expect(upfrontOf([contract([version({})])], "XXX")).toBeNull();
    expect(upfrontOf([contract([version({ upfront_minor: 100 }), version({ version: 2, currency: "USD" })])], "USD")).toBeNull();
    expect(upfrontOf([], "XXX")).toBeNull();
  });
});
