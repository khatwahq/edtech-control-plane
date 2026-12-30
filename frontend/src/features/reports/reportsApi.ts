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

const reportsApi = api.injectEndpoints({
  endpoints: (build) => ({
    getMoneyReport: build.query<MoneyReport, ReportParams>({
      query: (params) => ({ url: "reports/money/", params }),
      providesTags: ["Payments", "Expenses"],
      extraOptions: { silent: true },
    }),
  }),
});

export const { useGetMoneyReportQuery } = reportsApi;
