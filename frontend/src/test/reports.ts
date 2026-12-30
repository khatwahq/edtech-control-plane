import type { CrmActivityReport, OperationsReport, AiMoneyFigures, AiReport, EgpAmount, Feature, HealthReason, HealthReport, HealthRow, MoneyReport, OverviewMoney, OverviewReport, SalesReport, LibraryReport } from "@/features/reports/reportsApi";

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

const F: Feature[] = ["courses", "exams", "video_questions", "payments", "khatwa_ai"];
const healthRow = (id: string, name: string, score: number | null, students: number | null, week: number | null, month: number | null, growth: number | null, ago: number, used: string, minutes: number | null, late: number, reasons: HealthReason[]): HealthRow => ({
  client: client(id, name), score, state: score === null ? "not_measured" : score >= 75 ? "healthy" : score >= 55 ? "watch" : "at_risk",
  points: { activity: null, growth: null, payment: null, features: null }, reasons, students, active_7d: week, active_30d: month,
  active_share_bp: students && week !== null ? Math.round((week / students) * 10_000) : null, growth_bp: growth === null ? null : growth * 100, last_report: `2026-12-${27 - ago}`,
  features: Object.fromEntries(F.map((name, i) => [name, students === null ? null : used[i] === "1"])) as Record<Feature, boolean | null>, ai_minutes_30d: minutes, days_late: late,
});
export const HEALTH_REPORT: HealthReport = {
  period: { name: "this_month", from: "2026-12-01", to: "2026-12-27" }, as_of: "2026-12-27", client: null, measured: 9, clients: 11,
  counts: { at_risk: 2, watch: 2, healthy: 5, not_measured: 2 },
  rows: [
    healthRow("c15", "Sample Academy 15", 38, 540, 44, 150, -31, 0, "10000", 0, 0, ["active_fell", "few_active"]), healthRow("c12", "Sample Client 12", 46, 690, 96, 310, -18, 0, "11000", 0, 0, ["few_active"]),
    healthRow("c2", "Bluebird Tutors", 68, 2290, 735, 1260, 6, 0, "11111", 12580, 13, ["invoice_late", "growing"]), healthRow("c5", "Sample Client 05", 71, 310, 120, 210, 0, 0, "11000", 0, 0, ["steady"]),
    healthRow("c7", "Sample Client 07", 78, 260, 150, 205, 3, 0, "11001", 4560, 0, ["steady"]), healthRow("c8", "Sample Academy 07", 84, 1480, 610, 940, 4, 0, "11110", 0, 0, ["steady"]),
    healthRow("c1", "Sample Client 01", 86, 1120, 455, 720, 9, 0, "11010", 0, 0, ["growing"]), healthRow("c3", "Sample Client 03", 90, 820, 370, 560, 12, 0, "11111", 18020, 0, ["growing"]),
    healthRow("c14", "Sample Client 14", 92, 430, 190, 300, 15, 0, "11010", 0, 0, ["growing"]),
    healthRow("c9", "Sample Client 09", null, null, null, null, null, 9, "", null, 0, ["no_report"]), healthRow("c11", "Sample Client 11", null, null, null, null, null, 8, "", null, 0, ["no_report"]),
  ],
  totals: { students: 7940, active_7d: 2770, active_30d: 4655, ai_minutes_30d: 35160 },
  by_month: ([[4, 1, 0], [4, 1, 0], [5, 1, 1], [5, 2, 0], [5, 2, 1], [5, 2, 2]] as const).map(([healthy, watch, at_risk], i) => ({ month: REPORT_MONTHS[i]!, healthy, watch, at_risk, not_measured: i > 3 ? 2 : 0 })),
  features: { used_by: { courses: { clients: 9, of: 9 }, exams: { clients: 8, of: 9 }, video_questions: { clients: 3, of: 9 }, payments: { clients: 5, of: 9 }, khatwa_ai: { clients: 3, of: 9 } }, not_reported: ["codes", "community", "parents", "certificates"] },
  rules: { points: { activity: 40, growth: 25, payment: 20, features: 15 }, healthy_from: 75, watch_from: 55 },
};

const PROFIT = MONEY_REPORT.profit.by_month!;
export const OVERVIEW_MONEY: OverviewMoney = {
  hidden: false, currency: "EGP", exponent: 2, collected: MONEY_REPORT.collected,
  expenses: { amount_minor: 1433600, previous_minor: 1315000, change_bp: 902 }, profit: { amount_minor: 2416400, previous_minor: 1790000, change_bp: 3499 }, profit_why: null,
  owed: { ...egp(4150), overdue: MONEY_REPORT.owed.overdue, latest: MONEY_REPORT.owed.latest },
  recurring: { kind: "revenue_share", month: "2026-12", ...egp(6900) },
  by_month: REPORT_MONTHS.map((month, i) => ({ month, collected: egp(COLLECTED[i]!), expenses_minor: PROFIT[i]!.expenses_minor, profit_minor: PROFIT[i]!.profit_minor, rates_missing: false })),
  by_kind: { upfront: 10200000, revenue_share: 1840000, khatwa_ai: 965000, vstream: 0, other: 560000, untagged: 0 },
  by_client: {
    rows: ([["c14", "Sample Client 14", 30000, 2211], ["c1", "Sample Client 01", 22600, 1666], ["c7", "Sample Client 07", 16500, 1216], ["c5", "Sample Client 05", 16500, 1216], ["c2", "Bluebird Tutors", 15000, 1106]] as const)
      .map(([id, name, pounds, share_bp]) => ({ client: client(id, name), amount_minor: pounds * 100, share_bp })),
    others: { clients: 6, amount_minor: 3505000 }, top_share_bp: 5093,
  },
};
const WEEKS: [string, number, number][] = [["2026-11-08", 4120, 2410], ["2026-11-15", 4190, 2480], ["2026-11-22", 4260, 2390], ["2026-11-29", 4350, 2560], ["2026-12-06", 4400, 2600], ["2026-12-13", 4480, 2710], ["2026-12-20", 4570, 2690], ["2026-12-27", 4655, 2770]];
export const OVERVIEW_REPORT: OverviewReport = {
  period: MONEY_REPORT.period, compared_with: MONEY_REPORT.compared_with, client: null,
  clients: { count: 11, reported_today: 9, by_month: [5, 6, 7, 8, 9, 11].map((clients, i) => ({ month: REPORT_MONTHS[i]!, clients })) },
  students: { active_30d: 4655, active_7d: 2770, students: 7940, measured: 9, clients: 11, change: { clients: 9, count: 305, change_bp: 700 }, by_week: WEEKS.map(([day, active_30d, active_7d]) => ({ day, active_30d, active_7d, measured: 9 })) },
  money: OVERVIEW_MONEY,
  khatwa_ai: { hidden: false, why: null, currency: "USD", exponent: 6, incomplete: [], revenue_micro: 950_000_000, cost_micro: 257_000_000, profit_micro: 693_000_000, margin_bp: 7295 },
  attention: {
    as_of: "2026-12-27", hidden: [],
    items: [
      { code: "losing_students", count: 1, rows: [{ client: client("c15", "Sample Academy 15"), growth_bp: -3100 }] },
      { code: "invoice_late", count: 1, rows: MONEY_REPORT.owed.latest },
      { code: "no_report", count: 2, rows: [{ client: client("c9", "Sample Client 09"), last_report: "2026-12-18" }, { client: client("c11", "Sample Client 11"), last_report: "2026-12-19" }] },
      { code: "backup", count: 1, rows: [{ server: { id: "s1", label: "sample-live-03" }, kind: "backup_stale", last_ok_at: "2026-12-25T02:00:00Z" }] },
    ],
  },
  week: {
    from: "2026-12-21", to: "2026-12-27",
    collected: { hidden: false, ...egp(30000), clients: 1, rows: [{ client: client("c14", "Sample Client 14"), ...egp(30000) }] },
    sales: { hidden: false, demos_booked: 2, won: 0, lost: 0 },
    students: { change: 85, clients: 9, most: [{ client: client("c14", "Sample Client 14"), change: 40 }, { client: client("c3", "Sample Client 03"), change: 25 }] },
    few_active: [{ client: client("c12", "Sample Client 12"), active_share_bp: 1391 }],
  },
};

const aiMoney = (azure: number, deepseek: number, server: number, revenue: number): AiMoneyFigures => {
  const cost = azure + deepseek + server;
  return { revenue_micro: revenue * 1e6, azure_micro: azure * 1e6, server_micro: server * 1e6, cost_micro: cost * 1e6, profit_micro: (revenue - cost) * 1e6, margin_bp: Math.round(((revenue - cost) / revenue) * 10_000), llm: { anthropic_micro: 0, deepseek_micro: deepseek * 1e6 } };
};
const DAILY = [315, 307, 262, 197, 349, 381, 397, 385, 350, 305, 224, 408, 434, 424, 442, 412, 335, 247, 456, 477, 487, 467, 437, 357, 276, 286, 390];
const AI_CLIENTS: [string, string, number, number, number, number, AiMoneyFigures][] = [
  ["c2", "Bluebird Tutors", 7420, 44520, 610, 73, aiMoney(161, 14, 12, 400)], ["c3", "Sample Client 03", 1980, 11880, 240, 70, aiMoney(43, 4, 8, 400)], ["c7", "Sample Client 07", 440, 2640, 70, 68, aiMoney(10, 1, 4, 150)],
];
// far ahead, for the page compares it with today
const left = (id: string, name: string, minutes: number, limit: number, runs_out_on: string | null) => ({ client: client(id, name), limit_ms: limit * 60_000, left_ms: minutes * 60_000, used_ms: (limit - minutes) * 60_000, renews_on: "2027-01-10", runs_out_on });
export const AI_REPORT: AiReport = {
  period: MONEY_REPORT.period, compared_with: MONEY_REPORT.compared_with, client: null, subscribed: 3, measured: 3,
  minutes: { count: 9840, previous: 8340, change_bp: 1799 }, attempts: { count: 59040, previous: 50034, change_bp: 1800 },
  students: { count: 920, share_of_active_bp: 2706 }, score: { average: 72, previous: 69 },
  by_day: DAILY.map((minutes, i) => ({ day: `2026-12-${String(i + 1).padStart(2, "0")}`, minutes, attempts: minutes * 6 })),
  by_month: ([[null, null], [null, null], [5200, 61], [7100, 65], [9300, 69], [9840, 72]] as const).map(([minutes, score], i) => ({ month: REPORT_MONTHS[i]!, minutes, attempts: minutes === null ? null : minutes * 6, score })),
  provider_cost_per_minute: [3.4, 3.2, 3.0, 2.9, 2.7, 2.6].map((cents, i) => ({ month: REPORT_MONTHS[i]!, micro_usd: Math.round(cents * 10_000) })),
  money: { why: null, currency: "USD", exponent: 6, incomplete: [], totals: aiMoney(214, 19, 24, 950), clients: Object.fromEntries(AI_CLIENTS.map((row) => [row[0], row[6]])) },
  minutes_left: { why: null, clients: [left("c2", "Bluebird Tutors", 2580, 10000, "2099-01-04"), left("c3", "Sample Client 03", 8020, 10000, null), left("c7", "Sample Client 07", 4560, 5000, null)] },
  by_client: AI_CLIENTS.map(([id, name, minutes, attempts, students, score, money]) => ({ client: client(id, name), subscribed: true, minutes, attempts, students, score, money })),
  not_reported: ["exam_scores_with_and_without", "score_distribution", "recordings_per_student"],
};

const LEAD_STAGES = [["new", "New"], ["contacted", "Contacted"], ["demo_scheduled", "Demo booked"], ["offer_sent", "Offer sent"]] as const;
const pounds = (amount: number, without_estimate = 0) => ({ amount_minor: amount * 100, without_rate: [], without_estimate });
const stuckLead = (n: string, brand_name: string, stage: number, days: number, amount: number, seller: number) => ({ id: `l${n}`, name: `Sample Prospect ${n}`, brand_name, stage: { slug: LEAD_STAGES[stage]![0], name: LEAD_STAGES[stage]![1] }, days, amount_minor: amount * 100, currency: "EGP", assignee: `Sample Seller ${seller}` });
const ended = (reason: string, name: string, share_bp: number, from: [number, number][]) => ({ reason, name, count: from.reduce((sum, [, n]) => sum + n, 0), share_bp, from_stages: from.map(([stage, count]) => ({ stage: LEAD_STAGES[stage]![0], count })) });
const group = (name: string | null, count: number, won: number) => ({ name, count, share_bp: Math.round((count * 10_000) / 64), won, won_bp: Math.round((won * 10_000) / count) });
const source = (slug: string, name: string, count: number, demos: number, won: number, days_to_win: number, paid: number) => ({ source: slug, name, count, demos, won, won_bp: Math.round((won * 10_000) / count), days_to_win, collected_minor: paid * 100 });
/** The library (Screen 82) as an Owner gets it: names and order are the server's. */
export const LIBRARY: LibraryReport[] = ([
  ["overview", "overview", "Manager summary", "ملخص المدير"], ["money", "money", "Collections and invoices", "التحصيل والفواتير"], ["profit", "money", "Profit and loss", "الأرباح والخسائر"],
  ["client_value", "money", "Value of each client", "قيمة كل عميل"], ["client_health", "client-health", "Client health", "صحة العملاء"], ["learning", "learning", "Students and learning", "الطلاب والتعلّم"],
  ["khatwa_ai", "khatwa-ai", "Khatwa AI use and margin", "استخدام وهامش Khatwa AI"], ["sales", "sales", "CRM sales", "مبيعات CRM"], ["crm_activity", "crm-activity", "CRM follow-up", "متابعة CRM"],
  ["operations", "operations", "Servers and deployments", "السيرفرات والنشر"],
] as const).map(([report, page, en, ar]) => ({ report, page, name: { en, ar }, ready: report !== "learning", can_export: report !== "learning", last_exported_at: null }));

export const SALES_REPORT: SalesReport = {
  period: { name: "custom", from: "2026-07-01", to: "2026-12-27" }, compared_with: { name: "custom", from: "2026-01-02", to: "2026-06-30" }, scope: "all",
  new: { count: 64, previous: 57, change_bp: 1228 }, won: { count: 9, previous: 7, change_bp: 2857 }, conversion: { won: 9, of: 64, bp: 1406, previous_bp: 1228 },
  open: { count: 16, ...pounds(480000) },
  new_by_month: [[2, 3, 1, 0], [2, 4, 2, 2], [3, 4, 2, 0], [3, 5, 2, 2], [4, 5, 2, 0], [4, 6, 3, 3]].map((counts, i) => ({
    month: REPORT_MONTHS[i]!, count: counts.reduce((sum, one) => sum + one, 0),
    by_source: ["referral", "facebook", "whatsapp", "event"].flatMap((slug, n) => (counts[n] ? [{ source: slug, count: counts[n]! }] : [])),
  })),
  funnel: ([["new", "New", 64, null], ["contacted", "Contacted", 58, 9063], ["demo_scheduled", "Demo booked", 31, 5345], ["offer_sent", "Offer sent", 19, 6129], ["converted", "Converted", 9, 4737]] as const).map(([stage, name, count, of_previous_bp]) => ({ stage, name, count, of_previous_bp })),
  stage_days: { leads: 9, days: 23, stages: LEAD_STAGES.map(([stage, name], i) => ({ stage, name, days: [1, 6, 5, 11][i]! })) },
  forecast: { expected_minor: 14500000, min_closed: 10, stages: LEAD_STAGES.map(([stage, name], i) => ({ stage, name, count: [4, 5, 4, 3][i]!, ...pounds([90000, 130000, 140000, 120000][i]!), chance_bp: [500, 1500, 3500, 6000][i]!, closed: 48, expected_minor: [450000, 1950000, 4900000, 7200000][i]! })) },
  stuck: { after_days: 14, count: 4, ...pounds(145000), rows: [stuckLead("04", "Sample Academy 03", 3, 24, 45000, 1), stuckLead("11", "Sample Centre 02", 3, 19, 40000, 2), stuckLead("09", "Sample Tutors 04", 2, 17, 35000, 1), stuckLead("13", "Sample School 06", 1, 15, 25000, 3)] },
  lost: { count: 14, reasons: [ended("price", "Price", 4286, [[1, 1], [2, 1], [3, 4]]), ended("chose_other_provider", "Chose another provider", 2857, [[2, 2], [3, 2]]), ended("no_response", "No response", 2143, [[1, 3]]), ended("not_a_fit", "Not a fit", 714, [[2, 1]])] },
  packages: [group("Lifetime", 37, 7), group("Monthly", 17, 2), group(null, 10, 0)],
  subjects: { rows: [group("English", 24, 5), group("Maths", 18, 2), group("Science", 12, 1)], others: { subjects: 3, count: 10, won: 1, won_bp: 1000 } },
  sources: { collected: { hidden: false }, rows: [source("facebook", "Facebook", 27, 11, 2, 34, 27000), source("referral", "Referral", 18, 11, 5, 18, 52000), source("whatsapp", "WhatsApp", 12, 6, 1, 26, 16500), source("event", "Event", 7, 3, 1, 21, 15000)], total: { count: 64, demos: 31, won: 9, won_bp: 1406, days_to_win: 23, collected_minor: 11050000 } },
  not_recorded: ["student_count", "source_spend"],
};

const CALL_SHARES: [number, number[]][] = [[5, [44, 52, 58, 63, 71, 66]], [6, [48, 55, 60, 68, 76, 70]], [0, [40, 49, 54, 61, 74, 72]], [1, [46, 50, 57, 66, 78, 69]], [2, [42, 47, 55, 60, 69, 64]], [3, [38, 45, 49, 52, 55, 48]]];
const seller = (n: number, calls: number, answered: number, whatsapp: number, demos: number, won: number, won_of_demos_bp: number, first_response_minutes: number, overdue: number) => ({ seller: { id: `u${n}`, name: `Sample Seller ${n}` }, calls, answered_bp: answered * 100, whatsapp, demos, won, won_of_demos_bp, first_response_minutes, overdue });
export const CRM_ACTIVITY_REPORT: CrmActivityReport = {
  period: SALES_REPORT.period, compared_with: SALES_REPORT.compared_with, scope: "all",
  calls: { count: 518, previous: 439, change_bp: 1800 }, answered: { count: 321, bp: 6197, previous_bp: 5900 }, first_response: { median_minutes: 210, leads: 64, not_contacted: 0 }, overdue: { count: 9 },
  by_week: [["2026-11-07", 16, 8, 1], ["2026-11-14", 18, 10, 1], ["2026-11-21", 20, 9, 2], ["2026-11-28", 17, 12, 1], ["2026-12-05", 22, 13, 2], ["2026-12-12", 24, 14, 2], ["2026-12-19", 19, 11, 1], ["2026-12-26", 26, 16, 3]].map(([from, calls, whatsapp, meetings]) => ({ from: String(from), calls: Number(calls), whatsapp: Number(whatsapp), meetings: Number(meetings) })),
  by_speed: [{ speed: "under_1h", leads: 14, won: 4, won_bp: 2857 }, { speed: "1h_to_24h", leads: 28, won: 4, won_bp: 1429 }, { speed: "over_24h", leads: 22, won: 1, won_bp: 455 }],
  call_times: { min_calls: 5, slot_hours: 2, best: { weekday: 1, hour: 18, calls: 14, answered_bp: 7800 }, rows: CALL_SHARES.flatMap(([weekday, shares]) => shares.map((share, i) => ({ weekday, hour: 10 + i * 2, calls: 14, answered_bp: share * 100 }))) },
  contacts_to_win: [["0", 0], ["1_2", 0], ["3_4", 2], ["5_6", 4], ["7_plus", 3]].map(([contacts, won]) => ({ contacts: String(contacts), won: Number(won) })),
  sellers: [seller(1, 248, 66, 112, 15, 5, 3333, 246, 3), seller(2, 176, 61, 70, 10, 3, 3000, 132, 2), seller(3, 94, 52, 38, 6, 1, 1667, 540, 4)],
  on_time: [82, 79, 74, 71, 76, 84].map((share, i) => ({ month: REPORT_MONTHS[i]!, due: 50, on_time: share / 2, bp: share * 100 })),
  outcomes: [["no_answer", 150], ["interested", 141], ["call_back_later", 118], ["not_interested", 49], ["busy", 47], ["wrong_number", 13]].map(([outcome, count]) => ({ outcome: String(outcome), count: Number(count), share_bp: Math.round((Number(count) * 10_000) / 518) })),
  demos: [[3, 2], [4, 3], [5, 4], [5, 4], [6, 5], [8, 6]].map(([booked, held], i) => ({ month: REPORT_MONTHS[i]!, booked: booked!, held: held! })),
};

const upRow = (label: string, name: string | null, bp: number | null, down: number | null, bad?: number) => ({ server: { id: label, label }, client: name === null ? null : client(label, name), bp, down_minutes: down, days: Array.from({ length: 27 }, (_, day) => (bp === null ? null : day === bad ? 9720 : 10_000)) });
const disk = (label: string, used_bp: number | null, status: "passed" | "growing" | "not_growing" | "not_enough_data", days: number | null = null) => ({ server: { id: label, label }, used_bp, forecast: { threshold_pct: 80, status, days, basis_days: 30 } });
export const OPERATIONS_REPORT: OperationsReport = {
  period: MONEY_REPORT.period, compared_with: MONEY_REPORT.compared_with, client: null, servers: 8, measured: 7,
  uptime: { bp: 9992, previous_bp: 9985, down_minutes: 35, rows: [upRow("srv-bluebird", "Bluebird Tutors", 10_000, 0), upRow("srv-sample-01", "Sample Client 01", 10_000, 0), upRow("srv-sample-07", "Sample Academy 07", 9999, 4, 11), upRow("srv-sample-03", "Sample Client 03", 10_000, 0), upRow("srv-sample-12", "Sample Client 12", 9993, 26, 11), upRow("srv-sample-15", "Sample Academy 15", 9999, 5, 11), upRow("srv-staging", null, null, null), upRow("srv-khatwa-ai", "Khatwa AI", 10_000, 0)] },
  deployments: { hidden: false, worked: 22, failed: 1, success_bp: 9565, previous_bp: 8750, by_month: [[3, 1], [5, 0], [4, 1], [6, 0], [7, 1], [22, 1]].map(([worked, failed], i) => ({ month: REPORT_MONTHS[i]!, worked: worked!, failed: failed! })) },
  alerts: { hidden: false, count: 10, previous: 13, change_bp: -2308, open: 1, by_kind: [{ kind: "backup.stale", count: 4, open: 1 }, { kind: "health.down", count: 3, open: 0 }, { kind: "rule.disk", count: 2, open: 0 }, { kind: "deploy.failed", count: 1, open: 0 }] },
  versions: { newest: "v1.4.0", on_newest: 5, unknown: 0, rows: [{ tag: "v1.4.0", published_at: "2026-12-20T09:00:00Z", servers: 5 }, { tag: "v1.3.2", published_at: "2026-12-02T09:00:00Z", servers: 2 }, { tag: "v1.3.0", published_at: "2026-11-12T09:00:00Z", servers: 1 }], pinned: [{ client: client("c9", "Sample Client 09"), tag: "v1.3.0" }] },
  disks: [disk("srv-sample-12", 8600, "passed"), disk("srv-bluebird", 7400, "growing", 21), disk("srv-sample-01", 5800, "not_growing"), disk("srv-sample-07", 5100, "not_growing"), disk("srv-khatwa-ai", 4400, "not_growing"), disk("srv-sample-03", 3900, "not_growing"), disk("srv-sample-15", 2200, "not_enough_data"), disk("srv-staging", null, "not_enough_data")],
  response: [420, 405, 390, 410, 360, 310].map((ms, i) => ({ month: REPORT_MONTHS[i]!, ms })),
  recovery: [42, 31, 55, 18, 14, 12].map((minutes, i) => ({ month: REPORT_MONTHS[i]!, minutes, outages: 3 })),
};
