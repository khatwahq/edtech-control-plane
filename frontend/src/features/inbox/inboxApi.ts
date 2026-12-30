import type { Severity } from "@/features/alerts/alertsApi";
import type { Page } from "@/features/fleet/fleetApi";
import { api } from "@/lib/api/api";

export type InboxCategory = "needs_action" | "money" | "platform";
export const INBOX_CATEGORIES: InboxCategory[] = ["needs_action", "money", "platform"];

interface Named { id: string; name: string }

/** An alert as this person's inbox shows it (backend notifications.inbox): the state is theirs alone. */
export interface InboxItem {
  id: string;
  source: "alert";
  category: InboxCategory;
  kind: string;
  severity: Severity;
  state: "unread" | "read" | "done";
  /** Goes up when the alert gets worse; a mark names the revision it was made on. */
  revision: number;
  read_at: string | null;
  done_at: string | null;
  raised_at: string;
  cleared_at: string | null;
  acknowledged_at: string | null;
  /** The server's own English sentence. */
  text: string;
  link: string;
  subject_type: "panel" | "server" | "client";
  subject_id: string | null;
  /** Null for the panel itself, and for a name this person may not read; so are the typed fields below. */
  subject_name: string | null;
  client: Named | null;
  server: Named | null;
  invoice: {
    id: string; number: string; status: string; line_kinds: string[]; due_on: string | null; days_late: number;
    currency: string; exponent: number; total_minor: number | null; commission: "none" | "shown" | "hidden";
  } | null;
  vendor: (Named & { due_on: string; days_late: number }) | null;
  period: string | null;
}

export interface InboxCounts {
  unread: number;
  tabs: Record<"all" | InboxCategory, { total: number; unread: number }>;
}

interface Mark { id: string; revision: number }

/** The inbox changes on its own (alerts open, worsen and clear): asked again each minute while the tab is in front. */
export const INBOX_REFRESH = { pollingInterval: 60_000, skipPollingIfUnfocused: true } as const;

const mark = (action: "read" | "done" | "restore") => ({ id, revision }: Mark) =>
  ({ url: `inbox/${encodeURIComponent(id)}/${action}/`, method: "POST", body: { revision } });

export const inboxApi = api.injectEndpoints({
  endpoints: (build) => ({
    getInbox: build.query<Page<InboxItem>, { category: InboxCategory | ""; page: number }>({
      query: ({ category, page }) => {
        const params = new URLSearchParams();
        if (category) params.set("category", category);
        if (page > 1) params.set("page", String(page));
        const search = params.toString();
        return search ? `inbox/?${search}` : "inbox/";
      },
      providesTags: ["Inbox"],
      extraOptions: { silent: true },
    }),
    getInboxCounts: build.query<InboxCounts, void>({ query: () => "inbox/count/", providesTags: ["Inbox"], extraOptions: { silent: true } }),
    // A refused mark (409 stale_version: the alert got worse meanwhile) reloads the list too, so the item shows as it is now.
    markRead: build.mutation<InboxItem, Mark>({ query: mark("read"), invalidatesTags: ["Inbox"], extraOptions: { silent: true } }),
    markDone: build.mutation<InboxItem, Mark>({ query: mark("done"), invalidatesTags: ["Inbox"], extraOptions: { silent: true } }),
    restoreItem: build.mutation<InboxItem, Mark>({ query: mark("restore"), invalidatesTags: ["Inbox"], extraOptions: { silent: true } }),
    /** Only what the list showed, each with its revision: nobody marks what they have not seen. */
    markAllRead: build.mutation<InboxCounts & { marked: number }, Mark[]>({
      query: (items) => ({ url: "inbox/read-all/", method: "POST", body: { items } }),
      invalidatesTags: ["Inbox"],
      extraOptions: { silent: true },
    }),
  }),
});

export const {
  useGetInboxQuery, useGetInboxCountsQuery, useMarkReadMutation, useMarkDoneMutation, useRestoreItemMutation, useMarkAllReadMutation,
} = inboxApi;
