import { api } from "@/lib/api/api";
import type { Page } from "@/features/fleet/fleetApi";

import type { FollowUp } from "./crmApi";

/**
 * "My follow-ups" and the in-app reminders (docs/design/crm.md §5.2, §5.3, §6; PR C5). Done, Reschedule and Cancel are
 * crmApi's mutations: they refresh the "Prospects" tag, which every query here provides, so a write refreshes the
 * list, the pills, the strip and the sidebar's badge together. No answer here carries a contact.
 */

export type FollowUpTab = "overdue" | "today" | "upcoming" | "done";

/** `assignee`: "me" (the default), or at scope all "anyone" or a person's id (§5.3). */
export interface FollowUpQuery {
  tab?: FollowUpTab;
  /** A Cairo day of the strip (YYYY-MM-DD): the open follow-ups due that day, instead of a tab. */
  day?: string;
  assignee?: string;
  page?: number;
}

export interface StripDay {
  date: string;
  count: number;
  today: boolean;
}

export interface FollowUpCounts {
  tabs: Record<FollowUpTab, number>;
  days: StripDay[];
}

export interface FollowUpReminders {
  /** How many of MY follow-ups are due or overdue now: the sidebar's badge. */
  attention: number;
  /** My due and overdue follow-ups, earliest first (at most 20): the bell's list. */
  items: FollowUp[];
  /** ALL my due follow-ups whose pop-up no tab or device has shown yet (PR C-B). */
  to_remind: FollowUp[];
  /** My own switch "Play a sound for due follow-ups" (ON until I turn it off). */
  play_sound: boolean;
}

/** Every polling option of the sidebar's poll: once a minute, and not while the tab is hidden or unfocused. */
export const REMINDERS_POLL = { pollingInterval: 60_000, skipPollingIfUnfocused: true } as const;

function query(path: string, values: object) {
  const params = new URLSearchParams();
  for (const [key, raw] of Object.entries(values)) {
    const value = raw === undefined || raw === null ? "" : String(raw);
    if (!value || (key === "page" && value === "1") || (key === "assignee" && value === "me")) continue;
    params.set(key, value);
  }
  const search = params.toString();
  return search ? `${path}?${search}` : path;
}

export const followUpsApi = api.injectEndpoints({
  endpoints: (build) => ({
    getMyFollowUps: build.query<Page<FollowUp>, FollowUpQuery>({
      query: (values) => query("crm/follow-ups/", values),
      providesTags: ["Prospects"],
    }),
    getFollowUpCounts: build.query<FollowUpCounts, { assignee?: string }>({
      query: (values) => query("crm/follow-ups/counts/", values),
      providesTags: ["Prospects"],
    }),
    // a background poll: a failure is not worth a toast; the next poll tries again
    getFollowUpReminders: build.query<FollowUpReminders, void>({
      query: () => "crm/follow-ups/reminders/",
      providesTags: ["Prospects", "CrmPreferences"], // the poll carries my sound switch
      extraOptions: { silent: true },
    }),
    getCrmPreferences: build.query<{ play_sound: boolean }, void>({
      query: () => "crm/preferences/",
      providesTags: ["CrmPreferences"],
    }),
    setCrmPreferences: build.mutation<{ play_sound: boolean }, { play_sound: boolean }>({
      query: (body) => ({ url: "crm/preferences/", method: "PUT", body }),
      invalidatesTags: ["CrmPreferences"], // the switch's own query and the reminders poll that carries it; no lead list reloads
    }),
    /** `show` is true for the first caller only, across tabs and devices: only then is the toast shown. */
    markReminded: build.mutation<{ show: boolean }, string>({
      query: (followUpId) => ({ url: `crm/follow-ups/${encodeURIComponent(followUpId)}/reminded/`, method: "POST", body: {} }),
      extraOptions: { silent: true },
    }),
  }),
});

export const {
  useGetMyFollowUpsQuery, useGetFollowUpCountsQuery, useGetFollowUpRemindersQuery, useMarkRemindedMutation,
  useGetCrmPreferencesQuery, useSetCrmPreferencesMutation,
} = followUpsApi;
