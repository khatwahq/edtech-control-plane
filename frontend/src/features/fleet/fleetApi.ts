import { api } from "@/lib/api/api";
import type { ApiError } from "@/lib/api/errors";
import { staleCurrent } from "@/features/rbac/rbacApi";

/** A page of a list (the server's page-number pagination: 50 by default, 200 at most). */
export interface Page<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

export type ClientKind = "customer" | "internal";
export type ClientStage = "uat" | "live";
export type ClientStatus = "active" | "suspended" | "archived";
export type SupportPolicy = "stop" | "continue";

export interface Client {
  id: string;
  name: string;
  slug: string;
  kind: ClientKind;
  stage: ClientStage;
  status: ClientStatus;
  support_policy: SupportPolicy;
  support_until: string | null;
  contract_start: string | null;
  contract_end: string | null;
  notes: string;
  /** The client's own domain (lower case, no scheme): the outside probe asks it, api.<domain> and dashboard.<domain>. */
  domain: string;
  /** The release this client is held at (decision 7): its id and tag. Display only until Phase 3. */
  pinned_release: string | null;
  pinned_release_tag: string | null;
  /** Set when the pinned release later went bad; the pin itself is never changed by the server. */
  pin_attention: Attention;
  /** Computed by the server on every read from status, policy and support date; display only until Phase 3. */
  update_eligibility: { allowed: boolean; reason: EligibilityReason };
  /** The server whose reported business numbers count for this client (its id), or null. */
  business_source?: string | null;
  /** The "no business source" warning: no source and two or more servers in service, so none is counted. A flag only. */
  business_source_missing?: boolean;
  /** Optimistic concurrency: every write names the version it was made on (409 `stale_version` otherwise). */
  version: number;
  /** Set once, when the client went live (UAT to Live); null before. */
  went_live_at?: string | null;
  /** An Owner took the client live without a recent off-site backup, with a written reason (the go-live record). */
  offsite_backup_waived?: boolean;
  created_at: string;
  updated_at: string;
}

/** Why a linked release needs a look; null when nothing is wrong. */
export type Attention = "integrity_alert" | "withdrawn" | null;
export type EligibilityReason = "support_active" | "policy_continue" | "support_ended_policy_stop" | "client_suspended" | "client_archived";

/** The minimal client list (`/api/clients/choices/`): what pickers and server pages need, nothing more. */
export type ClientChoice = Pick<Client, "id" | "name" | "kind" | "stage" | "status">;
/** A client's server in service and the release recorded as running on it (GET /api/clients/<id>/running/). */
export interface RunningServer {
  server: { id: string; label: string };
  release: { id: string; tag: string } | null;
  recorded_at: string | null;
  attention: "integrity_alert" | "withdrawn" | null;
}

export interface ClientChoices {
  results: ClientChoice[];
  /** More clients matched than the server lists (500): narrow with a search. */
  truncated: boolean;
}

/**
 * A client contact. Personal data: it lives in component state and the in-memory API cache only (cleared on sign-out),
 * never in the URL, browser storage or the console.
 */
export interface Contact {
  id: string;
  name: string;
  email: string;
  phone: string;
  role_label: string;
}

export interface ClientDetail extends Client {
  contacts: Contact[];
  /**
   * The support WhatsApp group link (https, chat.whatsapp.com/…), or null when not set; on the detail only. A join
   * credential for the group: shown as selectable text, never as a link. Stored only; delivered with the lock epic (3h).
   */
  support_whatsapp_url?: string | null;
}

export type ServerStatus = "planned" | "provisioned" | "ready" | "maintenance" | "decommissioned";
export type CostPeriod = "month" | "year";

/** An open maintenance window: alerts that maintenance mutes stay quiet until it ends (24 h at most). */
export interface MaintenanceWindow {
  id: string;
  started_at: string;
  planned_end: string;
  ended_at: string | null;
  reason: string;
}

export interface Server {
  id: string;
  label: string;
  provider: string;
  region: string;
  /** An IPv4 or IPv6 address: the probe connects to it, never to a looked-up name. */
  address: string;
  /** The provider's own id of the machine, and its plan: entered facts. */
  provider_ref: string;
  plan: string;
  os: string;
  vcpu: number | null;
  ram_mb: number | null;
  disk_gb: number | null;
  status: ServerStatus;
  renewal_date: string | null;
  /** Public: the SSH host key's fingerprint, never a secret (decision 17). */
  ssh_host_key_fingerprint: string;
  /**
   * The 1-hour hold after a change of the address or fingerprint (design/phase-3.md §2.1): until then SSH jobs wait and
   * an Owner may revert to the prior values. Null, or a time in the past, when no hold runs.
   */
  host_hold_until?: string | null;
  host_prior_address?: string;
  host_prior_fingerprint?: string;
  notes: string;
  /** The client's id, or null for a server in inventory. */
  client: string | null;
  /** Only the client's name, for display. */
  client_name: string | null;
  /** What staff recorded as running there (a record of reality, any release), and when the panel recorded it. */
  installed_release: string | null;
  installed_release_tag: string | null;
  installed_recorded_at: string | null;
  installed_attention: Attention;
  /** Set while the server is in maintenance. */
  maintenance: MaintenanceWindow | null;
  /** Whether this server is its client's business source (its business numbers count), and the client's version. */
  business_source?: boolean;
  client_version?: number | null;
  /** Sent only to someone with servers.costs: absent otherwise. All three are set, or none. */
  cost_amount?: string | null;
  cost_currency?: string;
  /** What it was ever priced in, with one server only: any of them may be set again, also one the list hides. */
  cost_currencies?: string[];
  cost_period?: CostPeriod | "";
  archived_at: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

/** The forward-only path of a server (fleet.services NEXT_STATUS); decommissioned is final. */
export const NEXT_STATUS: Record<ServerStatus, ServerStatus[]> = {
  planned: ["provisioned", "decommissioned"],
  provisioned: ["ready", "decommissioned"],
  ready: ["decommissioned"],
  maintenance: [], // left only through "End maintenance"
  decommissioned: [],
};

export type ClientFilters = Record<"stage" | "status" | "support_policy" | "kind" | "search", string> & { page: number; page_size?: number };
/** One part of a summary row: hidden when the viewer lacks the permission that guards it on its own page. */
type Part<T> = { hidden: true } | ({ hidden: false } & T);
export type HealthStatus = "healthy" | "warn" | "down" | "unknown" | "maintenance";
/** A row of `GET /api/clients/summary/`: the list row with what each app says about the client. */
export interface ClientSummary extends Client {
  health: Part<{ status: HealthStatus | null }>;
  version_running: Part<{ running: string | null; source: string | null; versions: string[] }>;
  share: Part<{ model: string | null; rate_bp: number | null; rates_bp: number[] }>;
  package: Part<{ package: { id: string; name: string } | null; custom: boolean; outdated: boolean; matches_package: boolean }>;
}
export type SummaryFilters = ClientFilters & { health: string; updates_blocked: string };
export type ClientCounts = Record<"all" | "uat" | "live" | "stopped" | "archived", number>;
export type ServerFilters = Record<"status" | "provider" | "assigned" | "client" | "search" | "archived", string> & { page: number; page_size?: number };

export type ClientInput = Partial<Pick<Client, "name" | "kind" | "support_policy" | "support_until" | "contract_start" | "contract_end" | "notes" | "domain">> &
  // the status changes only with Suspend or Un-suspend (Suspension.tsx; the server answers 409 use_suspend_action)
  { support_whatsapp_url?: string | null };
export type ContactInput = Partial<Omit<Contact, "id">>;
export type ServerInput = Partial<Pick<Server, "label" | "provider" | "provider_ref" | "plan" | "region" | "address" | "os" | "vcpu" | "ram_mb" | "disk_gb" | "status" | "renewal_date" | "ssh_host_key_fingerprint" | "notes" | "client">>;

/** `status` "all" asks for archived clients too; "" leaves the server's default (archived hidden). */
function listQuery(path: string, filters: Record<string, string | number | undefined>, special: Record<string, (value: string) => [string, string]> = {}) {
  const params = new URLSearchParams();
  for (const [key, raw] of Object.entries(filters)) {
    const value = raw === undefined ? "" : String(raw);
    if (!value || (key === "page" && value === "1")) continue;
    const [name, mapped] = special[key]?.(value) ?? [key, value];
    params.set(name, mapped);
  }
  const search = params.toString();
  return search ? `${path}?${search}` : path;
}

const id = (value: string) => encodeURIComponent(value);
const clientPath = (clientId: string) => `clients/${id(clientId)}/`;
const serverPath = (serverId: string) => `servers/${id(serverId)}/`;

// Forms and panels show their own errors; a write refreshes the lists only once the server accepted it.
const write = <T extends string>(tag: T) => ({
  extraOptions: { silent: true },
  invalidatesTags: (_result: unknown, error: ApiError | undefined) => (error ? [] : [tag]),
});

export const fleetApi = api.injectEndpoints({
  endpoints: (build) => ({
    getClients: build.query<Page<Client>, ClientFilters>({
      query: (filters) => listQuery("clients/", filters, {
        status: (value) => (value === "all" ? ["include_archived", "true"] : ["status", value]),
      }),
      providesTags: ["Clients"],
      extraOptions: { silent: true },
    }),
    /** The Clients list: one request for a page of clients with their health, version, share and package. */
    getClientSummary: build.query<Page<ClientSummary>, SummaryFilters>({
      query: (filters) => listQuery("clients/summary/", filters, {
        status: (value) => (value === "all" ? ["include_archived", "true"] : ["status", value]),
      }),
      providesTags: ["Clients", "Servers"],
      extraOptions: { silent: true },
    }),
    /** How many clients each tab has under the other filters. */
    getClientCounts: build.query<ClientCounts, Pick<SummaryFilters, "search" | "kind" | "support_policy" | "health" | "updates_blocked">>({
      query: (filters) => listQuery("clients/counts/", filters),
      providesTags: ["Clients", "Servers"],
      extraOptions: { silent: true },
    }),
    getClient: build.query<ClientDetail, string>({
      query: clientPath,
      providesTags: ["Clients"],
      extraOptions: { silent: true },
    }),
    createClient: build.mutation<Client, ClientInput & { slug: string; name: string }>({
      query: (body) => ({ url: "clients/", method: "POST", body }),
      ...write("Clients"),
    }),
    updateClient: build.mutation<ClientDetail, ClientInput & { id: string; version: number }>({
      query: ({ id: clientId, ...body }) => ({ url: clientPath(clientId), method: "PATCH", body }),
      ...write("Clients"),
    }),
    archiveClient: build.mutation<ClientDetail, { id: string; version: number; restore?: boolean }>({
      query: ({ id: clientId, version, restore }) => ({
        url: `${clientPath(clientId)}${restore ? "restore" : "archive"}/`, method: "POST", body: { version },
      }),
      ...write("Clients"),
    }),
    addContact: build.mutation<ClientDetail, ContactInput & { clientId: string; version: number }>({
      query: ({ clientId, ...body }) => ({ url: `${clientPath(clientId)}contacts/`, method: "POST", body }),
      ...write("Clients"),
    }),
    updateContact: build.mutation<ClientDetail, ContactInput & { clientId: string; contactId: string; version: number }>({
      query: ({ clientId, contactId, ...body }) => ({
        url: `${clientPath(clientId)}contacts/${id(contactId)}/`, method: "PATCH", body,
      }),
      ...write("Clients"),
    }),
    removeContact: build.mutation<ClientDetail, { clientId: string; contactId: string; version: number }>({
      query: ({ clientId, contactId, version }) => ({
        url: `${clientPath(clientId)}contacts/${id(contactId)}/remove/`, method: "POST", body: { version },
      }),
      ...write("Clients"),
    }),
    getClientChoices: build.query<ClientChoices, { search?: string; include_archived?: boolean } | void>({
      query: (filters) => listQuery("clients/choices/", {
        search: filters?.search, include_archived: filters?.include_archived ? "true" : "",
      }),
      providesTags: ["Clients"],
      extraOptions: { silent: true },
    }),
    /** Pins the client to a release, or clears the pin (`release: null`), on the client's version. */
    setPin: build.mutation<ClientDetail, { clientId: string; release: string | null; version: number }>({
      query: ({ clientId, ...body }) => ({ url: `${clientPath(clientId)}pin/`, method: "POST", body }),
      ...write("Clients"),
    }),
    /** What runs on the client's servers in service (PR F7b): a server or release reader; label and release only. */
    getClientRunning: build.query<{ results: RunningServer[] }, string>({
      query: (clientId) => `${clientPath(clientId)}running/`,
      providesTags: ["Servers"],
      extraOptions: { silent: true },
    }),
    getServers: build.query<Page<Server>, ServerFilters>({
      query: (filters) => listQuery("servers/", filters, {
        archived: (value) => (value === "all" ? ["include_archived", "true"] : ["archived", value]),
      }),
      providesTags: ["Servers"],
      extraOptions: { silent: true },
    }),
    getServer: build.query<Server, string>({
      query: serverPath,
      providesTags: ["Servers"],
      extraOptions: { silent: true },
    }),
    createServer: build.mutation<Server, ServerInput & { label: string }>({
      query: (body) => ({ url: "servers/", method: "POST", body }),
      ...write("Servers"),
    }),
    updateServer: build.mutation<Server, ServerInput & { id: string; version: number }>({
      query: ({ id: serverId, ...body }) => ({ url: serverPath(serverId), method: "PATCH", body }),
      ...write("Servers"),
    }),
    archiveServer: build.mutation<Server, { id: string; version: number; restore?: boolean }>({
      query: ({ id: serverId, version, restore }) => ({
        url: `${serverPath(serverId)}${restore ? "restore" : "archive"}/`, method: "POST", body: { version },
      }),
      ...write("Servers"),
    }),
    /** Needs servers.set_host_key and a fresh step-up (purpose servers.set_host_key): the base query asks for it. */
    setHostKey: build.mutation<Server, { id: string; version: number; address?: string; ssh_host_key_fingerprint?: string }>({
      query: ({ id: serverId, ...body }) => ({ url: `${serverPath(serverId)}host-key/`, method: "POST", body }),
      ...write("Servers"),
    }),
    /** An Owner, during a hold, with a fresh step-up (purpose servers.set_host_key): back to the prior values. */
    revertHostKey: build.mutation<Server, { id: string; version: number }>({
      query: ({ id: serverId, version }) => ({ url: `${serverPath(serverId)}host-key/revert/`, method: "POST", body: { version } }),
      ...write("Servers"),
    }),
    /** servers.costs: all three fields, or none (`cost_amount: null` and the other two empty) to clear. */
    setCost: build.mutation<Server, { id: string; version: number; cost_amount: string | null; cost_currency: string; cost_period: CostPeriod | "" }>({
      query: ({ id: serverId, ...body }) => ({ url: `${serverPath(serverId)}cost/`, method: "POST", body }),
      ...write("Servers"),
    }),
    /** servers.manage: count this client's business numbers from one of its servers, on the client's version. */
    setBusinessSource: build.mutation<{ id: string; version: number; business_source: string | null }, { client: string; server: string; version: number }>({
      query: ({ client, server, version }) => ({
        url: `clients/${encodeURIComponent(client)}/business-source/`, method: "POST", body: { server, version },
      }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error ? [] : ["Servers", "Clients"]),
    }),
    /** servers.manage: a ready server into maintenance until `until` (5 minutes to 24 hours away), with a reason. */
    startMaintenance: build.mutation<Server, { id: string; version: number; reason: string; until: string }>({
      query: ({ id: serverId, ...body }) => ({ url: `${serverPath(serverId)}maintenance/start/`, method: "POST", body }),
      ...write("Servers"),
    }),
    endMaintenance: build.mutation<Server, { id: string; version: number }>({
      query: ({ id: serverId, version }) => ({ url: `${serverPath(serverId)}maintenance/end/`, method: "POST", body: { version } }),
      ...write("Servers"),
    }),
    /** Records which release runs on the server, or that none is known (`release: null`), on the server's version. */
    setInstalled: build.mutation<Server, { serverId: string; release: string | null; version: number }>({
      query: ({ serverId, ...body }) => ({ url: `${serverPath(serverId)}installed/`, method: "POST", body }),
      ...write("Servers"),
    }),
  }),
});

/**
 * A write made on an old version is refused with 409 `stale_version` and the current state: it goes straight into the
 * cache, so the panel shows it with no second request, and the form replays the person's own edits on it.
 */
async function storeCurrent<T extends { id: string }>(queryFulfilled: Promise<unknown>, put: (current: T) => void) {
  const current = await queryFulfilled.then(() => undefined, (failure: { error?: unknown }) => staleCurrent<T>(failure.error));
  if (current) put(current);
}

fleetApi.enhanceEndpoints({
  endpoints: {
    updateClient: {
      async onQueryStarted(_args, { dispatch, queryFulfilled }) {
        await storeCurrent<ClientDetail>(queryFulfilled, (current) => dispatch(fleetApi.util.upsertQueryData("getClient", current.id, current)));
      },
    },
    archiveClient: {
      async onQueryStarted(_args, { dispatch, queryFulfilled }) {
        await storeCurrent<ClientDetail>(queryFulfilled, (current) => dispatch(fleetApi.util.upsertQueryData("getClient", current.id, current)));
      },
    },
    addContact: {
      async onQueryStarted(_args, { dispatch, queryFulfilled }) {
        await storeCurrent<ClientDetail>(queryFulfilled, (current) => dispatch(fleetApi.util.upsertQueryData("getClient", current.id, current)));
      },
    },
    updateContact: {
      async onQueryStarted(_args, { dispatch, queryFulfilled }) {
        await storeCurrent<ClientDetail>(queryFulfilled, (current) => dispatch(fleetApi.util.upsertQueryData("getClient", current.id, current)));
      },
    },
    removeContact: {
      async onQueryStarted(_args, { dispatch, queryFulfilled }) {
        await storeCurrent<ClientDetail>(queryFulfilled, (current) => dispatch(fleetApi.util.upsertQueryData("getClient", current.id, current)));
      },
    },
    updateServer: {
      async onQueryStarted(_args, { dispatch, queryFulfilled }) {
        await storeCurrent<Server>(queryFulfilled, (current) => dispatch(fleetApi.util.upsertQueryData("getServer", current.id, current)));
      },
    },
    archiveServer: {
      async onQueryStarted(_args, { dispatch, queryFulfilled }) {
        await storeCurrent<Server>(queryFulfilled, (current) => dispatch(fleetApi.util.upsertQueryData("getServer", current.id, current)));
      },
    },
    setPin: {
      async onQueryStarted(_args, { dispatch, queryFulfilled }) {
        await storeCurrent<ClientDetail>(queryFulfilled, (current) => dispatch(fleetApi.util.upsertQueryData("getClient", current.id, current)));
      },
    },
    setInstalled: {
      async onQueryStarted(_args, { dispatch, queryFulfilled }) {
        await storeCurrent<Server>(queryFulfilled, (current) => dispatch(fleetApi.util.upsertQueryData("getServer", current.id, current)));
      },
    },
    setCost: {
      async onQueryStarted(_args, { dispatch, queryFulfilled }) {
        await storeCurrent<Server>(queryFulfilled, (current) => dispatch(fleetApi.util.upsertQueryData("getServer", current.id, current)));
      },
    },
    startMaintenance: {
      async onQueryStarted(_args, { dispatch, queryFulfilled }) {
        await storeCurrent<Server>(queryFulfilled, (current) => dispatch(fleetApi.util.upsertQueryData("getServer", current.id, current)));
      },
    },
    endMaintenance: {
      async onQueryStarted(_args, { dispatch, queryFulfilled }) {
        await storeCurrent<Server>(queryFulfilled, (current) => dispatch(fleetApi.util.upsertQueryData("getServer", current.id, current)));
      },
    },
    setHostKey: {
      async onQueryStarted(_args, { dispatch, queryFulfilled }) {
        await storeCurrent<Server>(queryFulfilled, (current) => dispatch(fleetApi.util.upsertQueryData("getServer", current.id, current)));
      },
    },
    revertHostKey: {
      async onQueryStarted(_args, { dispatch, queryFulfilled }) {
        await storeCurrent<Server>(queryFulfilled, (current) => dispatch(fleetApi.util.upsertQueryData("getServer", current.id, current)));
      },
    },
  },
});

export const {
  useGetClientsQuery,
  useGetClientSummaryQuery,
  useGetClientCountsQuery, useGetClientQuery, useCreateClientMutation, useUpdateClientMutation, useArchiveClientMutation,
  useAddContactMutation, useUpdateContactMutation, useRemoveContactMutation,
  useGetClientRunningQuery, useGetServersQuery, useGetServerQuery, useCreateServerMutation, useUpdateServerMutation, useArchiveServerMutation,
  useSetHostKeyMutation, useRevertHostKeyMutation, useGetClientChoicesQuery, useSetPinMutation, useSetInstalledMutation,
  useSetCostMutation, useStartMaintenanceMutation, useEndMaintenanceMutation, useSetBusinessSourceMutation,
} = fleetApi;
