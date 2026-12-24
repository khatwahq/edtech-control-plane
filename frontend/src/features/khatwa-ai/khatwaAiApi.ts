import { api } from "@/lib/api/api";
import type { ApiError } from "@/lib/api/errors";
import type { PeriodParams } from "@/lib/period";

/**
 * The AI Speaking Reviewer as the panel manages it (backend aireviewer). Durations are whole milliseconds and money whole
 * millionths of its currency, as the service counts them; nothing is converted. `enabled: false` means the panel is not
 * connected to the service. A value the API could not read is null, never 0. Reading needs aireviewer.view, amounts
 * aireviewer.costs; every write needs aireviewer.manage and a fresh step-up, which the base query asks for on its 403.
 * No provider key is ever sent, received or typed here.
 */
export const AI_VIEW = "aireviewer.view";
export const AI_MANAGE = "aireviewer.manage";
export const AI_COSTS = "aireviewer.costs";

export interface AiMoney { amount_micro: number; currency: string; exponent: number }
export interface AiClientRef { id: string; name: string; slug: string }

export interface AiClient {
  client: AiClientRef;
  /** kind is null when the panel has no plan on record for the client yet. */
  plan: { kind: "standard" | "custom" | null; price: AiMoney | null; pool_ms: number | null };
  status: "active" | "suspended" | null;
  used_ms: number | null;
  /** The pool of the current cycle, approved extra minutes included. */
  limit_ms: number | null;
  /** Hundredths of a percent of the pool. */
  used_bp: number | null;
  /** The day the next cycle starts (YYYY-MM-DD). */
  renews_on: string | null;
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
  /** The period's minutes over all clients against the point where our own GPU is cheaper: a month's figure to show, and the same scaled to the period, which `reached` compares. */
  gpu: { used_ms: number | null; break_even_ms: number; break_even_month_ms: number; reached: boolean | null };
}

export type AiProviderId = "azure_speech" | "anthropic" | "deepseek";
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
    addAiPlan: build.mutation<unknown, { client: string; starts_on: string } & ({ kind: "standard" } | { kind: "custom"; price_micro: number; minutes: number })>({
      query: ({ client, ...body }) => ({ url: `ai-reviewer/clients/${id(client)}/plan/`, method: "POST", body }),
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
    testAiProvider: build.mutation<{ status: AiProvider["status"] }, AiProviderId>({
      query: (provider) => ({ url: `ai-reviewer/providers/${id(provider)}/test/`, method: "POST", body: {} }),
      extraOptions: { silent: true },
      invalidatesTags: ["KhatwaAi"],
    }),
  }),
});

export const {
  useGetAiOverviewQuery, useGetAiRequestsQuery, useDecideAiRequestMutation, useAddAiClientMutation, useSetAiProsodyMutation, useGetAiPacksQuery,
  useSaveAiPacksMutation, useAddAiPlanMutation, useGetAiMoneyQuery, useGetAiProvidersQuery, useSetAiBudgetMutation, useTestAiProviderMutation,
} = khatwaAiApi;
