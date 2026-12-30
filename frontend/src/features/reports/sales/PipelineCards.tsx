import { useT } from "@/i18n";
import { formatMonthLongIn, formatMonthNameIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { Columns } from "../kit/Columns";
import { NotMeasured, RowMoney } from "../kit/Figures";
import { Meters } from "../kit/Meters";
import { CardNote, ReportCard } from "../kit/ReportCard";
import { ReportTable } from "../kit/ReportTable";
import type { SalesReport } from "../reportsApi";
import { counted, countText, DAYS, LEADS, moneyText, percentOf, shortText } from "../words";
import { nameOfSlug, parts } from "./words";

const mono = (text: string) => <span className="font-mono">{text}</span>;

/** A bar's value, next to the bar, then a share. */
function Pair({ value, share }: { value: string; share: string | null }) {
  return <span className="inline-flex items-baseline gap-1.5 font-mono"><bdi dir="ltr" className="font-semibold text-t1">{value}</bdi>{share !== null && <bdi dir="ltr" className="text-[11px] text-t3">{share}</bdi>}</span>;
}

/** The leads that came in each month, by where they came from. */
export function ArrivalsCard({ report }: { report: SalesReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("How many leads come in, and from where?");
  const months = report.new_by_month;
  const total = months.reduce((sum, row) => sum + row.count, 0);
  if (total === 0) return <ReportCard title={title} chart={<CardNote>{fill("No lead came in during these months.")}</CardNote>} />;
  const known = new Map(report.sources.rows.map((row) => [row.source, row.name]));
  const slugs = [...new Set(months.flatMap((row) => row.by_source.map((one) => one.source)))];
  const nameOf = (slug: string | null) => fill(slug === null ? "Not written" : known.get(slug) ?? nameOfSlug(slug));
  const at = (month: (typeof months)[number], slug: string | null) => month.by_source.find((one) => one.source === slug)?.count ?? 0;
  const shown = parts(slugs.map((slug) => ({ key: slug ?? "", slug, name: nameOf(slug), count: months.reduce((sum, row) => sum + at(row, slug), 0) })), fill("The rest"));
  const names = months.map((row) => formatMonthNameIn(row.month, language));
  const [first, last, top] = [months[0]!, months.at(-1)!, shown.find((one) => one.key !== "" && one.key !== "rest")];
  const alone = shown.filter((one) => one.key === top?.key || one.count === top?.count).length === 1;
  const sub = [months.length > 1 ? fill("From {a} in {first} to {b} in {last}.", { a: first.count, b: last.count, first: formatMonthLongIn(first.month, language), last: formatMonthLongIn(last.month, language) }) : "",
    top && alone && top.count > 1 ? fill("{source} brings the most.", { source: top.name }) : ""].filter(Boolean).join(" ");
  const values = shown.map((one) => months.map((row) => one.members.reduce((sum, member) => sum + at(row, member.slug), 0)));
  return (
    <ReportCard title={title} sub={sub || undefined}
      chart={<Columns stacked whole height={160} labels={names} text={countText} series={shown.map((one, index) => ({ label: one.name, fill: one.fill, values: values[index]! }))} />}
      table={<ReportTable label={title} min={shown.length > 4 ? 560 : undefined} columns={[{ key: "month", head: fill("Month") }, ...shown.map((one) => ({ key: one.key, head: one.name }))]}
        rows={months.map((row, index) => ({ key: row.month, cells: [names[index], ...values.map((of) => mono(countText(of[index]!)))] }))} />} />
  );
}

/** How far the leads that came in got, and where most of them stop. */
export function FunnelCard({ report }: { report: SalesReport }) {
  const fill = useFilledBoardText();
  const title = fill("Where do the leads drop out?");
  const steps = report.funnel;
  const all = report.new.count;
  if (all === 0) return <ReportCard title={title} chart={<CardNote>{fill("No lead came in during this period.")}</CardNote>} />;
  const drops = steps.flatMap((step, index) => (index > 0 && step.of_previous_bp !== null && step.of_previous_bp < 10_000 ? [{ from: steps[index - 1]!, to: step, bp: step.of_previous_bp }] : []));
  // "stop", not "are lost": some may still be open there. The step where the most leads stop, not the smallest share: one of two at the end is no news
  const worst = [...drops].sort((a, b) => (b.from.count - b.to.count) - (a.from.count - a.to.count))[0];
  const sub = worst ? fill("Most stop between “{from}” and “{to}”: {p} went on.", { from: fill(worst.from.name), to: fill(worst.to.name), p: percentOf(worst.bp) }) : undefined;
  const share = (bp: number | null) => (bp === null ? null : percentOf(bp));
  return (
    <ReportCard title={title} sub={sub} foot={fill("Of the leads that came in during the period: how many got to each stage or past it by now.")}
      chart={<Meters rows={steps.map((step) => ({ key: step.stage, label: fill(step.name), share: step.count / all, value: <Pair value={countText(step.count)} share={share(step.of_previous_bp)} /> }))} />}
      table={<ReportTable label={title} columns={[{ key: "stage", head: fill("Stage · report") }, { key: "count", head: fill("Leads · report") }, { key: "share", head: fill("Of the step before") }]}
        rows={steps.map((step) => ({ key: step.stage, cells: [fill(step.name), mono(countText(step.count)), mono(share(step.of_previous_bp) ?? "—")] }))} />} />
  );
}

/** How long the leads won in the period stayed in each stage. */
export function StageDaysCard({ report }: { report: SalesReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("How long does each stage take?");
  const { days, leads, stages } = report.stage_days;
  if (days === null || leads === 0) return <ReportCard title={title} chart={<CardNote>{fill("No lead was won in this period.")}</CardNote>} />;
  const longest = Math.max(...stages.map((row) => row.days ?? 0));
  const slow = stages.filter((row) => row.days === longest);
  const whole = Math.round(days);
  const sub = [fill(leads === 1 ? "{days} in all, for the one lead won." : "{days} in all, on average over {leads} won.", { days: whole < 1 ? fill("Less than a day") : counted(whole, language, DAYS), leads: counted(leads, language, LEADS) }),
    longest > 0 && slow.length === 1 ? fill("The longest: “{stage}”.", { stage: fill(slow[0]!.name) }) : ""].filter(Boolean).join(" ");
  const value = (one: number | null) => (one === null ? "—" : String(one));
  return (
    <ReportCard title={title} sub={sub}
      chart={<Meters rows={stages.map((row) => ({ key: row.stage, label: fill(row.name), share: longest > 0 ? ((row.days ?? 0) / longest) * 0.92 : 0, value: <Pair value={value(row.days)} share={null} /> }))} />}
      table={<ReportTable label={title} columns={[{ key: "stage", head: fill("Stage · report") }, { key: "days", head: fill("Days · report") }]} rows={stages.map((row) => ({ key: row.stage, cells: [fill(row.name), mono(value(row.days))] }))} />} />
  );
}

/** What the open leads are worth, stage by stage, and what of it to expect by each stage's measured chance. */
export function ForecastCard({ report }: { report: SalesReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("What can we expect from the open leads?");
  const { expected_minor: expected, min_closed, stages } = report.forecast;
  if (report.open.count === 0) return <ReportCard title={title} chart={<CardNote>{fill("No lead is open.")}</CardNote>} />;
  const highest = Math.max(1, ...stages.map((row) => row.amount_minor));
  const sub = report.open.amount_minor === 0 ? fill("No open lead has an estimate yet.")
    : expected !== null ? fill("About {a} of the {b} that is open, by each stage's chance.", { a: moneyText(expected, language), b: moneyText(report.open.amount_minor, language) })
      : fill("Not known yet: a stage's chance needs {n} leads that reached it and ended.", { n: min_closed });
  const chance = (bp: number | null) => (bp === null ? null : percentOf(bp));
  return (
    <ReportCard title={title} sub={sub} foot={fill("Each stage's worth, and beside it the chance: the share won of the leads that reached it and ended.")}
      chart={<Meters rows={stages.map((row) => ({ key: row.stage, label: fill(row.name), share: (row.amount_minor / highest) * 0.96, value: <Pair value={shortText(row.amount_minor / 100, row.amount_minor % 100_000 === 0 ? 0 : 1)} share={chance(row.chance_bp)} /> }))} />}
      table={<ReportTable label={title} min={440} columns={[{ key: "stage", head: fill("Stage · report") }, { key: "count", head: fill("Leads · report") }, { key: "worth", head: fill("Worth") }, { key: "chance", head: fill("Chance") }, { key: "expected", head: fill("Expected") }]}
        rows={stages.map((row) => ({ key: row.stage, cells: [fill(row.name), mono(countText(row.count)), <RowMoney key="worth" bare minor={row.amount_minor} />, row.chance_bp === null ? <NotMeasured key="none" /> : mono(percentOf(row.chance_bp)), row.expected_minor === null ? <NotMeasured key="no" /> : <RowMoney key="expected" bare minor={row.expected_minor} />] }))} />} />
  );
}
