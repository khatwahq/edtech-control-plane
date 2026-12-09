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
