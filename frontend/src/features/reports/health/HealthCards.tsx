import { Fragment } from "react";

import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { Mono } from "@/features/finance/expenses/bits";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";
import { formatMonthLongIn, formatMonthNameIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { Columns } from "../kit/Columns";
import { ClientName } from "../kit/Figures";
import { CardNote, ReportCard } from "../kit/ReportCard";
import { ReportTable } from "../kit/ReportTable";
import { FILL } from "../kit/tones";
import { type Feature, FEATURES, type HealthPart, type HealthReport, type HealthRow, type HealthState } from "../reportsApi";
import { CLIENTS, counted, countText, percentOf } from "../words";
import { FEATURE, STATE, UNREPORTED } from "./words";

type Placed = HealthRow & { growth_bp: number; active_share_bp: number };
const HEIGHT = 175;

/** The ends and the step of an axis in basis points: whole tens of percent around the values, zero always in it, never past 100%. */
function span(values: number[]): { low: number; high: number; step: number } {
  const low = Math.max(-100, Math.min(-10, Math.floor(Math.min(...values) / 1000) * 10));
  const high = Math.min(100, Math.max(10, Math.ceil(Math.max(...values) / 1000) * 10));
  const step = [10, 20, 50].find((one) => (high - low) / one <= 7) ?? 50;
  return { low: Math.floor(low / step) * step * 100, high: Math.ceil(high / step) * step * 100, step: step * 100 };
}

/** Growth across, activity up: who is falling and quiet at the same time. */
export function ScatterCard({ report }: { report: HealthReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Who is growing and who is falling?");
  const rows = report.rows.filter((row): row is Placed => row.growth_bp !== null && row.active_share_bp !== null);
  if (rows.length === 0) return <ReportCard title={title} chart={<CardNote>{fill("Growth needs reports 30 days apart. No client has them yet.")}</CardNote>} />;
  const both = rows.filter((row) => row.growth_bp < 0 && row.active_share_bp < 2000);
  const sub = both.length > 0 ? fill("{clients} falling, with few active students: worth a call this week.", { clients: counted(both.length, language, CLIENTS) }) : fill("No client is falling with few active students.");
  const x = span(rows.map((row) => row.growth_bp));
  const top = Math.min(10_000, Math.max(2000, Math.ceil(Math.max(...rows.map((row) => row.active_share_bp)) / 1000) * 1000));
  const across = (bp: number) => ((Math.min(x.high, Math.max(x.low, bp)) - x.low) / (x.high - x.low)) * 100;
  const up = (bp: number) => (Math.min(top, bp) / top) * 100;
  const marks = Array.from({ length: Math.round((x.high - x.low) / x.step) + 1 }, (_, index) => x.low + index * x.step);
  const signed = (bp: number) => (bp > 0 ? `+${percentOf(bp)}` : percentOf(bp));
  const left = report.rows.length - rows.length;
  return (
    <ReportCard title={title} sub={sub} foot={left > 0 ? fill("{clients} not drawn: no growth is known for them yet.", { clients: counted(left, language, CLIENTS) }) : undefined}
      chart={(
        <TooltipProvider delayDuration={100}>
          <div className="flex gap-2 pt-1.5">
            <div aria-hidden="true" className="relative w-[34px] flex-none" style={{ height: HEIGHT }}>
              {[0, 0.5, 1].map((tick) => <div key={tick} className="absolute inset-x-0 flex h-0 items-center" style={{ bottom: `${tick * 100}%` }}><Mono className="text-[10.5px] text-t3">{percentOf(tick * top)}</Mono></div>)}
            </div>
            <div className="min-w-0 flex-1 px-5">
              <div className="relative" style={{ height: HEIGHT }}>
                {[0, 0.5, 1].map((tick) => <div key={tick} aria-hidden="true" className="absolute inset-x-0 h-px bg-line" style={{ bottom: `${tick * 100}%` }} />)}
                <div aria-hidden="true" className="absolute inset-y-0 w-px bg-line-panel" style={{ insetInlineStart: `${across(0)}%` }} />
                {rows.map((row) => {
                  const said = `${row.client.name}: ${fill("growth {a}, active in the week {b}", { a: percentOf(row.growth_bp), b: percentOf(row.active_share_bp) })}`;
                  return (
                    <Tooltip key={row.client.id} content={said}>
                      <span role="img" aria-label={said} className={cn("absolute size-3 rounded-full ring-1 ring-surface", FILL[STATE[row.state].fill])}
                        style={{ insetInlineStart: `calc(${across(row.growth_bp)}% - 6px)`, bottom: `calc(${up(row.active_share_bp)}% - 6px)` }} />
                    </Tooltip>
                  );
                })}
              </div>
              <div aria-hidden="true" className="relative mt-2 h-4">
                {marks.map((mark) => <span key={mark} className="absolute flex w-0 justify-center" style={{ insetInlineStart: `${across(mark)}%` }}><Mono className="text-[10.5px] text-t3">{signed(mark)}</Mono></span>)}
              </div>
            </div>
          </div>
          <p className="m-0 text-[12px] text-t3">{fill("Across: growth. Up: active in the week.")}</p>
        </TooltipProvider>
      )}
      table={<ReportTable label={title} columns={[{ key: "client", head: fill("Client · section") }, { key: "growth", head: fill("Growth") }, { key: "active", head: fill("Active in the week") }]}
        rows={rows.map((row) => ({ key: row.client.id, cells: [<ClientName name={row.client.name} />, <Mono className={row.growth_bp < 0 ? "text-bad" : undefined}>{percentOf(row.growth_bp)}</Mono>, <Mono>{percentOf(row.active_share_bp)}</Mono>] }))} />} />
  );
}

const DRAWN: HealthState[] = ["healthy", "watch", "at_risk"];

/** How many clients were healthy, to watch and at risk at the end of each month. */
export function TrendCard({ report }: { report: HealthReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Is client health getting better or worse?");
  const rows = report.by_month;
  const scored = rows.filter((row) => DRAWN.some((state) => row[state] > 0)); // a month without a score is no starting point
  if (scored.length === 0) return <ReportCard title={title} chart={<CardNote>{fill("No client had a score in these months.")}</CardNote>} />;
  const [first, last] = [scored[0]!, scored.at(-1)!];
  const values = { a: first.at_risk, b: last.at_risk, first: formatMonthLongIn(first.month, language), last: formatMonthLongIn(last.month, language) };
  const sub = first === last ? fill("Only {month} has scores so far, so there is nothing to compare.", { month: values.first })
    : last.at_risk > first.at_risk ? fill("Worse: at risk went from {a} in {first} to {b} in {last}.", values)
    : last.at_risk < first.at_risk ? fill("Better: at risk went from {a} in {first} to {b} in {last}.", values) : fill("At risk is the same as in {first}: {b}.", { first: values.first, b: values.b });
  const names = rows.map((row) => formatMonthNameIn(row.month, language));
  return (
    <ReportCard title={title} sub={sub}
      chart={<Columns whole stacked labels={names} text={countText} series={DRAWN.map((state) => ({ label: fill(STATE[state].label), fill: STATE[state].fill, values: rows.map((row) => row[state]) }))} />}
      table={<ReportTable label={title} columns={[{ key: "month", head: fill("Month") }, ...[...DRAWN, "not_measured" as const].map((state) => ({ key: state, head: fill(STATE[state].label) }))]}
        rows={rows.map((row, index) => ({ key: row.month, cells: [names[index], ...[...DRAWN, "not_measured" as const].map((state) => <Mono key={state}>{countText(row[state])}</Mono>)] }))} />} />
  );
}

/** Which features each client really used in 30 days, of those the platform reports. */
export function FeaturesCard({ report }: { report: HealthReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Which features do clients really use?");
  const rows = report.rows.filter((row) => FEATURES.some((feature) => row.features[feature] !== null));
  const { used_by, not_reported } = report.features;
  const join = (words: string[]) => words.join(language === "ar" ? "، " : ", ");
  const missing = not_reported.length > 0 ? fill("The platform does not report these yet: {features}.", { features: join(not_reported.map((name) => fill(UNREPORTED[name] ?? name))) }) : undefined;
  if (rows.length === 0) return <ReportCard title={title} foot={missing} chart={<CardNote>{fill("No client sent a report in this time.")}</CardNote>} />;
  const share = (feature: Feature) => fill("{a} of {b}", { a: used_by[feature].clients, b: used_by[feature].of });
  const rare = FEATURES.filter((feature) => used_by[feature].of > 0 && used_by[feature].clients * 3 <= used_by[feature].of);
  const sub = rare.length > 0 ? fill("Used by a third of the clients or fewer: {features}.", { features: join(rare.map((feature) => `${fill(FEATURE[feature])} (${share(feature)})`)) }) : fill(FEATURES.every((feature) => used_by[feature].of > 0) ? "Every feature is used by more than a third of the clients." : "Every feature we have an answer for is used by more than a third of the clients.");
  const word = (value: boolean | null) => (value === null ? fill("not known") : value ? fill("uses it") : fill("does not use it"));
  return (
    <ReportCard title={title} sub={sub} foot={missing}
      chart={(
        <TooltipProvider delayDuration={100}>
          <div className="relative overflow-x-auto">
            <div className="grid min-w-[480px] items-center gap-1" style={{ gridTemplateColumns: `130px repeat(${FEATURES.length}, minmax(0, 1fr))` }}>
              <span />{FEATURES.map((feature) => <span key={feature} aria-hidden="true" className="text-center text-[11.5px] text-t3">{fill(FEATURE[feature])}</span>)}
              {rows.map((row) => (
                <Fragment key={row.client.id}>
                  <span dir="auto" title={row.client.name} className="block w-fit max-w-full truncate text-[12.5px] text-t2">{row.client.name}</span>
                  {FEATURES.map((feature) => {
                    const value = row.features[feature];
                    const said = `${row.client.name}, ${fill(FEATURE[feature])}: ${word(value)}`;
                    return <Tooltip key={feature} content={said}><span role="img" aria-label={said} className={cn("h-[22px] rounded", value === null ? "border border-dashed border-line-panel" : value ? "bg-primary" : "bg-soft")} /></Tooltip>;
                  })}
                </Fragment>
              ))}
            </div>
          </div>
        </TooltipProvider>
      )}
      table={<ReportTable label={title} columns={[{ key: "feature", head: fill("Feature") }, { key: "clients", head: fill("How many clients") }]}
        rows={FEATURES.map((feature) => ({ key: feature, cells: [fill(FEATURE[feature]), used_by[feature].of > 0 ? share(feature) : fill("not known")] }))} />} />
  );
}

const PART: Record<HealthPart, [string, string]> = {
  activity: ["Activity · report", "Active in the week, of all students"], growth: ["Growth", "The change in 30 days"], payment: ["Payment · report", "How many days late"], features: ["Features · report", "How many features they really use"],
};

/** How the score is made, from the server's own weights. */
export function RulesCard({ report }: { report: HealthReport }) {
  const fill = useFilledBoardText();
  const { points, healthy_from, watch_from } = report.rules;
  return (
    <ReportCard title={fill("How the score is made")} foot={fill("Healthy from {a}, to watch from {b}. A client with no report in 7 days, or with no students yet, gets no score.", { a: healthy_from, b: watch_from })}
      chart={(
        <div className="grid grid-cols-2 gap-3 min-[800px]:grid-cols-4">
          {(Object.keys(PART) as HealthPart[]).map((part) => (
            <div key={part} className="flex flex-col items-start gap-1">
              <bdi className="font-sans text-[20px] font-semibold tracking-[-0.03em] text-t1">{points[part]}%</bdi>
              <span className="text-[13.5px] font-semibold text-t1">{fill(PART[part][0])}</span>
              <span className="text-[12.5px] leading-[1.65] text-t3">{fill(PART[part][1])}</span>
            </div>
          ))}
        </div>
      )} />
  );
}
