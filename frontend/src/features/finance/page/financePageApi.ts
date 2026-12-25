import { api } from "@/lib/api/api";

import type { Contract, Invoice, Payment } from "../financeApi";

/**
 * The Finance page's own reads (backend finance/share_overview_views.py, contract_list.py, payment_list.py): the four
 * figures, the contracts and payments of every client, and our share of each client's sales. Every status, sum and
 * comparison is the API's; the page adds and converts nothing. An amount the reader may not see says `amounts: "hidden"`.
 */
export interface Money { currency: string; exponent: number; amount_minor: number }

export interface ShareCounts { total: number; reconciled: number; needs_review: number; pending: number; not_reported: number }

export interface ShareTotal {
  currency: string; exponent: number; sales_paid_minor: number; sales_reversed_minor: number; sales_left_out: number;
  /** null: it is owed but cannot be worked out; never zero. */
  share_minor: number | null;
  source: "billed" | "estimated" | null;
  billed_minor: number; estimated_minor: number;
  /** What the rate was applied to; "8% of X" prints this, not the sales. */
  base_minor: number | null;
  /** null when no single rate explains the amount. */
  rate_bp: number | null;
  incomplete_clients: number;
}

export interface Overview {
  collected: {
    month: string; from: string; to: string;
    /** The same days of the month before, unless `whole_month`. */
    compared_with: { basis: string; month: string; from: string; to: string; whole_month: boolean };
    currencies: (Money & { previous_minor: number; change_bp: number | null })[];
  };
  /** `overdue` is a part of `due`: the two are never added. */
  owed: { amounts: "hidden" | "shown"; currencies?: {
    currency: string; exponent: number;
    due: { amount_minor: number | null; invoices: number };
    overdue: { amount_minor: number | null; invoices: number; oldest_days: number };
  }[] };
  revenue_share: { amounts: "hidden" } | { amounts: "shown"; month: string; clients: ShareCounts; currencies: ShareTotal[] };
}

export interface ShareRow {
  client: { id: string; name: string; slug: string };
  sales: { currency: string; exponent: number; paid_minor: number; reversed_minor: number }[];
  totals_received_at: string | null;
  totals_final: boolean | null;
  reconciliation: "matched" | "mismatch" | "pending" | "no_report";
  gap: { currency: string; exponent: number; amount_minor: number }[] | null;
  share: { source: "billed" | "estimated"; currency: string | null; exponent: number | null; amount_minor: number | null; base_minor: number | null; rate_bp: number | null; reasons: string[]; incomplete: boolean; invoice: { id: string; number: string } | null; corrected: boolean };
}

export type RevenueShare = { amounts: "hidden" } | {
  amounts: "shown"; month: string; closed: boolean; clients: ShareCounts; totals: ShareTotal[]; results: ShareRow[];
  series: { currency: string; exponent: number; points: { month: string; share_minor: number | null; source: "billed" | "estimated" | null; billed_minor: number; estimated_minor: number; incomplete_clients: number }[] }[];
};

export type ContractStatus = "active" | "awaiting_first_payment" | "draft" | "ended";

export interface ListedContract extends Contract {
  status: ContractStatus;
  /** What the status could not know, as codes. */
  status_notes: string[];
  current: {
    version: number; plan: string; currency: string; value_minor: number | null; value_kind: "upfront" | "base_fee" | null;
    value_currency: string | null; value_exponent: number | null; billing_period: string; starts_on: string; signed_on: string | null; ends_on: string | null;
  } | null;
}

export interface ContractList {
  results: ListedContract[]; more: boolean; total: number; plans: string[];
  /** Those awaiting their first payment are inside `active`. */
  counts: { all: number; active: number; draft: number; ended: number; awaiting_first_payment: number };
}

export interface OpenInvoice {
  id: string; number: string; period: string; due_on: string | null; days_overdue: number; currency: string; exponent: number;
  settlement: string; open_minor: number | null; exact: boolean | null;
}

/** The parameters that hold something: an empty one is left out (the API reads an empty client as an error). */
const given = (params: object) => Object.fromEntries(Object.entries(params).filter(([, value]) => value !== undefined && value !== "" && value !== 0));
const silent = { extraOptions: { silent: true } } as const;

export const financePageApi = api.injectEndpoints({
  endpoints: (build) => ({
    getFinanceOverview: build.query<Overview, void>({
      query: () => "finance/overview/",
      providesTags: ["Payments", "Invoices", "Contracts"],
      ...silent,
    }),
    getContractList: build.query<ContractList, { status: string; plan: string; search: string; offset: number }>({
      query: (params) => ({ url: "finance/contracts/", params: given(params) }),
      providesTags: ["Contracts", "Payments"], // "awaiting first payment" follows the payments
      ...silent,
    }),
    getPaymentList: build.query<{ results: Payment[]; more: boolean; total: number }, { search: string; offset: number }>({
      query: (params) => ({ url: "finance/payments/", params: given(params) }),
      providesTags: ["Payments"],
      ...silent,
    }),
    getInvoiceList: build.query<{ results: Invoice[]; more: boolean }, void>({
      query: () => "finance/invoices/",
      providesTags: ["Invoices"],
      ...silent,
    }),
    getRevenueShare: build.query<RevenueShare, void>({
      query: () => "finance/revenue-share/",
      providesTags: ["Invoices", "Contracts"],
      ...silent,
    }),
    getOpenInvoices: build.query<{ results: OpenInvoice[] }, { clientId: string; currency: string; amount_minor?: number }>({
      query: ({ clientId, ...params }) => ({ url: `finance/clients/${encodeURIComponent(clientId)}/open-invoices/`, params: given(params) }),
      providesTags: ["Invoices", "Payments"],
      ...silent,
    }),
    /** A closed month's draft (finance.manage, a fresh code). */
    buildInvoice: build.mutation<Invoice, { client: string; period: string }>({
      query: (body) => ({ url: "finance/invoices/", method: "POST", body }),
      invalidatesTags: (_result, error) => (error ? [] : ["Invoices", "Alerts"]),
      ...silent,
    }),
    /** Says which invoice a payment pays: a person's act, never a guess (finance.record_payment, a fresh code). */
    linkPayment: build.mutation<Payment, { id: string; invoice: string; amount_minor: number }>({
      query: ({ id, ...body }) => ({ url: `finance/payments/${encodeURIComponent(id)}/allocations/`, method: "POST", body }),
      invalidatesTags: ["Payments", "Invoices", "Alerts"],
      ...silent,
    }),
    unlinkPayment: build.mutation<Payment, { id: string; reason: string }>({
      query: ({ id, ...body }) => ({ url: `finance/allocations/${encodeURIComponent(id)}/cancel/`, method: "POST", body }),
      invalidatesTags: ["Payments", "Invoices", "Alerts"],
      ...silent,
    }),
  }),
});

export const {
  useGetFinanceOverviewQuery, useGetContractListQuery, useGetPaymentListQuery, useGetInvoiceListQuery, useGetRevenueShareQuery, useGetOpenInvoicesQuery,
  useBuildInvoiceMutation, useLinkPaymentMutation, useUnlinkPaymentMutation,
} = financePageApi;
