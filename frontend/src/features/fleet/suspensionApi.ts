import { api } from "@/lib/api/api";

/** The client's suspension state (backend deployments.suspension; GET /api/clients/<id>/suspension/, PR 3i). */
export type SuspensionState = "none" | "active" | "suspended" | "suspension_pending" | "unsuspension_pending";

export interface Suspension {
  client: string;
  status: "active" | "suspended" | "archived";
  /** The client's version: a suspend or un-suspend names it. */
  version: number;
  state: SuspensionState;
  /** The client's last suspend or un-suspend; null when there was none. Never its reason or who asked. */
  request: {
    id: string;
    kind: "suspend" | "unsuspend";
    state: "pending" | "held" | "signed" | "refused" | "cancelled";
    /** The signer's refusal code (packages/refusals.ts); empty unless refused. */
    refusal: string;
    created_at: string;
    hold_ends_at: string | null;
  } | null;
  /** That request's signed file; null until the signer signed it. */
  file: { version: number; state: "signed" | "delivered" | "confirmed" | "superseded" | "failed" } | null;
  confirmed_version: number | null;
  /** Servers of the client in service, and how many of them installed that file. */
  servers: number;
  servers_installed: number;
  /** Servers whose own report carries `suspended` at all (none today), and those reporting the other state. */
  servers_reporting: number;
  servers_disagreeing: string[];
  /** A suspend or un-suspend still waits for the signer: a new one is refused until it is decided or cancelled. */
  waiting: boolean;
  /** The client has a set to sign (a confirmed file or a chosen package). */
  has_set: boolean;
  /** Whether the client's support WhatsApp group link is set (never the link). */
  support_link_set: boolean;
}

export interface SuspendResult {
  client: { id: string; status: string; version: number };
  request: { id: string; kind: "suspend" | "unsuspend"; state: string };
}

const path = (clientId: string, rest: string) => `clients/${encodeURIComponent(clientId)}/${rest}/`;

export const suspensionApi = api.injectEndpoints({
  endpoints: (build) => ({
    getSuspension: build.query<Suspension, string>({
      query: (clientId) => path(clientId, "suspension"),
      providesTags: ["Suspension", "Clients"],
      extraOptions: { silent: true },
    }),
    // clients.suspend, with a step-up (purpose clients.suspend): the base query asks for a fresh code and sends it again.
    changeSuspension: build.mutation<SuspendResult, { clientId: string; action: "suspend" | "unsuspend"; version: number; reason: string }>({
      query: ({ clientId, action, ...body }) => ({ url: path(clientId, action), method: "POST", body }),
      extraOptions: { silent: true },
      // a stale version or a waiting request reloads the state, so the dialog shows the client as it is now
      invalidatesTags: (_result, error) => {
        const code = (error as { code?: string } | undefined)?.code;
        if (!error) return ["Suspension", "Clients", "Signing"];
        return code === "stale_version" || code === "suspension_waiting" ? ["Suspension", "Clients"] : [];
      },
    }),
  }),
});

export const { useGetSuspensionQuery, useChangeSuspensionMutation } = suspensionApi;
