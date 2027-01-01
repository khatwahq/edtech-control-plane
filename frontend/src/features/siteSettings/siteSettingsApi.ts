import type { AppDispatch } from "@/app/store";
import { api } from "@/lib/api/api";

/**
 * What a client's students see of its contact details and payment numbers, as each of its servers has it (backend
 * clients/<id>/site-settings/). The panel only asks: a job per server reads or changes the file there. The one place with
 * this API's types and calls. The values are held in memory only: never in an address, a toast, the console or the
 * browser's storage.
 */
export interface SiteContact { phone: string | null; whatsapp: string | null; email: string | null; address: string | null; address_en: string | null }
export interface SitePayment { instapay: string | null; wallet: string | null; instructions: string | null }

export type SiteJobReason = "changed_meanwhile" | "open_timed_exams" | "bad_value" | "unfinished_change" | "config" | "not_offered" | "deploy_running" | "unfinished_deploy"
  | "not_healthy_before" | "unreachable" | "rolled_back" | "rollback_failed" | "no_answer" | "not_applied" | "not_allowed" | "write_failed" | "internal";

export interface SiteJob {
  id: string;
  action: "show" | "set";
  state: "queued" | "running" | "done" | "failed" | "unclear";
  /** `finished`: a change that had been cut off is in force now. */
  result: "updated" | "unchanged" | "finished" | null;
  /** A SiteJobReason; a newer API may add one, which is then said in general words. */
  reason: string | null;
  /** The value the server refused, such as "contact.phone". */
  field: string | null;
  at: string;
}

export interface SiteServer {
  server: string;
  name: string;
  stage: "uat" | "live";
  /** `not_offered`: the server's scripts or its release are older than this function. `unreachable`: the last read failed, for whatever reason (`job.reason`). */
  state: "known" | "never_read" | "not_offered" | "unreachable";
  /**
   * true: an earlier change was cut off. The values are those in the server's file, and the site may still run with the
   * ones before. Every change to this server then needs both edit permissions and goes to it alone. null: not known.
   */
  unfinished_change: boolean | null;
  read_at: string | null;
  /** In it, null is "not set here: the site shows what was built into it", and "" is "nothing is shown". */
  contact: SiteContact | null;
  /** In it, null and "" are the same: nothing is shown. Only text and "" are ever sent. null also when the person may not see it (`can_edit.payment` is false then). */
  payment: SitePayment | null;
  /** Students inside a timed exam at the last read; null: the server could not say. */
  open_timed_exams: number | null;
  changed_at: string | null;
  changed_by: string | null;
  /** What ran last, a read or a change. */
  job: SiteJob | null;
  /** The last change (`set`), also after a later read. The API settles an unclear one itself; it is shown as it stands. */
  last_change: SiteJob | null;
}

export interface SiteSettings {
  /** Another number when a stored value or the list of servers changes. It is no counter: compare it for equality only. */
  version: number;
  can_edit: { contact: boolean; payment: boolean };
  /** The servers that are set up; a planned one is not in it. */
  servers: SiteServer[];
}

/** One change: only the changed keys, to the servers the person was shown. With no key it finishes the cut-off change of its one server. */
export interface SiteChange {
  version: number;
  servers: string[];
  contact: Partial<Record<keyof SiteContact, string>>;
  payment: Partial<Record<keyof SitePayment, string>>;
  /** A changed InstaPay or wallet value, typed a second time; "" when it is emptied on purpose. */
  confirm_payment: { instapay?: string; wallet?: string };
  accept_open_exams: boolean;
}

/** Who may open the Brand & look tab for this card alone. What a person may change is the API's `can_edit`. */
export const siteEditors = ["clients.contact_edit", "clients.payment_edit"];

const path = (clientId: string, rest = "") => `clients/${encodeURIComponent(clientId)}/site-settings/${rest}`;

export const siteSettingsApi = api.injectEndpoints({
  endpoints: (build) => ({
    getSiteSettings: build.query<SiteSettings, string>({
      query: (clientId) => path(clientId),
      providesTags: ["SiteSettings"],
      extraOptions: { silent: true },
    }),
    /** Reads every server again. Only for a person with one of the two edit permissions, and not for an archived client. */
    refreshSiteSettings: build.mutation<SiteSettings, string>({
      query: (clientId) => ({ url: path(clientId, "refresh/"), method: "POST" }),
      extraOptions: { silent: true },
      onQueryStarted: async (clientId, { dispatch, queryFulfilled }) => {
        const answer = await queryFulfilled.catch(() => undefined);
        if (answer) void dispatch(siteSettingsApi.util.upsertQueryData("getSiteSettings", clientId, answer.data));
      },
    }),
    changeSiteSettings: build.mutation<SiteSettings, { clientId: string; change: SiteChange; /** Aborted when its form is gone: no code is asked for any more. */ wanted?: AbortSignal }>({
      query: ({ clientId, change, wanted }) => ({ url: path(clientId), method: "POST", body: change, wanted }),
      extraOptions: { silent: true },
      onQueryStarted: async ({ clientId }, { dispatch, queryFulfilled }) => {
        const answer = await queryFulfilled.catch(() => undefined);
        if (answer) void dispatch(siteSettingsApi.util.upsertQueryData("getSiteSettings", clientId, answer.data));
      },
      // refused: what the page shows may be behind
      invalidatesTags: (_result, error) => (error ? ["SiteSettings"] : []),
    }),
  }),
});

/**
 * What stands there now, by a read that began after `since`. One that was already under way may have been answered before
 * a change arrived, so it does not count. null: it could not be read.
 */
export const readSince = (clientId: string, since: number) => async (dispatch: AppDispatch): Promise<SiteSettings | null> => {
  for (;;) {
    const read = await dispatch(siteSettingsApi.endpoints.getSiteSettings.initiate(clientId, { forceRefetch: true, subscribe: false }));
    if ((read.startedTimeStamp ?? 0) >= since) return read.isSuccess ? read.data : null;
  }
};

export const { useGetSiteSettingsQuery, useRefreshSiteSettingsMutation, useChangeSiteSettingsMutation } = siteSettingsApi;
