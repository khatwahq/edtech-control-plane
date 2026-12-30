import { api } from "@/lib/api/api";

export type DomainAction = "zone" | "check" | "records" | "proxy" | "unproxy";
export interface PlanItem {
  name: string; key: string; type: string; content: string; ref: string; proxied: boolean;
  action: "create" | "update" | "keep" | "confirm" | "manual"; current: { type: string; content: string; proxied: boolean }[];
}
/** A client's domain on the company Cloudflare account (backend cloudflare/views.py). The panel's worker does each step; this is what it left. */
export interface DomainState {
  enabled: boolean; domain: string;
  zone: { added: boolean; status: string; name_servers: string[]; checked_at: string | null; next_check_at: string | null };
  ssl_strict: boolean; cache_rule: boolean;
  step: DomainAction | ""; step_state: "" | "queued" | "running" | "done" | "failed"; error: string;
  plan: PlanItem[]; records: { name: string; type: string; content: string; proxied: boolean }[];
  /** Why the server's names may not go through Cloudflare; only when a server was named. */
  proxy_blockers?: { code: string }[];
}

const base = (clientId: string) => `clients/${encodeURIComponent(clientId)}/cloudflare/`;

export const domainApi = api.injectEndpoints({
  endpoints: (build) => ({
    getDomain: build.query<DomainState, { clientId: string; server?: string }>({
      query: ({ clientId, server }) => ({ url: base(clientId), params: server ? { server } : undefined }),
      providesTags: ["Onboarding"],
      extraOptions: { silent: true },
    }),
    // step-up clients.domain_manage for every one but `check`
    domainStep: build.mutation<DomainState, { clientId: string; action: DomainAction; body?: { server: string; confirm: string[]; confirm_zone_settings?: boolean } }>({
      query: ({ clientId, action, body }) => ({ url: `${base(clientId)}${action}/`, method: "POST", body: body ?? {} }),
      extraOptions: { silent: true },
      invalidatesTags: ["Onboarding"],
    }),
    // Owners only: says that this server's nginx takes the visitor's address from Cloudflare
    confirmRealIp: build.mutation<DomainState, { clientId: string; server: string; label: string }>({
      query: ({ clientId, ...body }) => ({ url: `${base(clientId)}real-ip/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: ["Onboarding"],
    }),
  }),
});

export const { useGetDomainQuery, useDomainStepMutation, useConfirmRealIpMutation } = domainApi;
