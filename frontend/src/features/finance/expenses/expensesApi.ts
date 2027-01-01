import { api } from "@/lib/api/api";
import type { ApiError } from "@/lib/api/errors";
import type { PeriodParams } from "@/lib/period";

/**
 * The expense API (backend expenses/views.py, ledger_views.py): the vendor register, the expense categories, the
 * ledger and its report. Reading needs finance.expenses.view or finance.expenses.manage; every write needs manage and a
 * fresh step-up (finance.expenses), which the base query asks for on its 403. Amounts are whole minor units of their
 * own currency; two currencies are never added. Every figure in pounds (`converted`) is the API's own, at the rate stored
 * on each expense: a screen shows it and never converts. Nothing is edited or deleted: a vendor or a
 * category that is no longer used is switched off, and an expense is undone by a reversal row.
 */
export const EXPENSE_VIEWERS = ["finance.expenses.view", "finance.expenses.manage"];
export const EXPENSE_MANAGE = "finance.expenses.manage";

export type Service = "lms" | "khatwa_ai" | "vstream";
export const SERVICES: Service[] = ["lms", "khatwa_ai", "vstream"];

export interface ExpenseCategory {
  id: string;
  /** The fixed name of a seeded category, so a screen can translate it; null for one a person added. */
  slug: string | null;
  name: string;
  name_ar: string;
  active: boolean;
  version: number;
}

/** How a vendor bills. Only "prepaid" has no due day; only "yearly" has a due month. */
export type Billing = "subscription" | "prepaid" | "postpaid" | "yearly";
export interface StaffRef { id: string; name: string }
/** What a vendor is expected to take next: an estimate, its last expense's own amount and currency. */
export interface ExpectedAmount { amount_minor: number; currency: string; exponent: number; estimated_from: "last_expense" }

/** The two cards over the vendor list. Amounts are estimates, added per currency and never across two. */
export interface VendorsDue {
  subscriptions_due: {
    until: string; count: number; vendors: { id: string; name: string; next_due: string }[];
    expected: { amount_minor: number; currency: string; exponent: number }[];
    /** how many of them have no expense yet, so no estimate */
    without_estimate: number;
    /** the estimates as one EGP total, each at the rate stored on the expense it comes from; without_rate: left out for having none */
    converted: ExpenseMoney & { without_rate: number };
  };
  next_one: { vendor: { id: string; name: string }; billing: Billing; next_due: string; expected_amount: ExpectedAmount | null; /** the estimate in EGP; null without a stored rate */ converted: ExpenseMoney | null } | null;
}

/** The figures of one month or of the whole period. services + untagged revenue - shared expenses = profit. */
export interface ProfitFigures {
  revenue_minor: number; expenses_minor: number; profit_minor: number;
  /** null when the revenue is not above zero */
  margin_bps: number | null;
  services: Record<Service, { revenue_minor: number; expenses_minor: number; profit_minor: number }>;
  /** Money received that no service is named on. */
  untagged_revenue_minor: number;
  /** Expenses no service carries, as a positive number. */
  shared_expenses_minor: number;
}
interface RateRows {
  rows_converted: number; rows_without_rate: number;
  totals_without_rate: { month: string; rows: number; currency: string; amount_minor: number; exponent: number }[];
}
/** Profit and loss (backend: finance/profit-and-loss/). Only the block in pounds is read here. */
export interface ProfitAndLoss {
  period: { name: string; from: string; to: string };
  /** What a reader must know about the figures. no_expenses_recorded: the service has revenue but no recorded cost. */
  notes: ({ code: "no_expenses_recorded"; service: Service } | { code: "untagged_revenue" })[];
  converted: {
    currency: string;
    total: ProfitFigures & { rates_missing: boolean };
    by_month: (ProfitFigures & { month: string; complete: boolean; rates_missing: boolean })[];
    revenue_rows: RateRows; expense_rows: RateRows;
  };
}

export interface Vendor {
  id: string;
  name: string;
  purpose: string;
  category: ExpenseCategory | null;
  currency: string | null;
  paid_from: string;
  service: Service | null;
  note: string;
  billing: Billing | null;
  due_day: number | null;
  due_month: number | null;
  owner: StaffRef | null;
  /** The currencies of its bills so far: its next bill, and its own currency, may be one of them that the list hides since. Absent from an older server. */
  billed_in?: string[];
  /** The next day it is due: the cycle after once this one's expense is recorded. */
  next_due: string | null;
  /** The first day whose payment counts for next_due, and the due date after it: a payment on or after the first moves the reminder to the second. */
  cycle_starts: string | null;
  following_due: string | null;
  last_expense: { id: string; spent_on: string; amount_minor: number; currency: string; exponent: number } | null;
  expected_amount: ExpectedAmount | null;
  active: boolean;
  version: number;
}

export interface AllocationLine {
  client: { id: string; name: string; slug: string } | null;
  service: Service | null;
  amount_minor: number;
}

/** Proof kept with an expense. The API stores no file name and serves the file as a download only. */
export interface Receipt {
  id: string; type: "pdf" | "png" | "jpg" | "webp"; size: number; added_at: string;
  withdrawn: boolean; withdrawn_reason: string;
}

export interface Expense {
  id: string;
  /** The number people use for it ("EXP-0043"). */
  number: string;
  kind: "expense" | "reversal";
  spent_on: string;
  vendor: { id: string; name: string };
  category: ExpenseCategory;
  amount_minor: number;
  currency: string;
  exponent: number;
  /** How many `fx_currency` one unit of `currency` bought, as typed (a decimal string). */
  fx_rate: string | null;
  fx_currency: string | null;
  /** The amount in EGP at that rate; null without a rate to EGP. Positive on a reversal too: `kind` gives the direction. */
  converted: ExpenseMoney | null;
  paid_from: string;
  recurring: boolean;
  cycle: "monthly" | "yearly" | null;
  note: string;
  company_wide: boolean;
  allocations: AllocationLine[];
  reverses: string | null;
  reversed_by: string | null;
  reason: string;
  receipts?: Receipt[];
  recorded_by: string;
  recorded_at: string;
}

export interface ExpenseMoney {
  currency: string;
  amount_minor: number;
  exponent: number;
}

export interface ExpenseReport {
  period: { name: string; from: string; to: string };
  totals: ExpenseMoney[];
  /** One EGP total at the stored rates. Rows without a rate are left out of it, and their net amounts are in totals_without_rate. */
  converted: ExpenseMoney & { rows_converted: number; rows_without_rate: number; totals_without_rate: ExpenseMoney[] };
  /** What the recurring expenses cost a month, in EGP: a charge paid again counts once, a yearly one over twelve months. */
  recurring: ExpenseMoney & { rows_without_rate: number };
  /** One EGP row per group, the largest first. */
  by_category_converted: (ExpenseMoney & { category: Pick<ExpenseCategory, "id" | "slug" | "name" | "name_ar">; rows_without_rate: number })[];
  by_vendor_converted: (ExpenseMoney & { vendor: { id: string; name: string }; rows_without_rate: number })[];
  by_month: (ExpenseMoney & { month: string })[];
  by_category: (ExpenseMoney & { category: Pick<ExpenseCategory, "id" | "slug" | "name" | "name_ar"> })[];
  by_vendor: (ExpenseMoney & { vendor: { id: string; name: string } })[];
  by_client: (ExpenseMoney & { client: { id: string; name: string; slug: string } | null })[];
  by_service: (ExpenseMoney & { service: Service | null })[];
}

export interface ExpenseFilters extends PeriodParams {
  vendor?: string;
  category?: string;
  client?: string;
  service?: Service;
  recurring?: "true" | "false";
  /** The exact label of the card or account. */
  paid_from?: string;
}

export interface ExpenseInput {
  spent_on: string;
  vendor: string;
  category?: string | null;
  amount_minor: number;
  currency: string;
  fx_rate?: string | null;
  fx_currency?: string;
  paid_from?: string;
  recurring?: boolean;
  cycle?: string;
  note?: string;
  allocations?: { client?: string | null; service?: Service | ""; amount_minor: number }[];
}

export interface VendorInput {
  name?: string;
  purpose?: string;
  category?: string | null;
  currency?: string;
  paid_from?: string;
  service?: Service | "" | null;
  note?: string;
  billing?: Billing | null;
  due_day?: number | null;
  due_month?: number | null;
  owner?: string | null;
  active?: boolean;
  version?: number;
}

export interface CategoryInput {
  name?: string;
  name_ar?: string;
  active?: boolean;
  version?: number;
}

type Page<T> = { results: T[]; more: boolean };
const stale = (error: ApiError | undefined) => !error || error.code === "stale_version";

export const expensesApi = api.injectEndpoints({
  endpoints: (build) => ({
    getExpenses: build.query<Page<Expense>, ExpenseFilters | void>({
      // every page (200 rows each): the list shows, counts and filters the whole period
      queryFn: async (params, _api, _extra, baseQuery) => {
        const rows = new Map<string, Expense>(); // by id: a row recorded between two reads moves the pages
        for (let offset = 0; ; ) {
          const answer = await baseQuery({ url: "finance/expenses/", params: offset ? { ...params, offset } : params || undefined });
          if (answer.error) return { error: answer.error };
          const page = answer.data as Page<Expense>;
          for (const row of page.results) rows.set(row.id, row);
          offset += page.results.length;
          if (!page.more || page.results.length === 0) return { data: { results: [...rows.values()], more: page.more } };
        }
      },
      providesTags: ["Expenses"],
      extraOptions: { silent: true },
    }),
    getExpense: build.query<Expense, string>({
      query: (id) => `finance/expenses/${encodeURIComponent(id)}/`,
      providesTags: ["Expenses"],
      extraOptions: { silent: true },
    }),
    getExpenseReport: build.query<ExpenseReport, ExpenseFilters | void>({
      query: (params) => ({ url: "finance/expense-report/", params: params || undefined }),
      providesTags: ["Expenses"],
      extraOptions: { silent: true },
    }),
    getProfitAndLoss: build.query<ProfitAndLoss, PeriodParams>({
      query: (params) => ({ url: "finance/profit-and-loss/", params }),
      providesTags: ["Expenses", "Payments"],
      extraOptions: { silent: true },
    }),
    recordExpense: build.mutation<Expense, ExpenseInput>({
      query: (body) => ({ url: "finance/expenses/", method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error ? [] : ["Expenses"]),
    }),
    reverseExpense: build.mutation<Expense, { id: string; reason: string }>({
      query: ({ id, reason }) => ({ url: `finance/expenses/${encodeURIComponent(id)}/reverse/`, method: "POST", body: { reason } }),
      extraOptions: { silent: true },
      // already reversed by someone else: reloaded too, so the list shows the reversal
      invalidatesTags: (_result, error) => (error && error.code !== "already_reversed" ? [] : ["Expenses"]),
    }),
    addReceipt: build.mutation<Receipt, { id: string; file: File }>({
      query: ({ id, file }) => {
        const body = new FormData();
        body.append("file", file);
        return { url: `finance/expenses/${encodeURIComponent(id)}/receipts/`, method: "POST", body };
      },
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error && error.code !== "receipt_repeated" && error.code !== "too_many_receipts" ? [] : ["Expenses"]),
    }),
    withdrawReceipt: build.mutation<Receipt, { id: string; receipt: string; reason: string }>({
      query: ({ id, receipt, reason }) => ({ url: `finance/expenses/${encodeURIComponent(id)}/receipts/${encodeURIComponent(receipt)}/withdraw/`, method: "POST", body: { reason } }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error && error.code !== "already_withdrawn" ? [] : ["Expenses"]),
    }),
    getVendors: build.query<Page<Vendor>, { active?: boolean } | void>({
      query: (params) => ({ url: "finance/vendors/", params: params || undefined }),
      providesTags: ["ExpenseVendors", "Expenses"], // an expense moves the vendor's next due day
      extraOptions: { silent: true },
    }),
    getVendorsDue: build.query<VendorsDue, void>({
      query: () => "finance/vendors/due/",
      providesTags: ["ExpenseVendors", "Expenses"],
      extraOptions: { silent: true },
    }),
    /** Who can be a vendor's owner (finance.expenses.manage). */
    getVendorOwners: build.query<{ results: StaffRef[] }, void>({
      query: () => "finance/vendor-owners/",
      extraOptions: { silent: true },
    }),
    createVendor: build.mutation<Vendor, VendorInput>({
      query: (body) => ({ url: "finance/vendors/", method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error ? [] : ["ExpenseVendors"]),
    }),
    updateVendor: build.mutation<Vendor, { id: string } & VendorInput>({
      query: ({ id, ...body }) => ({ url: `finance/vendors/${encodeURIComponent(id)}/`, method: "PATCH", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (stale(error) ? ["ExpenseVendors"] : []),
    }),
    getExpenseCategories: build.query<Page<ExpenseCategory>, { active?: boolean } | void>({
      query: (params) => ({ url: "finance/expense-categories/", params: params || undefined }),
      providesTags: ["ExpenseCategories"],
      extraOptions: { silent: true },
    }),
    createExpenseCategory: build.mutation<ExpenseCategory, CategoryInput>({
      query: (body) => ({ url: "finance/expense-categories/", method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error ? [] : ["ExpenseCategories"]),
    }),
    updateExpenseCategory: build.mutation<ExpenseCategory, { id: string } & CategoryInput>({
      query: ({ id, ...body }) => ({ url: `finance/expense-categories/${encodeURIComponent(id)}/`, method: "PATCH", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (stale(error) ? ["ExpenseCategories", "ExpenseVendors", "Expenses"] : []),
    }),
  }),
});

export const {
  useGetExpensesQuery, useGetExpenseQuery, useGetExpenseReportQuery, useGetProfitAndLossQuery, useRecordExpenseMutation, useReverseExpenseMutation, useAddReceiptMutation, useWithdrawReceiptMutation,
  useGetVendorsQuery, useGetVendorsDueQuery, useGetVendorOwnersQuery, useCreateVendorMutation, useUpdateVendorMutation,
  useGetExpenseCategoriesQuery, useCreateExpenseCategoryMutation, useUpdateExpenseCategoryMutation,
} = expensesApi;
