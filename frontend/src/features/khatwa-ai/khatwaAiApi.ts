import { api } from "@/lib/api/api";
import type { ApiError } from "@/lib/api/errors";
import type { PeriodParams } from "@/lib/period";

/**
 * The AI Speaking Reviewer as the panel manages it (backend aireviewer). Durations are whole milliseconds and money whole
 * millionths of its currency, as the service counts them; nothing is converted. `enabled: false` means the panel is not
 * connected to the service. A value the API could not read is null, never 0. Reading needs aireviewer.view, amounts
 * aireviewer.costs; every write needs aireviewer.manage and a fresh step-up, which the base query asks for on its 403.
 * No provider key is ever sent, received or typed here. A client's own key (AiIssuedKey) is received once, when it is made.
 */
export const AI_VIEW = "aireviewer.view";
export const AI_MANAGE = "aireviewer.manage";
export const AI_COSTS = "aireviewer.costs";
export const AI_KEYS = "aireviewer.keys";

export interface AiMoney { amount_micro: number; currency: string; exponent: number }
export interface AiClientRef { id: string; name: string; slug: string }

export interface AiClient {
  client: AiClientRef;
  /** kind is null when the panel has no plan on record for the client yet. */
  plan: { kind: "standard" | "custom" | null; price: AiMoney | null; pool_ms: number | null; /** false: an older standard, no longer the one on offer */ is_current_standard?: boolean | null };
  status: "active" | "suspended" | null;
  used_ms: number | null;
  /** The pool of the current cycle, approved extra minutes included. */
  limit_ms: number | null;
  /** Hundredths of a percent of the pool. */
  used_bp: number | null;
  /** The day the next cycle starts (YYYY-MM-DD). */
  renews_on: string | null;
  /** The renewal day as set (1 to 31); `renews_on` is its place in the coming month, which can be shorter. */
  cycle_day?: number | null;
  pending_requests: number | null;
  /** Intonation and rhythm scored too, at a higher rate; null (or missing) when the AI service has no such option yet. */
  prosody_enabled?: boolean | null;
}

export interface AiOverview { enabled: boolean; clients: AiClient[]; totals: { active_clients: number | null; used_ms: number | null; pool_ms: number | null; pending_requests: number | null } }

export interface AiRequest {
  id: string;
  client: AiClientRef | null;
  duration_ms: number;
  /** The pack's price as the client saw it; null when it has none, or for a person who may not see prices. */
  price: AiMoney | null;
  created_at: string;
  used_ms: number | null;
  limit_ms: number | null;
  /**
   * What became of an approved request's price. "missing": approved, but not on the invoice (approving again adds it);
   * "waiting_contract": kept until the client has a contract in force; "reversed": finance cancelled the charge for good.
   */
  invoice_item?: "added" | "no_price" | "missing" | "waiting_contract" | "reversed" | null;
}

/** A key the client's platform sends to the AI service. `prefix`, its first characters, is all that can be read again. */
export interface AiKey { id: string; label: string; prefix: string; revoked_at: string | null; last_used_at: string | null; created_at: string }
/** `key` is the whole key: in this one answer only, never stored or logged. */
export interface AiIssuedKey extends AiKey { key: string }

export interface AiPack { id: string; duration_ms: number; price: AiMoney | null }
/** The service keeps a client's packs as one list: a change sends the whole list with the list's version. */
export interface AiPacks { version: number; results: AiPack[] }
export interface AiPackInput { id?: string; minutes: number; price_micro: number }
/** What became of the pack's price: on the client's next invoice, no price to add, or not added; null while the panel does not bill packs. */
export interface AiDecision { invoice_item?: "added" | "no_price" | "failed" | "waiting_contract" | "reversed" | null }

export interface AiMoneyRow {
  revenue_micro: number | null;
  /** Our estimate from the audio length, not Azure's invoice. Null with llm_micro when only the total is known. */
  azure_micro: number | null;
  /** The feedback text: Claude and DeepSeek together. */
  llm_micro: number | null;
  /** The feedback text by provider; openai only where the service uses it. */
  llm?: { openai_micro?: number | null };
  server_micro: number | null;
  cost_micro: number | null;
  profit_micro: number | null;
  /** Hundredths of a percent; null when there is no revenue. */
  margin_bp: number | null;
  used_ms: number | null;
  assessments: number | null;
}

export type AiIncomplete = "costs_unavailable" | "no_plan" | "server_cost_unknown" | "provider_split_unknown" | "unlinked_usage" | "undated_request";

export interface AiMoneyReport {
  enabled: boolean;
  period: { name: string; from: string; to: string };
  currency: string;
  exponent: number;
  /** false: the AI service is older than its cost report, so every cost, profit and margin is null. */
  costs_available: boolean;
  /** Why the totals are not the whole story; with `no_plan` their profit and margin are null. Empty when they are complete. */
  incomplete: AiIncomplete[];
  clients: (AiMoneyRow & { client: AiClientRef })[];
  /** What clients of the service that are linked to no client here used and cost; already in the totals. */
  unlinked: AiMoneyRow | null;
  totals: AiMoneyRow;
  cost_per_assessment_micro: number | null;
  seconds_per_assessment: number | null;
  /** Teachers' recordings: in the totals and the client rows, but in neither average above. Absent from an older server; `cost_micro` is null while the server's cost is unknown. */
  teacher_recordings?: { count: number; used_ms: number; cost_micro: number | null } | null;
  /** The period's minutes over all clients against the point where our own GPU is cheaper: a month's figure to show, and the same scaled to the period, which `reached` compares. */
  gpu: { used_ms: number | null; break_even_ms: number; break_even_month_ms: number; reached: boolean | null };
}

export type AiProviderId = "azure_speech" | "anthropic" | "deepseek" | "openai";
export interface AiProvider {
  id: AiProviderId;
  /** "off": the service's current settings do not use it. */
  role: "primary" | "fallback" | "off" | null;
  status: "connected" | "failing" | "not_configured" | "unknown";
  region: string | null;
  model: string | null;
  prosody: boolean | null;
  /** What prosody adds to an hour of audio; null for a person who may see neither costs nor change clients. */
  prosody_extra_micro_per_hour?: number | null;
  /** The accents the provider can score prosody for. */
  prosody_locales?: string[] | null;
  /** Set on the AI server by the owner; the panel only learns whether it is there. */
  key: { configured: boolean | null; last4: string | null };
  budget_micro: number | null;
  /** This calendar month's cost; null with the reason beside it. Both null without aireviewer.costs. */
  month_cost_micro: number | null;
  month_cost_reason: "unsplit" | "not_reported" | "unavailable" | null;
  /** Can be true while the cost is null: the part that is known already passes the budget. */
  over_budget: boolean | null;
  version: number;
}

export interface AiProviders {
  enabled: boolean;
  /** false: the AI service is older than its provider report; statuses are unknown. */
  details_available: boolean;
  providers: AiProvider[];
  server: { status: "healthy" | "failing" | "unknown"; month_cost_micro: number | null };
}

/** One line of a prepaid provider's wallet: money added there, or a balance typed from the provider's own page. */
interface AiWalletEntry { id: string; version: number; recorded_at: string; recorded_by_name: string }
export interface AiTopUp extends AiWalletEntry { credit_micro: number; paid_on: string; expense: { id: string; number: string | number } }
export interface AiReconcile extends AiWalletEntry { balance_micro: number; expected_micro: number | null; /** what we counted against what the provider showed; null when we could not say */ difference_micro: number | null }

/** Why nobody can say what is left (backend aireviewer.wallets). */
export type AiWalletReason = "not_set_up" | "reconcile_first" | "reconcile_again" | "not_reported" | "unavailable";
interface AiSpend { id: AiProviderId; /** US dollars in millionths, by the AI service's own count */ spend_today_micro: number | null; spend_month_micro: number | null }
/** Azure's free audio of the month (a UTC one). The service stops using it at `guard_ms`, below Microsoft's own allowance (`cap_ms`); the percent counts against the guard and can pass 100. */
export interface AiAzureTier {
  tier: "F0" | "S0";
  /** auto: the paid tier follows the free one. F0: recordings wait for the next month instead. */
  setting: "F0" | "S0" | "auto" | null;
  /** Recordings Azure could not take yet, for any reason, and since when the oldest waits; null: the service does not say. */
  waiting_count?: number | null;
  waiting_since?: string | null;
  free: { used_ms: number; guard_ms: number; cap_ms: number; used_percent: number; near: boolean; waiting: boolean; /** "too many requests" answers in the last 24 hours */ throttled_24h: number; /** set when the free key does not work */ error_code?: string | null } | null;
}
/** Paid after use: it has spend and no wallet. */
export interface AiPostpaid extends AiSpend { prepaid: false; /** missing or null: the service does not say */ azure_tier?: AiAzureTier | null }
export interface AiWallet extends AiSpend {
  prepaid: true;
  remaining_micro: number | null;
  reason: AiWalletReason | null;
  average_day_micro: number | null;
  days_left: number | null;
  days_left_reason: "no_spend" | null;
  level: "ok" | "low" | "urgent" | null;
  last_topup: AiTopUp | null;
  last_reconcile: AiReconcile | null;
  /** The vendor of the last top-up. */
  vendor: string | null;
  /** What the provider itself says is left, where it has such a report. */
  provider_balance_micro: number | null;
  provider_balance_read_at: string | null;
  version: number;
}
export interface AiWallets {
  enabled: boolean;
  as_of?: string | null;
  /** true: the AI service does not answer, and the figures are the last ones it gave, at `as_of`. */
  stale?: boolean;
  providers: (AiWallet | AiPostpaid)[];
}
export interface AiTopUpInput {
  provider: AiProviderId; version: number; paid_on: string; vendor: string; amount_minor: number; currency: string;
  /** What the provider added in US dollars: less than what was paid when tax or a fee was taken. */
  credit_micro?: number;
  fx_rate?: string; fx_currency?: string; paid_from?: string; note?: string;
  /** Asked for only when the balance was typed on the very day of the payment. */
  in_balance?: boolean;
}
/** The parts of a vendor (Finance, Vendors) a top-up needs. */
export interface AiVendor { /** The currencies of its bills so far (expensesApi.ts, Vendor). */ billed_in?: string[]; /** What it usually bills in. */ currency?: string | null; id: string; name: string; paid_from: string; active: boolean }
/** The part of profit and loss (finance/profit-and-loss/) the cash card shows: money received less expenses recorded. */
export interface AiCash { converted: { currency: string; total: { rates_missing: boolean; services: { khatwa_ai: { revenue_minor: number; expenses_minor: number; profit_minor: number } } } } }

const settled = (error: ApiError | undefined) => !error || ["stale_version", "already_decided", "outcome_unknown", "plan_not_recorded", "cycle_moved", "prosody_not_supported"].includes(error.code);
const id = encodeURIComponent;

export const khatwaAiApi = api.injectEndpoints({
  endpoints: (build) => ({
    getAiOverview: build.query<AiOverview, void>({ query: () => "ai-reviewer/overview/", providesTags: ["KhatwaAi"], extraOptions: { silent: true } }),
    getAiRequests: build.query<{ enabled: boolean; results: AiRequest[] }, "pending" | "approved">({
      query: (status) => ({ url: "ai-reviewer/extra-requests/", params: { status } }),
      providesTags: ["KhatwaAi"],
      extraOptions: { silent: true },
    }),
    decideAiRequest: build.mutation<AiDecision, { id: string; decision: "approve" | "reject" }>({
      query: ({ id: request, decision }) => ({ url: `ai-reviewer/extra-requests/${id(request)}/${decision}/`, method: "POST", body: {} }),
      extraOptions: { silent: true },
      // decided by someone else, or an answer that was lost: the list is read again, so it shows what is true now
      invalidatesTags: (_result, error) => (settled(error) ? ["KhatwaAi"] : []),
    }),
    addAiClient: build.mutation<unknown, { client: string; pool_minutes: number; cycle_day: number }>({
      query: ({ client, ...body }) => ({ url: `ai-reviewer/clients/${id(client)}/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (settled(error) ? ["KhatwaAi"] : []),
    }),
    /** Changes nothing but prosody: the client's pool, allowance and cycle day are never sent along. */
    setAiProsody: build.mutation<unknown, { client: string; prosody_enabled: boolean }>({
      query: ({ client, ...body }) => ({ url: `ai-reviewer/clients/${id(client)}/`, method: "PATCH", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (settled(error) ? ["KhatwaAi"] : []),
    }),
    getAiPacks: build.query<AiPacks, string>({
      query: (client) => `ai-reviewer/clients/${id(client)}/packs/`,
      providesTags: ["KhatwaAi"],
      extraOptions: { silent: true },
    }),
    saveAiPacks: build.mutation<AiPacks, { client: string; version: number; packs: AiPackInput[] }>({
      query: ({ client, ...body }) => ({ url: `ai-reviewer/clients/${id(client)}/packs/`, method: "PUT", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (settled(error) ? ["KhatwaAi"] : []),
    }),
    /** Plans are append-only: a change is a new one. The standard plan's price and minutes are the API's own. */
    addAiPlan: build.mutation<unknown, { client: string; starts_on: string; /** only to change it with the plan */ cycle_day?: number } & ({ kind: "standard" } | { kind: "custom"; price_micro: number; minutes: number })>({
      query: ({ client, ...body }) => ({ url: `ai-reviewer/clients/${id(client)}/plan/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (settled(error) ? ["KhatwaAi"] : []),
    }),
    /** The renewal day alone; with a plan change it goes along in `addAiPlan`, so one code is asked for. */
    setAiRenewalDay: build.mutation<unknown, { client: string; cycle_day: number }>({
      query: ({ client, ...body }) => ({ url: `ai-reviewer/clients/${id(client)}/`, method: "PATCH", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (settled(error) ? ["KhatwaAi"] : []),
    }),
    getAiKeys: build.query<{ results: AiKey[] }, string>({
      query: (client) => `ai-reviewer/clients/${id(client)}/keys/`,
      providesTags: ["KhatwaAi"],
      extraOptions: { silent: true },
    }),
    /** The caller must reset() the mutation as soon as the key was copied, so it does not stay in the store. */
    issueAiKey: build.mutation<AiIssuedKey, { client: string; label: string }>({
      query: ({ client, ...body }) => ({ url: `ai-reviewer/clients/${id(client)}/keys/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (settled(error) ? ["KhatwaAi"] : []),
    }),
    revokeAiKey: build.mutation<AiKey, { client: string; key: string }>({
      query: ({ client, key }) => ({ url: `ai-reviewer/clients/${id(client)}/keys/${id(key)}/revoke/`, method: "POST", body: {} }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (settled(error) ? ["KhatwaAi"] : []),
    }),
    getAiMoney: build.query<AiMoneyReport, PeriodParams>({
      query: (params) => ({ url: "ai-reviewer/money/", params }),
      providesTags: ["KhatwaAi"],
      extraOptions: { silent: true },
    }),
    getAiProviders: build.query<AiProviders, void>({ query: () => "ai-reviewer/providers/", providesTags: ["KhatwaAi"], extraOptions: { silent: true } }),
    setAiBudget: build.mutation<unknown, { provider: AiProviderId; budget_micro: number | null; version: number }>({
      query: ({ provider, ...body }) => ({ url: `ai-reviewer/providers/${id(provider)}/`, method: "PATCH", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (settled(error) ? ["KhatwaAi"] : []),
    }),
    getAiWallets: build.query<AiWallets, void>({ query: () => "ai-reviewer/wallets/", providesTags: ["KhatwaAi"], extraOptions: { silent: true } }),
    /** Records the expense and the wallet's line together; the step-up is finance.expenses. */
    topUpAiWallet: build.mutation<AiTopUp, AiTopUpInput>({
      query: ({ provider, ...body }) => ({ url: `ai-reviewer/wallets/${id(provider)}/topups/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (settled(error) ? ["KhatwaAi"] : []),
    }),
    reconcileAiWallet: build.mutation<AiReconcile, { provider: AiProviderId; balance_micro: number; version: number }>({
      query: ({ provider, ...body }) => ({ url: `ai-reviewer/wallets/${id(provider)}/reconcile/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (settled(error) ? ["KhatwaAi"] : []),
    }),
    getAiVendors: build.query<{ results: AiVendor[] }, void>({ query: () => ({ url: "finance/vendors/", params: { active: "true" } }), providesTags: ["ExpenseVendors"], extraOptions: { silent: true } }),
    getAiCash: build.query<AiCash, void>({ query: () => ({ url: "finance/profit-and-loss/", params: { period: "this_month" } }), providesTags: ["KhatwaAi"], extraOptions: { silent: true } }),
    testAiProvider: build.mutation<{ status: AiProvider["status"]; /** "waiting": Azure's free tier has no place or minutes now, which is no fault */ code?: string | null }, AiProviderId>({
      query: (provider) => ({ url: `ai-reviewer/providers/${id(provider)}/test/`, method: "POST", body: {} }),
      extraOptions: { silent: true },
      invalidatesTags: ["KhatwaAi"],
    }),
  }),
});

export const {
  useGetAiOverviewQuery, useGetAiRequestsQuery, useDecideAiRequestMutation, useAddAiClientMutation, useSetAiProsodyMutation, useGetAiPacksQuery,
  useSaveAiPacksMutation, useAddAiPlanMutation, useGetAiMoneyQuery, useGetAiProvidersQuery, useSetAiBudgetMutation, useTestAiProviderMutation,
  useGetAiWalletsQuery, useTopUpAiWalletMutation, useReconcileAiWalletMutation, useGetAiVendorsQuery, useGetAiCashQuery,
  useSetAiRenewalDayMutation, useGetAiKeysQuery, useIssueAiKeyMutation, useRevokeAiKeyMutation,
} = khatwaAiApi;
