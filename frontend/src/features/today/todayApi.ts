import { api } from "@/lib/api/api";
import type { Alert, Severity } from "@/features/alerts/alertsApi";
import type { Page } from "@/features/fleet/fleetApi";
import type { FollowUpStatus } from "@/features/crm/crmApi";

/**
 * The Today page's summary read (`GET /api/today/`). The server returns only the sections this person may see, each built
 * with the scoped queryset of its own page: a section that is missing is a section the person is not allowed, never an
 * empty one (an empty one has `count: 0`). Every row carries what the inline action needs, the version included.
 */
const MAX_ALERT_PAGES = 5;

export interface Section<Row> {
  /** Every row there is, not only the ones listed. */
  count: number;
  results: Row[];
  /** Whether this person may act on the rows here (the inline buttons); the server decides again on each write. */
  can_act: boolean;
}

export interface TodayFollowUp {
  id: string;
  prospect: string;
  prospect_name: string;
  kind: string;
  title: string;
  due_on: string;
  due_time: string | null;
  status: FollowUpStatus;
  version: number;
}

export interface TodayAlert {
  id: string;
  /** Available from the Alerts list, absent from the Today summary. */
  kind?: Alert["kind"];
  severity: Severity;
  subject_type: "panel" | "server" | "client";
  text: string;
  /** A path of this panel, or "". */
  link: string;
  opened_at: string;
  times_seen: number;
  version: number;
}

export interface TodayInvoice {
  id: string;
  number: string | null;
  client: { id: string; name: string };
  currency: string;
  exponent: number;
  /** null while the commission is hidden from this person (no clients.business_metrics). */
  total_minor: number | null;
  commission: "shown" | "hidden";
  due_on: string;
  days_overdue: number;
}

export interface TodayOnboarding {
  id: string;
  client: { id: string; name: string; slug: string };
  current_step: string;
  steps_done: number;
  steps_total: number;
  updated_at: string;
}

export interface Today {
  sections: {
    follow_ups?: Section<TodayFollowUp>;
    alerts?: Section<TodayAlert> & { by_severity: Record<Severity, number> };
    invoices?: Section<TodayInvoice>;
    onboardings?: Section<TodayOnboarding>;
  };
}

/** Refresh when the window regains focus and once a minute (not while the tab is hidden): a work screen kept open all day. */
export const TODAY_REFRESH = { refetchOnFocus: true, pollingInterval: 60_000, skipPollingIfUnfocused: true } as const;

export const todayApi = api.injectEndpoints({
  endpoints: (build) => ({
    // every write that changes a row of a section (a follow-up done, an alert acknowledged, an onboarding saved)
    // invalidates one of these tags, so the page reloads by itself after an inline action
    getToday: build.query<Today, void>({
      async queryFn(_arg, _api, _options, baseQuery) {
        const summary = await baseQuery("today/");
        if (summary.error) return { error: summary.error };
        const today = summary.data as Today;
        const alerts = today.sections.alerts;
        if (!alerts || alerts.count < 2) return { data: today };

        // Today caps its preview at eight alerts and omits kind. Read the same open alerts from their list
        // so the counts include every member of a group, even when they span multiple pages.
        const results = new Map<string, TodayAlert>();
        // at most MAX_ALERT_PAGES pages (1,000 alerts): Today refreshes all day, so the walk stays bounded
        for (let page = 1; page <= MAX_ALERT_PAGES; page += 1) {
          const response = await baseQuery(`alerts/?state=open&page_size=200&page=${page}`);
          if (response.error) return { data: today };
          const batch = response.data as Page<Alert>;
          for (const alert of batch.results) results.set(alert.id, alert);
          if (!batch.next) break;
        }
        return { data: { sections: { ...today.sections, alerts: { ...alerts, results: [...results.values()] } } } };
      },
      providesTags: ["Prospects", "Alerts", "Invoices", "Onboarding"],
      extraOptions: { silent: true },
    }),
  }),
});

export const { useGetTodayQuery } = todayApi;
