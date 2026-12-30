import type { EgpAmount, MoneyReport } from "@/features/reports/reportsApi";

/** The made-up numbers of the Reports boards (Screens 75 to 84), as the server answers them. Not real clients. */
const egp = (pounds: number, without_rate: EgpAmount["without_rate"] = []): EgpAmount => ({ amount_minor: Math.round(pounds * 100), without_rate });
export const REPORT_MONTHS = ["2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12"];
const client = (id: string, name: string) => ({ id, name });
const INVOICED = [14000, 22500, 11300, 20100, 31050, 42650];
const COLLECTED = [14000, 22500, 9500, 20100, 31050, 38500];
const SPENT = [6700, 7200, 12350, 10316, 13150, 14336];
const KINDS = [[10000, 1900, 900, 1200], [18000, 2500, 1100, 900], [3900, 2800, 1500, 1300], [14650, 3100, 1750, 600], [24450, 3600, 2100, 900], [31000, 4500, 2300, 700]];
const CLIENTS: [string, string, number[], number | null, number | null, number | null][] = [
  ["c14", "Sample Client 14", [0, 0, 0, 0, 0, 30000], 1150, 96, 69.8], ["c1", "Sample Client 01", [2000, 3000, 3000, 3500, 4900, 6200], 3400, 85, 20.2],
  ["c7", "Sample Client 07", [0, 15000, 1500, 0, 0, 0], 1900, 88, 63.5], ["c5", "Sample Client 05", [12000, 4500, 0, 0, 0, 0], null, null, 53.2],
  ["c2", "Bluebird Tutors", [0, 0, 0, 0, 15000, 0], 7900, 47, 6.6], ["c12", "Sample Client 12", [0, 0, 0, 12000, 0, 0], null, null, 17.4],
  ["c3", "Sample Client 03", [0, 0, 0, 2600, 9000, 0], 2350, 80, 14.1], ["c8", "Sample Academy 07", [0, 0, 0, 2000, 2150, 2300], null, null, 4.4],
  ["c15", "Sample Academy 15", [0, 0, 5000, 0, 0, 0], 3300, 34, 9.3], ["c9", "Sample Client 09", [0, 0, 0, 0, 0, 0], 300, null, null],
];
let running = 0;

export const MONEY_REPORT: MoneyReport = {
  currency: "EGP", exponent: 2, client: null, months: REPORT_MONTHS,
  period: { name: "this_month", from: "2026-12-01", to: "2026-12-27" }, compared_with: { name: "this_month", from: "2026-11-01", to: "2026-11-27" },
  collected: { ...egp(38500), previous_minor: 3105000, change_bp: 2400 }, invoiced: { ...egp(42650), previous_minor: 3105000, change_bp: 3736 },
  owed: {
    ...egp(4150), as_of: "2026-12-27", overdue: { ...egp(1850), invoices: 1 },
    ages: [{ age: "0_30", invoices: 1, ...egp(1850) }, { age: "31_60", invoices: 0, ...egp(0) }, { age: "over_60", invoices: 0, ...egp(0) }],
    latest: [{ invoice: "INV-0021", client: client("c2", "Bluebird Tutors"), days: 13, ...egp(1850) }],
  },
  per_student: { amount_minor: 485, collected_minor: 3_850_000, students: 7940, measured: 9, clients: 11 },
  by_month: REPORT_MONTHS.map((month, i) => ({ month, invoiced: egp(INVOICED[i]!), collected: egp(COLLECTED[i]!) })),
  by_kind: REPORT_MONTHS.map((month, i) => ({ month, upfront: egp(KINDS[i]![0]!), revenue_share: egp(KINDS[i]![1]!), khatwa_ai: egp(KINDS[i]![2]!), vstream: egp(0), other: egp(KINDS[i]![3]!), untagged: egp(0) })),
  days_to_pay: { days: 7, invoices: 14, unpaid: 2, by_client: [["c2", "Bluebird Tutors", 19], ["c12", "Sample Client 12", 11], ["c1", "Sample Client 01", 6], ["c8", "Sample Academy 07", 4], ["c3", "Sample Client 03", 3], ["c14", "Sample Client 14", 1]].map(([id, name, days]) => ({ client: client(String(id), String(name)), days: Number(days), invoices: 2 })) },
  profit: {
    why: null, rates_missing: false,
    cards: { expenses: { amount_minor: 1433600, previous_minor: 1315000, change_bp: 902 }, profit: { amount_minor: 2416400, previous_minor: 1790000, change_bp: 3499 } },
    by_month: REPORT_MONTHS.map((month, i) => {
      const profit = (COLLECTED[i]! - SPENT[i]!) * 100;
      running += profit;
      return { month, complete: i < 5, rates_missing: false, revenue_minor: COLLECTED[i]! * 100, expenses_minor: SPENT[i]! * 100, profit_minor: profit, running_minor: running };
    }),
    expenses_by_category: [["salaries", "Team and freelance", "الفريق والفريلانس", 4800], ["servers", "Servers", "السيرفرات", 4310], ["ai", "AI providers", "مزودين الـ AI", 1920], ["marketing", "Marketing", "تسويق", 1600], ["tools", "Tools", "أدوات", 1106], ["domains", "Domains", "دومينات", 600]]
      .map(([slug, name, ar, pounds]) => ({ category: { id: String(slug), slug: String(slug), name: String(name), name_ar: String(ar) }, amount_minor: Number(pounds) * 100, currency: "EGP", exponent: 2, rows_without_rate: 0 })),
  },
  forecast: { why: "no_instalments_recorded", months: null },
  by_client: CLIENTS.map(([id, name, months, cost, margin, student]) => ({ client: client(id, name), by_month: months.map((pounds) => pounds * 100), ...egp(months.reduce((sum, one) => sum + one, 0)), cost_minor: cost === null ? null : cost * 100, margin_bp: margin === null ? null : margin * 100, per_student_minor: student === null ? null : Math.round(student * 100) })),
};
