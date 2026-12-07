import { api } from "@/lib/api/api";

export interface LimitValues {
  warning: number | null;
  critical: number | null;
  sustained: number;
}

export interface LimitRow extends LimitValues {
  version: number;
}

/** One rule of the alert limits table (backend monitoring.limits.describe). */
export interface LimitRule {
  key: string;
  label: string;
  unit: string;
  lower_is_worse: boolean;
  editable: boolean;
  default: LimitValues;
  fleet: LimitRow | null;
  override: LimitRow | null;
  /** The version a change of this server's override names (0: never had one); grows across removals. Null on the fleet table. */
  override_version: number | null;
  effective: LimitValues;
  bounds: { warning: [number, number] | null; critical: [number, number] | null; sustained: [number, number] | null };
}

export interface RuleState {
  level?: "ok" | "warning" | "critical";
  value?: number;
  muted?: boolean;
}

export interface ServerLimits {
  results: LimitRule[];
  states: Record<string, RuleState>;
  drift: Record<string, { entered: number; reported: number }>;
}

export type LimitChange = LimitValues & { version: number };

const serverPath = (serverId: string) => `servers/${encodeURIComponent(serverId)}/limits/`;

export const limitsApi = api.injectEndpoints({
  endpoints: (build) => ({
    getServerLimits: build.query<ServerLimits, string>({
      query: (serverId) => serverPath(serverId),
      providesTags: ["Limits"],
    }),
    /** monitoring.limits: the fleet value of a rule (every server without an override), on the row's version (0: none yet). */
    setFleetLimit: build.mutation<{ results: LimitRule[] }, { key: string } & LimitChange>({
      query: ({ key, ...body }) => ({ url: `monitoring/limits/${encodeURIComponent(key)}/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error ? [] : ["Limits"]),
    }),
    /** monitoring.limits and a server reader: this server's override. */
    setServerLimit: build.mutation<ServerLimits, { serverId: string; key: string } & LimitChange>({
      query: ({ serverId, key, ...body }) => ({ url: `${serverPath(serverId)}${encodeURIComponent(key)}/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error ? [] : ["Limits"]),
    }),
    clearServerLimit: build.mutation<ServerLimits, { serverId: string; key: string; version: number }>({
      query: ({ serverId, key, version }) => ({ url: `${serverPath(serverId)}${encodeURIComponent(key)}/clear/`, method: "POST", body: { version } }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error ? [] : ["Limits"]),
    }),
  }),
});

export const { useGetServerLimitsQuery, useSetFleetLimitMutation, useSetServerLimitMutation, useClearServerLimitMutation } = limitsApi;
