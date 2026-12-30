import { api } from "@/lib/api/api";
import type { PeriodName, PeriodParams } from "@/lib/period";

/**
 * The Reports section's API (backend reports/views.py, docs/design/reports.md). Read only; one request per page. `null` is
 * "not known", never zero, and `why` in the same block says the reason. Every figure is the server's own: a page never adds two
 * currencies and never converts.
 */
export type ReportParams = PeriodParams & { client?: string };

export interface Span { name: PeriodName; from: string; to: string }
export interface ClientRef { id: string; name: string }
/**
 * The one client a report was asked for. `counted` false: it is in no company total but the money's (a trial, our own, or archived; the server
 * does not say which). `counted_from`: the day it went live. Neither is there on an older server, and then the page says nothing about it.
 */
export interface AskedClient extends ClientRef { counted?: boolean; counted_from?: string | null }
export interface Left { currency: string; amount_minor: number; exponent: number }
/** An amount in EGP, and beside it what has no exchange rate, per currency. */
export interface EgpAmount { amount_minor: number; without_rate: Left[] }
export interface ComparedAmount extends EgpAmount { previous_minor: number | null; change_bp: number | null }

export const INCOME_KINDS = ["upfront", "revenue_share", "khatwa_ai", "vstream", "other", "untagged"] as const;
export type IncomeKind = (typeof INCOME_KINDS)[number];

export interface ProfitMonth {
  month: string; complete: boolean; rates_missing: boolean;
  revenue_minor: number; expenses_minor: number; profit_minor: number; running_minor: number;
}
export interface CategoryCost {
  category: { id: string; slug: string | null; name: string; name_ar: string };
  amount_minor: number; currency: string; exponent: number; rows_without_rate: number;
}
interface PlainChange { amount_minor: number; previous_minor: number | null; change_bp: number | null }

export interface MoneyReport {
  currency: "EGP"; exponent: number;
  period: Span;
  compared_with: Span | null;
  client: AskedClient | null;
  months: string[];
  collected: ComparedAmount;
  invoiced: ComparedAmount;
  owed: EgpAmount & {
    as_of: string;
    overdue: EgpAmount & { invoices: number };
    ages: (EgpAmount & { age: "0_30" | "31_60" | "over_60"; invoices: number })[];
    latest: (EgpAmount & { invoice: string; client: ClientRef; days: number })[];
  };
  /** `collected_minor`: what the clients with a known number of students paid, and only they; `amount_minor` is that over `students`. */
  per_student: { amount_minor: number | null; collected_minor?: number | null; students: number | null; measured: number; clients: number };
  by_month: { month: string; invoiced: EgpAmount; collected: EgpAmount }[];
  by_kind: ({ month: string } & Record<IncomeKind, EgpAmount>)[];
  days_to_pay: { days: number | null; invoices: number; unpaid: number; by_client: { client: ClientRef; days: number; invoices: number }[] };
  /** One client has no profit of its own (`company_wide`): the expenses are the company's. */
  profit:
    | { why: null; cards: { expenses: PlainChange; profit: PlainChange }; rates_missing: boolean; by_month: ProfitMonth[]; expenses_by_category: CategoryCost[] }
    | { why: "company_wide"; cards: null; by_month: null; expenses_by_category: null };
  forecast: { why: string; months: null };
  by_client: (EgpAmount & { client: ClientRef; by_month: number[]; cost_minor: number | null; margin_bp: number | null; per_student_minor: number | null })[];
}

export const HEALTH_STATES = ["at_risk", "watch", "healthy", "not_measured"] as const;
export type HealthState = (typeof HEALTH_STATES)[number];
export const FEATURES = ["courses", "exams", "video_questions", "payments", "khatwa_ai"] as const;
export type Feature = (typeof FEATURES)[number];
export type HealthPart = "activity" | "growth" | "payment" | "features";
export type HealthReason = "no_report" | "no_students" | "active_fell" | "few_active" | "invoice_late" | "growing" | "steady";

export interface HealthRow {
  client: ClientRef; score: number | null; state: HealthState; points: Record<HealthPart, number | null>;
  /** The most urgent first. */
  reasons: HealthReason[];
  students: number | null; active_7d: number | null; active_30d: number | null; active_share_bp: number | null; growth_bp: number | null;
  last_report: string | null; features: Record<Feature, boolean | null>; ai_minutes_30d: number | null; days_late: number;
}
/** As of one day; every change is over the 30 days before it, whatever the period. */
export interface HealthReport {
  period: Span; as_of: string; client: AskedClient | null; measured: number; clients: number;
  counts: Record<HealthState, number>;
  rows: HealthRow[];
  totals: Record<"students" | "active_7d" | "active_30d" | "ai_minutes_30d", number | null>;
  by_month: ({ month: string } & Record<HealthState, number>)[];
  features: { used_by: Record<Feature, { clients: number; of: number }>; not_reported: string[] };
  rules: { points: Record<HealthPart, number>; healthy_from: number; watch_from: number };
}

export type Hidden = { hidden: true };
export type AttentionCode = "losing_students" | "invoice_late" | "no_report" | "backup";
export type AttentionItem = { count: number } & (
  | { code: "losing_students"; rows: { client: ClientRef; growth_bp: number }[] }
  | { code: "invoice_late"; rows: (EgpAmount & { invoice: string; client: ClientRef; days: number })[] }
  | { code: "no_report"; rows: { client: ClientRef; last_report: string | null }[] }
  | { code: "backup"; rows: { server: { id: string; label: string }; kind: string; last_ok_at: string | null }[] }
);
export interface OverviewMoney {
  hidden: false; currency: "EGP"; exponent: number;
  collected: ComparedAmount;
  /** null for one client: the expenses are the company's (`profit_why`). */
  expenses: PlainChange | null; profit: PlainChange | null; profit_why: "company_wide" | null;
  owed: EgpAmount & { overdue: EgpAmount & { invoices: number }; latest: (EgpAmount & { invoice: string; client: ClientRef; days: number })[] };
  recurring: EgpAmount & { kind: IncomeKind; month: string };
  by_month: { month: string; collected: EgpAmount; expenses_minor: number | null; profit_minor: number | null; rates_missing: boolean | null }[];
  by_kind: Record<IncomeKind, number>;
  by_client: { rows: { client: ClientRef; amount_minor: number; share_bp: number | null }[]; others: { clients: number; amount_minor: number }; top_share_bp: number | null };
}
/** The Khatwa AI service's money, in dollars. */
export interface OverviewAi { hidden: false; why: string | null; currency: string; exponent: number; incomplete: unknown[]; revenue_micro: number | null; cost_micro: number | null; profit_micro: number | null; margin_bp: number | null }
export interface OverviewReport {
  period: Span; compared_with: Span | null; client: AskedClient | null;
  clients: { count: number; reported_today: number; by_month: { month: string; clients: number }[] };
  students: {
    active_30d: number | null; active_7d: number | null; students: number | null; measured: number; clients: number;
    change: { clients: number; count: number | null; change_bp: number | null };
    by_week: { day: string; active_30d: number | null; active_7d: number | null; measured: number }[];
  };
  money: Hidden | OverviewMoney;
  khatwa_ai: Hidden | OverviewAi;
  /** Of today, whatever the period. `hidden`: what this person may not see, so an empty list is not "all is well". */
  attention: { as_of: string; hidden: ("money" | "client_health" | "backups")[]; items: AttentionItem[] };
  week: {
    from: string; to: string;
    collected: Hidden | (EgpAmount & { hidden: false; clients: number; rows: (EgpAmount & { client: ClientRef })[] });
    sales: Hidden | { hidden: false; demos_booked: number; won: number; lost: number };
    students: { change: number | null; clients: number; most: { client: ClientRef; change: number }[] };
    few_active: { client: ClientRef; active_share_bp: number }[];
  };
}

/** What a client brings and costs in Khatwa AI, in millionths of a dollar. */
export interface AiMoneyFigures {
  revenue_micro: number | null; azure_micro: number | null; server_micro: number | null; cost_micro: number | null; profit_micro: number | null; margin_bp: number | null;
  llm: { anthropic_micro?: number | null; deepseek_micro?: number | null; openai_micro?: number | null };
}
interface AiCount {
  count: number | null; previous: number | null;
  /** Of the `compared_clients` only, those that were live through both periods, so it can differ from what `count` and `previous` give. */
  change_bp: number | null; compared_clients?: number | null;
}
export interface AiReport {
  period: Span; compared_with: Span | null; client: AskedClient | null; subscribed: number; measured: number;
  minutes: AiCount; attempts: AiCount;
  students: { count: number | null; share_of_active_bp: number | null };
  score: { average: number | null; previous: number | null };
  /** Empty for a period over 92 days. */
  by_day: { day: string; minutes: number | null; attempts: number | null }[];
  by_month: { month: string; minutes: number | null; attempts: number | null; score: number | null }[];
  provider_cost_per_minute: { month: string; micro_usd: number | null }[];
  money: { why: string | null; currency: string; exponent: number; incomplete: string[]; totals: AiMoneyFigures | null; clients: Record<string, AiMoneyFigures> | null };
  /** Of today's cycle; those that run out first come first. */
  minutes_left: { why: string | null; clients: { client: ClientRef; used_ms: number; limit_ms: number; left_ms: number; renews_on: string; runs_out_on: string | null }[] | null };
  /** `counted` false: only its money is here, its numbers are null. */
  by_client: { client: ClientRef; counted?: boolean; subscribed: boolean; minutes: number | null; attempts: number | null; students: number | null; score: number | null; money: AiMoneyFigures | null }[];
  not_reported: string[];
}

/** What the sellers expect from some leads, in EGP; another currency stands beside it, for a lead has no rate. */
interface Worth { amount_minor: number; without_rate: Left[]; without_estimate: number }
interface SalesCount { count: number; previous: number | null; change_bp: number | null }
interface LeadGroup { name: string | null; count: number; share_bp: number | null; won: number; won_bp: number | null }
interface SourceFigures { count: number; demos: number; won: number; won_bp: number | null; days_to_win: number | null; collected_minor: number | null;
  /** Payments without an exchange rate, not in `collected_minor`; null when the money is hidden. An older server sends none. */
  without_rate?: Left[] | null }
export interface SalesReport {
  period: Span; compared_with: Span | null; scope: string;
  new: SalesCount; won: SalesCount;
  /** Won by now, of those that came in. */
  conversion: { won: number; of: number; bp: number | null; previous_bp: number | null };
  open: Worth & { count: number };
  new_by_month: { month: string; count: number; by_source: { source: string | null; count: number }[] }[];
  funnel: { stage: string; name: string; count: number; of_previous_bp: number | null }[];
  stage_days: { leads: number; days: number | null; stages: { stage: string; name: string; days: number | null }[] };
  /** `chance_bp` is measured, and null under `min_closed` ended leads. */
  forecast: { expected_minor: number | null; min_closed: number; stages: (Worth & { stage: string; name: string; count: number; chance_bp: number | null; closed: number; expected_minor: number | null })[] };
  stuck: Worth & { after_days: number; count: number; rows: { id: string; name: string; brand_name: string; stage: { slug: string; name: string }; days: number; amount_minor: number | null; currency: string | null; assignee: string | null }[] };
  lost: { count: number; reasons: { reason: string; name: string; count: number; share_bp: number | null; from_stages: { stage: string | null; count: number }[] }[] };
  packages: LeadGroup[];
  subjects: { rows: LeadGroup[]; others: { subjects: number; count: number; won: number; won_bp: number | null } };
  sources: { collected: { hidden: boolean }; rows: (SourceFigures & { source: string | null; name: string | null })[]; total: SourceFigures };
  not_recorded: string[];
}

export interface CrmActivityReport {
  period: Span; compared_with: Span | null; scope: string;
  calls: SalesCount;
  answered: { count: number; bp: number | null; previous_bp: number | null };
  first_response: { median_minutes: number | null; leads: number; not_contacted: number };
  overdue: { count: number };
  by_week: { from: string; calls: number; whatsapp: number; meetings: number }[];
  by_speed: { speed: string; leads: number; won: number; won_bp: number | null }[];
  /** `weekday` 0 is Monday. `answered_bp` is null under `min_calls` calls. */
  call_times: { min_calls: number; slot_hours: number; best: CallSlot | null; rows: CallSlot[] };
  contacts_to_win: { contacts: string; won: number }[];
  sellers: { seller: { id: string; name: string }; calls: number; answered_bp: number | null; whatsapp: number; demos: number; won: number; won_of_demos_bp: number | null; first_response_minutes: number | null; overdue: number }[];
  on_time: { month: string; due: number; on_time: number; bp: number | null }[];
  outcomes: { outcome: string; count: number; share_bp: number | null }[];
  demos: { month: string; booked: number; held: number }[];
}
interface CallSlot { weekday: number; hour: number; calls: number; answered_bp: number | null }

interface ServerRef { id: string; label: string }
export interface OperationsDeployments { hidden: false; worked: number; failed: number; success_bp: number | null; previous_bp: number | null; by_month: { month: string; worked: number; failed: number }[] }
export interface OperationsAlerts { hidden: false; count: number; previous: number | null; change_bp: number | null; open: number; by_kind: { kind: string; count: number; open: number }[] }
export interface OperationsReport {
  period: Span; compared_with: Span | null; client: ClientRef | null; servers: number; measured: number;
  uptime: {
    bp: number | null; previous_bp: number | null; down_minutes: number;
    /** Set only while the period is today and its checks (a UTC day) have not begun: when they do. */
    starts_at?: string | null;
    /** `days` is empty for a period over 92 days; a day that was not checked is null. */
    rows: { server: ServerRef; client: ClientRef | null; bp: number | null; down_minutes: number | null; days: (number | null)[] }[];
  };
  deployments: Hidden | OperationsDeployments;
  alerts: Hidden | OperationsAlerts;
  versions: { newest: string | null; on_newest: number; unknown: number; rows: { tag: string; published_at: string | null; servers: number }[]; pinned: { client: ClientRef; tag: string }[] };
  /** Now, whatever the period. `days` until the use passes `threshold_pct`. */
  disks: { server: ServerRef; used_bp: number | null; forecast: { threshold_pct: number; status: "passed" | "growing" | "not_growing" | "not_enough_data"; days: number | null; basis_days: number } }[];
  response: { month: string; ms: number | null }[];
  recovery: { month: string; minutes: number | null; outages: number }[];
}

/** A report of the library (Screen 82, docs/design/reports.md §9), as the server lists it for this reader. */
export interface LibraryReport {
  report: string;
  /** The page that shows it, by its place in the API. */
  page: string;
  name: { en: string; ar: string };
  /** False while its page has no data. */
  ready: boolean;
  can_export: boolean;
  /** The newest download by anybody; null for none. */
  last_exported_at: string | null;
}

const reportsApi = api.injectEndpoints({
  endpoints: (build) => ({
    getReportLibrary: build.query<{ results: LibraryReport[] }, void>({
      query: () => "reports/library/",
      providesTags: ["Me"],
      extraOptions: { silent: true },
    }),
    getCrmActivityReport: build.query<CrmActivityReport, ReportParams>({
      query: (params) => ({ url: "reports/crm-activity/", params }),
      providesTags: ["Prospects"],
      extraOptions: { silent: true },
    }),
    getOperationsReport: build.query<OperationsReport, ReportParams>({
      query: (params) => ({ url: "reports/operations/", params }),
      providesTags: ["Servers", "Deployments", "Alerts"],
      extraOptions: { silent: true },
    }),
    getSalesReport: build.query<SalesReport, ReportParams>({
      query: (params) => ({ url: "reports/sales/", params }),
      providesTags: ["Prospects", "Payments"],
      extraOptions: { silent: true },
    }),
    getAiReport: build.query<AiReport, ReportParams>({
      query: (params) => ({ url: "reports/khatwa-ai/", params }),
      providesTags: ["Clients"],
      extraOptions: { silent: true },
    }),
    getOverviewReport: build.query<OverviewReport, ReportParams>({
      query: (params) => ({ url: "reports/overview/", params }),
      providesTags: ["Clients", "Payments", "Expenses"],
      extraOptions: { silent: true },
    }),
    getMoneyReport: build.query<MoneyReport, ReportParams>({
      query: (params) => ({ url: "reports/money/", params }),
      providesTags: ["Payments", "Expenses"],
      extraOptions: { silent: true },
    }),
    getHealthReport: build.query<HealthReport, ReportParams>({
      query: (params) => ({ url: "reports/client-health/", params }),
      providesTags: ["Clients", "Payments"],
      extraOptions: { silent: true },
    }),
  }),
});

export const { useGetReportLibraryQuery, useGetAiReportQuery, useGetCrmActivityReportQuery, useGetHealthReportQuery, useGetMoneyReportQuery, useGetOperationsReportQuery, useGetOverviewReportQuery, useGetSalesReportQuery } = reportsApi;
