import { Check, ChevronRight, Info, TriangleAlert } from "lucide-react";
import { type ReactNode, useState } from "react";

import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Spinner } from "@/components/ui/spinner";
import { StatusBadge } from "@/components/ui/status-badge";
import { type BusinessDay, type BusinessMonth, type Orders, useGetClientBusinessQuery } from "@/features/business/businessApi";
import { useT } from "@/i18n";
import { cairoDayOf, formatClock, formatDayRange, formatDayShortIn, formatMonthIn, formatRelativeDay } from "@/lib/datetime";
import type { PeriodParams } from "@/lib/period";
import { Mono, Money } from "@/pages/designV2/Board";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { niceMax, orderCount } from "./activityMath";
import { Card } from "./parts";

type Point = BusinessDay | BusinessMonth;
type Tx = (en: string) => string;

const count = (value: number | null | undefined) => (value === null || value === undefined ? "—" : value.toLocaleString("en-US", { maximumFractionDigits: 1 }));
const amountText = (value: number | null) => (value === null ? "—" : value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));

/** Five labels along a chart's days (first, last and three between), each point at most once. */
function labelIndexes(length: number): number[] {
  if (length <= 5) return Array.from({ length }, (_, index) => index);
  return [...new Set([0, 1, 2, 3, 4].map((step) => Math.round((step * (length - 1)) / 4)))];
}

/**
 * One bar chart of the history: a tick column, hairline guides and a bar per day (or month). A value not measured is no
 * bar. The bars are drawn for the eye only: a hidden list says the same numbers to a screen reader.
 */
function BarCard({ title, points, value, label }: { title: string; points: Point[]; value: (point: Point) => number | null; label: (point: Point) => string }) {
  const tx = useBoardText();
  const values = points.map(value);
  const top = niceMax(Math.max(0, ...values.filter((entry): entry is number => entry !== null)));
  const axis = [0, top / 2, top];
  return (
    <Card title={tx(title)}>
      {values.every((entry) => entry === null) ? (
        <p className="m-0 flex h-[150px] items-center justify-center text-[13px] text-t3">{tx("No numbers in this period.")}</p>
      ) : <figure aria-label={tx(title)} className="m-0">
      <ul className="sr-only">
        {points.map((point, index) => <li key={index}>{label(point)} {values[index] === null ? tx("no data") : count(values[index])}</li>)}
      </ul>
      <div aria-hidden="true" className="flex gap-2.5">
        {/* the board's 38 px holds "14,000"; a longer number widens the column (6.6 px a digit) */}
        <div style={{ width: Math.max(38, Math.ceil(count(top).length * 6.6)) }} className="relative h-[150px] shrink-0">
          {axis.map((tick, index) => <span key={index} style={{ bottom: `${index * 50}%` }} className="absolute inset-x-0 flex h-0 items-center justify-end"><Mono className="text-[11px] text-t3">{count(tick)}</Mono></span>)}
        </div>
        <div className="@container flex min-w-0 flex-1 flex-col gap-2">
          <div className="relative h-[150px]">
            {[0, 50, 100].map((at) => <span key={at} style={{ bottom: `${at}%` }} className="absolute inset-x-0 h-px bg-line" />)}
            <div className="absolute inset-0 flex items-end gap-[3px]">
              {points.map((point, index) => (
                <span key={index} title={`${label(point)}: ${count(values[index])}`} style={{ height: `${((values[index] ?? 0) / top) * 100}%` }} className="flex-1 rounded-t-[3px] bg-primary" />
              ))}
            </div>
          </div>
          <div className="flex justify-between">{labelIndexes(points.length).map((at, index) => <span key={at} className={`whitespace-nowrap text-[11px] text-t3 ${index % 2 ? "@max-xs:hidden" : ""}`}>{label(points[at]!)}</span>)}</div>
        </div>
      </div>
      </figure>}
    </Card>
  );
}

function Tile({ label, value, sub }: { label: string; value: string; sub?: ReactNode }) {
  return (
    <div role="group" aria-label={`${label}: ${value}`} className="flex min-w-0 flex-col gap-1.5 rounded-xl border border-line px-[18px] py-4">
      <span className="text-meta font-medium text-t3">{label}</span>
      <Mono className={`self-start font-sans font-semibold ${value.length > 7 ? "text-[28px] max-sm:text-[20px]" : "text-[28px]"} leading-[1.1] tracking-[-0.03em] text-t1`}>{value}</Mono>
      {sub && <span className="text-[12px] text-t3 ar:text-[12.5px]">{sub}</span>}
    </div>
  );
}

/** One currency's amount: EGP as the board's Money, any other currency as "USD 18.75". */
function Earned({ order, tx, main }: { order: Orders; tx: Tx; main: boolean }) {
  const amount = amountText(order.amount);
  const money = order.currency === "EGP"
    ? <Money amount={amount} num={main ? "text-[13px] font-medium text-t2" : "text-[12px] text-t3"} unit={main ? "text-[11px] font-medium text-t2" : "text-[11px] text-t3"} />
    : <Mono className={main ? "text-[13px] font-medium text-t2" : "text-[12px] text-t3"}>{`${order.currency} ${amount}`}</Mono>;
  return <span>{money} {tx("earned")}</span>;
}

/**
 * The Business view (board "Activity, business numbers"): the latest reported day's counts and totals, then the 30-day
 * and 12-month history. Counts and sums only, never a student name. Source: GET clients/<id>/business/. The client's own
 * numbers page passes `period`: its filter stands beside "History", and it adds the two charts the board leaves out.
 */
export function BusinessView({ clientId, period }: {
  clientId: string; period?: { params: PeriodParams; picked: boolean; filter: ReactNode; truncatedText: string };
}) {
  const tx = useBoardText();
  const { language } = useT();
  const { currentData: data, error, refetch } = useGetClientBusinessQuery({ clientId, period: period?.params });
  const [chosen, setRange] = useState("days");
  const [more, setMore] = useState(false);

  if (error) return <QueryError title={tx("This client's business numbers could not be loaded")} error={error} retry={refetch} />;
  // a period answers the days it covers (up to 92 of them), else its months: nothing to switch between
  const picked = Boolean(period?.picked);
  const range = picked ? (data?.days.length ? "days" : "months") : chosen;
  if (!data) return <div className="flex justify-center py-10"><Spinner /></div>;
  const latest = data.latest;
  const warning = data.source_missing && (
    <div role="status" className="flex items-start gap-2.5 rounded-lg bg-warn-tint px-3.5 py-3 text-meta leading-[1.65] text-warn-text">
      <TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 shrink-0" />
      <span>{tx("No business source: this client has more than one server in service and none is chosen to count its numbers, so no new numbers are counted.")}</span>
    </div>
  );
  if (!latest) {
    return (
      <div className="flex flex-col gap-4">
        {warning}
        <div className="rounded-xl border border-dashed border-line px-4 py-10 text-center">
          <div className="text-[14px] font-semibold text-t1 ar:text-[15px]">{tx("No business numbers yet")}</div>
          <div className="mt-1 text-[13px] text-t3 ar:text-[13.5px]">
            {data.source_set ? tx("The client's server has not reported numbers yet. They appear after its first report.") : data.source_missing
              ? tx("No server counts for this client: it has more than one server in service and none is chosen yet.")
              : tx("No server counts for this client yet. When it has one server in service, that server is chosen.")}
          </div>
        </div>
      </div>
    );
  }

  const when = formatRelativeDay(latest.day, data.today);
  const fresh = when === "today" || when === "yesterday";
  const sampledDay = cairoDayOf(latest.sampled_at);
  const time = formatClock(latest.sampled_at);
  const updated = sampledDay === data.today
    ? tx("Updated today at {time}").replace("{time}", time)
    : tx("Updated {day} at {time}").replace("{day}", formatDayShortIn(sampledDay, language)).replace("{time}", time);
  const mainOrder = latest.orders.find((order) => order.currency === "EGP") ?? latest.orders[0];
  const others = latest.orders.filter((order) => order !== mainOrder);

  const points: Point[] = range === "days" ? data.days : data.months;
  const label = (point: Point) => ("day" in point ? formatDayShortIn(point.day, language) : formatMonthIn(point.month, language));
  const chart = (title: string, value: (point: Point) => number | null) => <BarCard key={`${range}-${title}`} title={title} points={points} value={value} label={label} />;

  return (
    <div className="flex flex-col gap-6">
      {warning}
      <div className="flex flex-col gap-[5px]">
        <h2 className="m-0 text-[19px] font-semibold text-t1 ar:text-[20px]">
          {when === "today" ? tx("Today") : when === "yesterday" ? tx("Yesterday") : null}{fresh && " · "}
          <span className={fresh ? "font-mono text-[15px] font-normal text-t2 ar:font-sans ar:text-[12.5px]" : ""}>{formatDayShortIn(latest.day, language)}</span>
        </h2>
        <span className="flex items-center gap-2 text-meta text-t3">
          {fresh
            ? <StatusBadge tone="ok" dot className="h-[22px]"><Check aria-hidden="true" strokeWidth={2} className="size-3" />{tx("Reporting normally")}</StatusBadge>
            : <StatusBadge tone="warn" dot className="h-[22px]">{tx("Report is late")}</StatusBadge>}
          {updated}
        </span>
      </div>
      <div className="grid grid-cols-2 gap-4 min-[900px]:grid-cols-3">
        <Tile label={tx("Orders")} value={count(orderCount(latest.orders, latest.orders_known))}
          sub={mainOrder && <span className="flex flex-col gap-[3px]"><Earned order={mainOrder} tx={tx} main />{others.map((order) => <Earned key={order.currency} order={order} tx={tx} main={false} />)}</span>} />
        <Tile label={tx("New registrations")} value={count(latest.registrations)} />
        <Tile label={tx("Active students")} value={count(latest.active_7d)} sub={`${count(latest.active_30d)} ${tx("in the last 30 days")}`} />
        <Tile label={tx("Total students")} value={count(latest.students_total)} />
        <Tile label={tx("Exam attempts")} value={count(latest.exam_attempts)} />
        <Tile label={tx("Watch hours")} value={count(latest.watch_hours)} />
      </div>
      <div className="flex items-start gap-2.5 rounded-lg bg-soft px-3.5 py-3 text-meta leading-[1.65] text-t2">
        <Info aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 shrink-0 text-t3" />
        <span>{tx("No exchange rate is applied. The main figure is in EGP and other currencies show below it as their own amounts. To confirm: the rate source, if a combined total is ever wanted.")}</span>
      </div>
      <div className="rounded-xl border border-line">
        <Button variant="bare" size="bare" type="button" aria-expanded={more} onClick={() => setMore(!more)} className="flex w-full items-center gap-2.5 min-h-[42px] whitespace-normal py-2 px-4 text-start leading-[normal]">
          <ChevronRight aria-hidden="true" strokeWidth={1.75} className={`size-3.5 text-t3 ${more ? "rotate-90" : "rtl:rotate-180"}`} />
          <span className="text-[13.5px] font-medium text-t2 ar:text-[14px]">{tx("More numbers")}</span>
          <span className="ms-auto text-[12px] font-normal text-t3 ar:text-[12.5px]">{tx("Student actions, answers inside videos, and their charts")}</span>
        </Button>
        {more && (
          <div className="flex flex-col gap-4 border-t border-line p-4">
            <div className="grid grid-cols-2 gap-4 min-[900px]:grid-cols-3">
              <Tile label={tx("Student actions")} value={count(latest.daily_actions)} />
              <Tile label={tx("Answers inside videos")} value={count(latest.interactive_answers)} />
            </div>
            <div className="grid grid-cols-1 gap-4 min-[900px]:grid-cols-2">
              {chart("Student actions", (point) => point.daily_actions)}
              {chart("Answers inside videos", (point) => point.interactive_answers)}
            </div>
          </div>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="m-0 text-[17px] font-semibold text-t1 ar:text-[18px]">{tx("History · section")}</h2>
        {period && <span className="flex min-w-0 max-w-full">{period.filter}</span>}
        {!picked && <span className="ms-auto"><SegmentedControl size="sm" className="[&>button]:h-[22px]" label={tx(period ? "Days or months" : "Period")} value={range} onValueChange={setRange} options={[{ value: "days", label: tx("30 days") }, { value: "months", label: tx("12 months") }]} /></span>}
      </div>
      {picked && data.period && (
        <p className="m-0 -mt-3 text-meta text-t3">{formatDayRange(data.period.from, data.period.to, language)}{data.series_truncated && ` · ${period?.truncatedText}`}</p>
      )}
      {period && range === "months" && (
        <p className="m-0 -mt-3 text-meta text-t3">{tx("Per month: the day counters and orders added up, the student totals as on the month's last day with numbers.")}</p>
      )}
      <div className="grid grid-cols-1 gap-4 min-[900px]:grid-cols-2">
        {chart("Orders", (point) => orderCount(point.orders, point.orders_known))}
        {chart("New registrations", (point) => point.registrations)}
        {chart("Active students (30 days)", (point) => point.active_30d)}
        {chart("Watch hours", (point) => point.watch_hours)}
        {period && chart("Exam attempts", (point) => point.exam_attempts)}
        {period && chart("Total students", (point) => point.students_total)}
      </div>
    </div>
  );
}
