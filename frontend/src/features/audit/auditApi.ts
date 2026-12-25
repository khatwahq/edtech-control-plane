import { api } from "@/lib/api/api";

/** One event as `GET /api/audit/` returns it (backend audit.serializers). Read only: the API has no write. */
export interface AuditEvent {
  seq: number;
  created_at: string;
  actor_id: string | null;
  actor_label: string;
  /** The person's name as it is now, when the server can still tell (never stored in the log). */
  actor_name?: string | null;
  action: string;
  /** The catalog's English label for the action (backend audit.catalog); absent from an older server. */
  action_label?: string;
  target_type: string;
  target_id: string;
  outcome: string;
  request_id: string;
  ip: string;
  details: unknown;
  hash: string;
}

export interface AuditPage {
  next: string | null;
  previous: string | null;
  results: AuditEvent[];
}

/** The server's filters (audit.views): every value is a string, empty means "not filtered". */
export interface AuditFilters {
  actor: string;
  action: string;
  target_type: string;
  target_id: string;
  outcome: string;
  since: string;
  until: string;
  cursor: string;
  /** The server's page size (50 by default, 200 at most); "" leaves the default. */
  page_size?: string;
}

/** The `cursor` of a page link the server returned, or "" (the link itself is never followed as a URL). */
export function cursorOf(link: string | null): string {
  if (!link) return "";
  try {
    return new URL(link, window.location.origin).searchParams.get("cursor") ?? "";
  } catch {
    return "";
  }
}

export const auditApi = api.injectEndpoints({
  endpoints: (build) => ({
    auditEvents: build.query<AuditPage, AuditFilters>({
      query: (filters) => {
        const params = new URLSearchParams();
        for (const [key, value] of Object.entries(filters)) if (value) params.set(key, value);
        const search = params.toString();
        return search ? `audit/?${search}` : "audit/";
      },
      extraOptions: { silent: true }, // the page shows its own error state
    }),
  }),
});

export const { useAuditEventsQuery } = auditApi;
