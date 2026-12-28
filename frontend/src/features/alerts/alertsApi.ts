import { staleCurrent } from "@/features/rbac/rbacApi";
import type { Page } from "@/features/fleet/fleetApi";
import { api } from "@/lib/api/api";
import type { ApiError } from "@/lib/api/errors";

export type Severity = "info" | "warning" | "critical";
export type AlertState = "open" | "acknowledged" | "resolved";
export type DeliveryState = "pending" | "sent" | "failed" | "cancelled";

/**
 * A condition someone must see (design/phase-3.md §6.1). Opened and resolved by the code that watches it, never from
 * this page; acknowledging records who has seen it and silences nothing. The text names the condition and its server
 * or client only.
 */
export interface Alert {
  id: string;
  kind: string;
  severity: Severity;
  subject_type: "panel" | "server" | "client";
  subject_id: string | null;
  /** The name of its server or client; null for the panel, and for a reader who may not see that server or client. */
  subject_name?: string | null;
  text: string;
  /** A path of this panel where the condition is handled (e.g. "/finance/conflicts/<id>"), or "". */
  link: string;
  state: AlertState;
  opened_at: string;
  last_seen_at: string;
  times_seen: number;
  resolved_at: string | null;
  acknowledged_by: string | null;
  acknowledged_by_name: string | null;
  acknowledged_at: string | null;
  version: number;
  /** One of its messages (email or Telegram) could not be delivered after every attempt. */
  delivery_failed: boolean;
}

export interface AlertDetail extends Alert {
  /** Per channel, how many of its messages are in each state. */
  delivery: Partial<Record<"email" | "telegram", Record<DeliveryState, number>>>;
}

/** An alert's link is a path of this panel only (the server checks it too): never "//", a scheme or another host. */
export function isPanelPath(link: string | undefined): link is string {
  return Boolean(link) && /^\/[a-z0-9_-][a-z0-9/_-]*$/.test(link!);
}

export type AlertFilters = Record<"search" | "state" | "severity", string> & { page: number; page_size?: number };

export const alertsApi = api.injectEndpoints({
  endpoints: (build) => ({
    getAlerts: build.query<Page<Alert>, AlertFilters>({
      query: (filters) => {
        const params = new URLSearchParams();
        for (const [key, value] of Object.entries(filters)) if (value && !(key === "page" && value === 1)) params.set(key, String(value));
        const search = params.toString();
        return search ? `alerts/?${search}` : "alerts/";
      },
      providesTags: ["Alerts"],
      extraOptions: { silent: true },
    }),
    getAlert: build.query<AlertDetail, string>({
      query: (id) => `alerts/${encodeURIComponent(id)}/`,
      providesTags: ["Alerts"],
      extraOptions: { silent: true },
    }),
    /** alerts.ack, on the version seen: 409 `stale_version` (with `current`), `already_acknowledged` or `alert_resolved`. */
    acknowledgeAlert: build.mutation<Alert, { id: string; version: number }>({
      query: ({ id, version }) => ({ url: `alerts/${encodeURIComponent(id)}/acknowledge/`, method: "POST", body: { version } }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error: ApiError | undefined) => (staleCurrent<Alert>(error)?.state === "open" ? [] : ["Alerts"]),
    }),
  }),
});

alertsApi.enhanceEndpoints({
  endpoints: {
    acknowledgeAlert: {
      async onQueryStarted({ id }, { dispatch, queryFulfilled }) {
        // 409 stale_version carries the alert as it is now: show it at once, for the person to decide again.
        const current = await queryFulfilled.then(() => undefined, (failure: { error?: unknown }) => staleCurrent<Alert>(failure.error));
        if (current) dispatch(alertsApi.util.updateQueryData("getAlert", id, (draft) => ({ ...draft, ...current })));
      },
    },
  },
});

export const { useGetAlertsQuery, useGetAlertQuery, useAcknowledgeAlertMutation } = alertsApi;
