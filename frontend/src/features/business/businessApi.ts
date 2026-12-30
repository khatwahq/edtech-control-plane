import { api } from "@/lib/api/api";
import type { PeriodParams } from "@/lib/period";

/** The page of one client's business numbers. */
export const businessPath = (clientId: string) => `/clients/${encodeURIComponent(clientId)}/business`;

/** Orders of one currency: how many, and their amount (a sum, never one order). */
export interface Orders {
  currency: string;
  count: number | null;
  amount: number | null;
}

/** One day's business numbers of a client: counts and sums only. null = not measured (or no report that day). */
export interface BusinessDay {
  day: string;
  students_total: number | null;
  active_7d: number | null;
  active_30d: number | null;
  registrations: number | null;
  orders: Orders[];
  /** Days only: whether the orders were measured. With `orders` empty, true is "no orders" and false "not measured". */
  orders_known?: boolean;
  watch_hours: number | null;
  exam_attempts: number | null;
  interactive_answers: number | null;
  daily_actions: number | null;
}

/** One month: per-day counters and orders summed, the totals from the month's last day with numbers. */
export interface BusinessMonth extends Omit<BusinessDay, "day"> {
  month: string;
  /** Days of the month with numbers. */
  days: number;
}

export interface ClientBusiness {
  client: { id: string; name: string; status: string };
  /** Whether the client has a server whose business numbers count (its business source). */
  source_set: boolean;
  /** The "no business source" warning: no source and two or more servers in service, ready or in maintenance (the panel does not guess). */
  source_missing?: boolean;
  today: string;
  latest: (BusinessDay & { sampled_at: string }) | null;
  /** The last 30 days, oldest first, today last. */
  days: BusinessDay[];
  /** The last 12 months, oldest first, this month last. */
  months: BusinessMonth[];
  /** Only with ?period=: the days it covers; `days` is then the period's days (empty when it is over 92 days long) and `months` its months. */
  period?: { name: string; from: string; to: string };
  /** The month series was cut to the newest 120 months. */
  series_truncated?: boolean;
}

export interface BusinessClient {
  id: string;
  name: string;
  status: string;
  latest_day: string | null;
}

/** Read only, with clients.business_metrics: no write, no export (decision 22). */
export const businessApi = api.injectEndpoints({
  endpoints: (build) => ({
    getBusinessClients: build.query<{ results: BusinessClient[]; truncated: boolean }, void>({
      query: () => "business/clients/",
    }),
    getClientBusiness: build.query<ClientBusiness, { clientId: string; period?: PeriodParams }>({
      query: ({ clientId, period }) => ({ url: `clients/${encodeURIComponent(clientId)}/business/`, params: period }),
    }),
  }),
});

export const { useGetBusinessClientsQuery, useGetClientBusinessQuery } = businessApi;
