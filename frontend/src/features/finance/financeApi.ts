import { api } from "@/lib/api/api";
import type { ApiError } from "@/lib/api/errors";

/**
 * The finance API the F5b screens use (backend finance/views.py, finance/invoice_views.py): a client's contracts with
 * their versions and commission terms, a new contract or version (append-only, never edited), and the finance
 * Settings. Read with finance.view or finance.manage; every write needs finance.manage and a fresh step-up
 * (finance.contract, finance.settings), which the base query asks for. Amounts are whole minor units and rates whole
 * basis points, as the API sends them; nothing here has a default rate (design/finance.md §3.3).
 */

/** A student band (§11.1): from this many students, the whole base at this rate; a null rate is negotiated per contract. */
export interface Band {
  from_students: number;
  rate_bp: number | null;
}

export type CommissionModel = "student_band" | "flat" | "hybrid" | "percent" | "tiered";

/** A contract version's commission terms, as stored (tiered: retired, still readable). */
export interface CommissionTerms {
  model: CommissionModel;
  rate_bp: number | null;
  tiers: { from_minor: number; rate_bp: number }[] | null;
  bands: Band[] | null;
  minimum_minor: number | null;
  cap_minor: number | null;
  base: string;
  currency: string;
  /** Every number the model needs is set; without it there is no commission line. */
  has_rate: boolean;
}

export interface ContractVersion {
  id: string;
  version: number;
  starts_on: string;
  /** Derived: the day before the next version starts, else the contract's end; null: open-ended. */
  ends_on: string | null;
  plan: string;
  package: string | null;
  base_fee_minor: number | null;
  currency: string;
  billing_period: string;
  payment_terms_days: number | null;
  signed_on: string | null;
  created_at: string;
  commission_terms: CommissionTerms | null;
}

export interface Contract {
  id: string;
  client: { id: string; name: string; slug: string };
  number: string;
  ends_on: string | null;
  end_reason: string;
  ended_at: string | null;
  version: number;
  created_at: string;
  versions: ContractVersion[];
}

/** The Settings' default commission terms: a model and any of its numbers (what is not set stays null). */
export interface DefaultTerms {
  model: Exclude<CommissionModel, "tiered">;
  rate_bp: number | null;
  minimum_minor: number | null;
  bands: Band[] | null;
  currency: string | null;
}

export type CountSource = "active_30d" | "students_total";

export interface FinanceSettings {
  commission_terms: DefaultTerms | null;
  student_count_source: CountSource | null;
  payment_terms_days: number;
  overdue_proposal_days: number;
  version: number;
  updated_at: string;
}

export type SettingsChange = Partial<Pick<FinanceSettings, "commission_terms" | "student_count_source" | "payment_terms_days" | "overdue_proposal_days">>;

/** The commission terms a new version is given: the body (custom), or none. */
export interface TermsInput {
  model: Exclude<CommissionModel, "tiered">;
  rate_bp: number | null;
  minimum_minor: number | null;
  bands: Band[] | null;
  base: "paid_orders";
  currency: string;
}

export interface VersionInput {
  starts_on: string;
  plan: string;
  base_fee_minor: number | null;
  currency: string;
  billing_period: "month";
  signed_on: string | null;
}

/** How a new version's commission terms are chosen: copied from the Settings, given here, or none. */
export interface TermsChoice {
  commission_from_settings?: true;
  commission_terms?: TermsInput;
}

const write = <T extends "Contracts" | "FinanceSettings">(tag: T) => ({
  extraOptions: { silent: true },
  invalidatesTags: (_result: unknown, error: ApiError | undefined) => (error ? [] : [tag]),
});

export const financeApi = api.injectEndpoints({
  endpoints: (build) => ({
    getContracts: build.query<{ results: Contract[] }, { client?: string }>({
      query: ({ client }) => ({ url: "finance/contracts/", params: client ? { client } : undefined }),
      providesTags: ["Contracts"],
      extraOptions: { silent: true },
    }),
    createContract: build.mutation<Contract, { client: string; number: string; first_version: VersionInput } & TermsChoice>({
      query: (body) => ({ url: "finance/contracts/", method: "POST", body }),
      ...write("Contracts"),
    }),
    addContractVersion: build.mutation<Contract, { id: string; version: number } & VersionInput & TermsChoice>({
      query: ({ id, ...body }) => ({ url: `finance/contracts/${encodeURIComponent(id)}/versions/`, method: "POST", body }),
      ...write("Contracts"),
    }),
    getFinanceSettings: build.query<FinanceSettings, void>({
      query: () => "finance/settings/",
      providesTags: ["FinanceSettings"],
      extraOptions: { silent: true },
    }),
    updateFinanceSettings: build.mutation<FinanceSettings, { version: number } & SettingsChange>({
      query: (body) => ({ url: "finance/settings/", method: "PATCH", body }),
      ...write("FinanceSettings"),
    }),
  }),
});

export const {
  useGetContractsQuery, useCreateContractMutation, useAddContractVersionMutation, useGetFinanceSettingsQuery,
  useLazyGetFinanceSettingsQuery, useUpdateFinanceSettingsMutation,
} = financeApi;

/** A client's contracts page (Finance > Contracts > the client). */
export function clientContractsPath(clientId: string): string {
  return `/finance/contracts/${encodeURIComponent(clientId)}`;
}

/**
 * Conflicting monthly reports (FQ12, decision 44; backend finance/conflicts.py). Read with `finance.view`; the totals
 * are a client's sales and come only with `clients.business_metrics` too (`totals_visible`). Resolving needs
 * `finance.manage` and a fresh step-up (`finance.report_resolve`), which the base query asks for on its 403.
 */

/** One total of a report: integers of minor units per currency and method, never a float. */
export interface ReportTotal {
  currency: string;
  method: string;
  paid_count: number;
  paid_minor: number;
  exponent: number;
}

export interface ConflictSide {
  id: string;
  state: string;
  server: string;
  received_at: string;
  signed_by: string;
  payload_sha256: string;
  totals?: ReportTotal[];
}

export interface Conflict {
  /** The id of the report kept for the version: the screen's id. */
  id: string;
  client: { id: string; name: string; slug: string };
  period: string;
  report_version: number;
  state: "open" | "resolved";
  /** The conflict's version, for the optimistic check of a resolution. */
  version: number;
  /** A higher version of the month is held: only "keep" is left. */
  newer_version: number | null;
  /** The kept report was rejected for a candidate: the report that now counts. */
  replaced_by: string | null;
  /** An issued invoice of the month exists: a resolution never changes it. */
  invoiced: boolean;
  totals_visible: boolean;
  kept: ConflictSide;
  candidates: ConflictSide[];
}

export const KEPT = "kept";

const conflictPathId = (value: string) => encodeURIComponent(value);

export const conflictApi = api.injectEndpoints({
  endpoints: (build) => ({
    getConflict: build.query<Conflict, string>({
      query: (conflictId) => `finance/conflicts/${conflictPathId(conflictId)}/`,
      providesTags: ["FinanceConflicts"],
    }),
    /** `choice`: "kept" or a candidate's id; on the conflict's version (409 `stale_version` if it moved). */
    resolveConflict: build.mutation<Conflict, { id: string; choice: string; version: number }>({
      query: ({ id: conflictId, ...body }) => ({ url: `finance/conflicts/${conflictPathId(conflictId)}/resolve/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error: ApiError | undefined) =>
        error && error.code !== "stale_version" && error.code !== "conflict_closed" ? [] : ["FinanceConflicts", "Alerts"],
    }),
  }),
});

export const { useGetConflictQuery, useResolveConflictMutation } = conflictApi;

/**
 * The revenue dashboard (design/finance.md §6; backend finance/revenue.py). Read with `finance.revenue` AND
 * `clients.business_metrics`. The cost, the margin and the per-provider cost come only with `servers.costs` as well:
 * without it the answer has no such field at all (`columns` is `["revenue"]`), so the page never hides a number it
 * was given. Amounts are integers of minor units per currency; two currencies are never added.
 */
export interface Amount {
  currency: string;
  amount_minor: number;
  exponent: number;
}

/** A month's margin: in the client's revenue currency, converted with the month's rate entered by hand when needed. */
export type Margin =
  | { state: "ok"; currency: string; amount_minor: number; cost_minor: number; converted: boolean }
  | { state: "no_rate"; currency: string; missing: string[] }
  | { state: "several_currencies" };

export interface RevenueCell {
  month: string;
  revenue: Amount[];
  cost?: Amount[];
  margin?: Margin | null;
}

export interface RevenueRow {
  /** null: the unassigned row (inventory servers' cost; only with servers.costs). */
  client: { id: string; name: string } | null;
  months: RevenueCell[];
  revenue_total: Amount[];
  cost_total?: Amount[];
}

export interface MonthAmounts {
  month: string;
  amounts: Amount[];
}

export interface Revenue {
  months: string[];
  columns: ("revenue" | "cost" | "margin")[];
  /** Always false until payments are linked to invoices: paid and outstanding are not shown apart. */
  payments_linked: boolean;
  clients: RevenueRow[];
  fleet: { revenue: MonthAmounts[]; cost?: MonthAmounts[] };
  providers?: { provider: string; months: MonthAmounts[]; total: Amount[] }[];
}

/** A month's exchange rate (backend finance/fx.py): how many `to_currency` one `from_currency` buys, a decimal string. */
export interface FxRate {
  id: string;
  month: string;
  from_currency: string;
  to_currency: string;
  rate: string;
  source_note: string;
  entered_by: { id: string; name: string };
  entered_at: string;
  /** The newest rate of its month and pair: the one the dashboard uses. */
  current: boolean;
}

export interface FxRateInput {
  month: string;
  from_currency: string;
  to_currency: string;
  rate: string;
  source_note: string;
  /** The id of the current rate of the month and pair this one replaces; null when there is none. */
  replaces: string | null;
}

export const revenueApi = api.injectEndpoints({
  endpoints: (build) => ({
    getRevenue: build.query<Revenue, void>({
      query: () => "finance/revenue/",
      providesTags: ["FxRates"],
      extraOptions: { silent: true },
    }),
    getFxRates: build.query<{ results: FxRate[]; more: boolean }, void>({
      query: () => "finance/fx-rates/",
      providesTags: ["FxRates"],
      extraOptions: { silent: true },
    }),
    /** finance.manage, with a fresh step-up (finance.fx) the base query asks for on its 403. */
    createFxRate: build.mutation<FxRate, FxRateInput>({
      query: (body) => ({ url: "finance/fx-rates/", method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error: ApiError | undefined) => (error && error.code !== "stale_version" ? [] : ["FxRates"]),
    }),
  }),
});

export const { useGetRevenueQuery, useGetFxRatesQuery, useCreateFxRateMutation } = revenueApi;
