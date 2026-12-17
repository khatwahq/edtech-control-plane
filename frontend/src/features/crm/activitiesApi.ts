import type { Page } from "@/features/fleet/fleetApi";
import { api } from "@/lib/api/api";

import type { Activity } from "./crmApi";

export interface FeedActivity extends Pick<Activity, "id" | "kind" | "outcome" | "occurred_at" | "duration_minutes" | "body" | "author" | "author_name"> {
  prospect: string;
  prospect_name: string;
  prospect_stage: string;
  prospect_deleted: boolean;
}

export interface ActivityFeedQuery {
  period?: string;
  user?: string;
  lead_type?: string;
  kind?: string;
  page?: number;
}

export const activitiesApi = api.injectEndpoints({
  endpoints: (build) => ({
    getActivities: build.query<Page<FeedActivity>, ActivityFeedQuery>({
      query: ({ period, user, lead_type, kind, page }) => {
        const params = new URLSearchParams();
        if (period && period !== "today") params.set("period", period);
        if (user && user !== "all") params.set("user", user);
        if (lead_type && lead_type !== "all") params.set("lead_type", lead_type);
        if (kind && kind !== "all") params.set("kind", kind);
        if (page && page > 1) params.set("page", String(page));
        const search = params.toString();
        return search ? `crm/activities/?${search}` : "crm/activities/";
      },
      providesTags: ["Prospects"],
    }),
  }),
});

export const { useGetActivitiesQuery } = activitiesApi;
