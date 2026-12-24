import type { Invoice, Payment } from "./financeApi";
import { balanceOf, netPaid, overdueOf, revenueShareOf } from "./moneyTotals";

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
const line = (kind: "base_fee" | "commission", amount_minor: number | null) => ({ position: 1, kind, description: "", amount_minor, basis: null, adjustment: null });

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

describe("overdueOf and revenueShareOf", () => {
  it("sums the overdue totals and finds the longest delay; a hidden total makes the sum unknown", () => {
    const rows = [inv({ status: "overdue", total_minor: 100, days_overdue: 4 }), inv({ status: "overdue", total_minor: 250, days_overdue: 13 }), inv({ total_minor: 999 })];
    expect(overdueOf(rows, "XXX")).toEqual({ count: 2, minor: 350, days: 13, mixed: false });
    expect(overdueOf([...rows, inv({ status: "overdue", total_minor: null, days_overdue: 1 })], "XXX").minor).toBeNull();
    expect(overdueOf([inv({ status: "overdue", currency: "USD" })], "XXX").mixed).toBe(true);
  });

  it("takes the commission lines of the newest non-void invoice that has one; hidden amounts stay unknown", () => {
    const rows = [
      inv({ id: "old", period: "2026-11", lines: [line("commission", 100)] }),
      inv({ id: "new", period: "2026-12", lines: [line("base_fee", 5), line("commission", 230)] }),
      inv({ id: "void", period: "2027-01", status: "void", lines: [line("commission", 1)] }),
      inv({ id: "none", period: "2027-02", lines: [line("base_fee", 9)] }),
    ];
    const found = revenueShareOf(rows);
    expect(found?.invoice.id).toBe("new");
    expect(found?.minor).toBe(230);
    expect(revenueShareOf([inv({ lines: [line("commission", null)] })])?.minor).toBeNull();
    expect(revenueShareOf([inv({ lines: [line("base_fee", 1)] })])).toBeNull();
  });
});
