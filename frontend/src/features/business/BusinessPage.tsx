import { ArrowLeft, BarChart3, BookOpen, Building2, Clock, GraduationCap, MousePointerClick, ShoppingCart, UserPlus, Users } from "lucide-react";
import { lazy, Suspense, type ReactNode, useState } from "react";
import { Link, useParams } from "react-router";

import { PageHeader } from "@/components/crm/PageHeader";
import { Badge } from "@/components/ui/badge";
import { EmptyState } from "@/components/ui/empty-state";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { RelativeDay } from "@/components/ui/when";
import { CLIENT_STATUS_LABELS, labelOf } from "@/features/fleet/labels";
import { NoBusinessSource } from "@/features/fleet/NoBusinessSource";
import { PeriodFilter } from "@/components/ui/period-filter";
import { useT } from "@/i18n";
import { formatDayShort, formatLongDay, formatMonth } from "@/lib/datetime";
import { usePeriod } from "@/lib/period";

import { type BusinessDay, type BusinessMonth, type Orders, businessPath, useGetBusinessClientsQuery, useGetClientBusinessQuery } from "./businessApi";

const TrendChart = lazy(() => import("./TrendChart"));

/** A chart's day label, "7 Dec" (the day is already a Cairo day: no zone shift). */
const dayLabel = formatDayShort;
/** A chart's month label, "Dec 2026". */
const monthLabel = formatMonth;

function number(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : value.toLocaleString();
}

function ordersText(orders: Orders[]): string {
  if (!orders.length) return "No orders";
  return orders.map((o) => `${number(o.count)} · ${o.amount === null ? "—" : o.amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${o.currency}`).join("; ");
}

function orderCount(orders: Orders[]): number | null {
  const counts = orders.map((o) => o.count).filter((count): count is number => count !== null);
  return counts.length ? counts.reduce((sum, count) => sum + count, 0) : null;
}

/** The CRM's info card (components/crm/InfoCard.tsx), with "—" for a number not measured. */
function Stat({ icon, name, value, detail, tone }: {
  icon: ReactNode; name: string; value: number | null; detail?: string; tone: "primary" | "yellow" | "red" | "green";
}) {
  const tones = {
    primary: { card: "bg-brand-soft", icon: "bg-primary" },
    yellow: { card: "bg-yellow_card_soft", icon: "bg-yellow_card" },
    red: { card: "bg-red_card_soft", icon: "bg-red_card" },
    green: { card: "bg-green_card_soft", icon: "bg-green_card" },
  }[tone];
  return (
    <div className={`w-full p-5 rounded-lg ${tones.card}`} role="group" aria-label={`${name}: ${number(value)}`}>
      <div className={`icon w-fit p-2 rounded-lg text-white ${tones.icon}`}>{icon}</div>
      <h2 className="text-2xl font-semibold mt-4">{number(value)}</h2>
      <h3 className="text-base font-medium mb-1 text-gray-800">{name}</h3>
      {detail && <p className="text-sm text-gray-700">{detail}</p>}
    </div>
  );
}

/** What the page shows, in one line (owner, F5b): its numbers come from each platform's own reports. */
const BUSINESS_SUBTITLE = "Daily students, orders and sales per client, from each platform's reports";

/**
 * The Business section's list (decision 21): the clients whose business page this person may open, with the last day
 * that has numbers. Needs clients.business_metrics only; it shows no server or contact detail.
 */
export function BusinessPage() {
  const { currentData, error, refetch } = useGetBusinessClientsQuery();
  const clients = currentData?.results;
  return (
    <div className="container min-w-0 space-y-6">
      <PageHeader title="Business numbers" subtitle={BUSINESS_SUBTITLE} />
      {error ? (
        <QueryError title="Could not load the clients" error={error} retry={refetch} />
      ) : !clients ? (
        <Spinner />
      ) : !clients.length ? (
        <EmptyState icon={Building2} title="No clients yet" description="A client's business numbers appear here once it is recorded." />
      ) : (
        <section aria-labelledby="business-clients" className="border border-border p-5 rounded-lg w-full shadow-md bg-white">
          <h2 id="business-clients" className="text-2xl font-medium mb-3">Clients</h2>
          <Table>
            <TableHeader>
              <TableRow><TableHead>Client</TableHead><TableHead>Status</TableHead><TableHead>Last day with numbers</TableHead></TableRow>
            </TableHeader>
            <TableBody>
              {clients.map((client) => (
                <TableRow key={client.id}>
                  <TableCell><Link className="font-medium text-primary-text hover:underline" to={businessPath(client.id)}>{client.name}</Link></TableCell>
                  <TableCell><Badge variant={client.status === "active" ? "success" : "secondary"}>{labelOf(CLIENT_STATUS_LABELS, client.status)}</Badge></TableCell>
                  <TableCell><RelativeDay value={client.latest_day} empty="No numbers yet" /></TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {currentData.truncated && <p className="mt-3 text-sm text-muted-foreground">Only the first 500 clients are listed.</p>}
        </section>
      )}
    </div>
  );
}

type Point = BusinessDay | BusinessMonth;
const CHARTS: { title: string; value: (point: Point) => number | null }[] = [
  { title: "New registrations", value: (p) => p.registrations },
  { title: "Orders", value: (p) => orderCount(p.orders) },
  { title: "Watch hours", value: (p) => p.watch_hours },
  { title: "Exam attempts", value: (p) => p.exam_attempts },
  { title: "Interactive answers", value: (p) => p.interactive_answers },
  { title: "Daily actions", value: (p) => p.daily_actions },
  { title: "Active students (30 days)", value: (p) => p.active_30d },
  { title: "Total students", value: (p) => p.students_total },
];

/**
 * One client's business numbers (design/observability.md §7.3): the latest day, and 30-day and 12-month charts. A
 * client page that needs clients.business_metrics only, so a business role sees it without any server access. Counts
 * and sums only; nothing here downloads, copies or exports (decision 22).
 */
export function ClientBusinessPage() {
  const { clientId = "" } = useParams();
  const { t, language } = useT();
  const period = usePeriod();
  const picked = period.choice.name !== "default";
  const { currentData: data, error, refetch } = useGetClientBusinessQuery({ clientId, period: period.params });
  const [chosen, setRange] = useState("days");
  const latest = data?.latest;
  // a period answers the days it covers (up to 92 of them), else its months: nothing to switch between
  const range = picked ? (data?.days.length ? "days" : "months") : chosen;
  const points: Point[] = data ? (range === "days" ? data.days : data.months) : [];
  const label = (point: Point) => ("day" in point ? dayLabel(point.day) : monthLabel(point.month));
  return (
    <div className="container min-w-0 space-y-6">
      <PageHeader title={data ? `${data.client.name}: business` : "Business numbers"} />
      <Link to="/business" className="inline-flex items-center gap-1 text-sm font-medium text-primary-text hover:underline">
        <ArrowLeft aria-hidden="true" className="h-4 w-4" />All clients
      </Link>
      {data?.source_missing && <NoBusinessSource />}
      {error ? (
        <QueryError title="Could not load this client's business numbers" error={error} retry={refetch} />
      ) : !data ? (
        <Spinner />
      ) : !latest ? (
        <EmptyState
          icon={BarChart3}
          title="No business numbers yet"
          description={data.source_set
            ? "The client's server has not reported business numbers yet. They appear after its first report."
            : data.source_missing
              ? "No server counts for this client: it has more than one server in service and none is chosen yet."
              : "No server counts for this client yet. When it has one server in service, that server is chosen; staff who manage servers can choose another."}
        />
      ) : (
        <>
          <section aria-labelledby="latest-heading" className="space-y-3">
            <h2 id="latest-heading" className="text-2xl font-medium">
              Latest day: <RelativeDay value={latest.day} today={data.today} />
            </h2>
            <p className="text-sm text-muted-foreground">
              Totals as last reported that day; the day's counters so far. Counts and sums only.
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
              <Stat tone="primary" icon={<Users className="h-5 w-5" />} name="Total students" value={latest.students_total} />
              <Stat tone="green" icon={<GraduationCap className="h-5 w-5" />} name="Active students, 7 days" value={latest.active_7d}
                detail={`30 days: ${number(latest.active_30d)}`} />
              <Stat tone="yellow" icon={<UserPlus className="h-5 w-5" />} name="New registrations" value={latest.registrations} />
              <Stat tone="red" icon={<ShoppingCart className="h-5 w-5" />} name="Orders" value={orderCount(latest.orders)} detail={ordersText(latest.orders)} />
              <Stat tone="primary" icon={<Clock className="h-5 w-5" />} name="Watch hours" value={latest.watch_hours} />
              <Stat tone="green" icon={<BookOpen className="h-5 w-5" />} name="Exam attempts" value={latest.exam_attempts} />
              <Stat tone="yellow" icon={<MousePointerClick className="h-5 w-5" />} name="Interactive answers" value={latest.interactive_answers} />
              <Stat tone="red" icon={<BarChart3 className="h-5 w-5" />} name="Daily actions" value={latest.daily_actions} />
            </div>
          </section>
          <section aria-labelledby="history-heading" className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 id="history-heading" className="text-2xl font-medium">History</h2>
              <div className="flex flex-wrap items-start gap-2">
                <PeriodFilter value={period.choice} onChange={period.setChoice} defaultLabel={t("period.defaultBusiness")} />
                {!picked && (
                  <Tabs value={range} onValueChange={setRange}>
                    <TabsList aria-label="Period">
                      <TabsTrigger value="days">30 days</TabsTrigger>
                      <TabsTrigger value="months">12 months</TabsTrigger>
                    </TabsList>
                  </Tabs>
                )}
              </div>
            </div>
            {picked && data?.period && (
              <p className="text-sm text-muted-foreground">
                {formatLongDay(data.period.from, language)} – {formatLongDay(data.period.to, language)}
                {data.series_truncated ? ` · ${t("period.truncated")}` : ""}
              </p>
            )}
            {range === "months" && (
              <p className="text-sm text-muted-foreground">
                Per month: the day counters and orders added up, the student totals as on the month's last day with numbers.
              </p>
            )}
            <Suspense fallback={<Spinner />}>
              <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
                {CHARTS.map((chart) => (
                  <TrendChart key={`${range}-${chart.title}`} title={chart.title}
                    points={points.map((point) => [label(point), chart.value(point)])} />
                ))}
              </div>
            </Suspense>
          </section>
        </>
      )}
    </div>
  );
}
