import { useT } from "@/i18n";
import { formatMonthNameIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { Columns, type Series } from "../kit/Columns";
import { RowMoney } from "../kit/Figures";
import { Meters } from "../kit/Meters";
import { CardNote, ReportCard } from "../kit/ReportCard";
import { ReportTable } from "../kit/ReportTable";
import type { Fill } from "../kit/tones";
import { INCOME_KINDS, type IncomeKind, type MoneyReport } from "../reportsApi";
import { counted, countText, DAYS, digitsOf, INVOICES, moneyText } from "../words";

const pounds = (value: number) => digitsOf(Math.round(value * 100));

/** Invoiced against collected, month by month. */
export function BilledCard({ report }: { report: MoneyReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const names = report.by_month.map((row) => formatMonthNameIn(row.month, language));
  const series: Series[] = [
    { label: fill("Invoiced"), fill: "grey", values: report.by_month.map((row) => row.invoiced.amount_minor / 100) },
    { label: fill("Collected"), fill: "blue", values: report.by_month.map((row) => row.collected.amount_minor / 100) },
  ];
  const title = fill("Invoiced against collected");
  return (
    <ReportCard title={title} sub={fill("Every month, in pounds")}
      chart={<Columns labels={names} series={series} text={pounds} />}
      table={<ReportTable label={title} columns={[{ key: "month", head: fill("Month") }, { key: "invoiced", head: fill("Invoiced") }, { key: "collected", head: fill("Collected") }]}
        rows={report.by_month.map((row, index) => ({ key: row.month, cells: [names[index], <RowMoney minor={row.invoiced.amount_minor} />, <RowMoney minor={row.collected.amount_minor} />] }))} />} />
  );
}

const AGE = { "0_30": "0 to 30 days · report", "31_60": "31 to 60 days · report", over_60: "Over 60 days · report" } as const;

/** What is late today, by how late it is. */
export function AgesCard({ report }: { report: MoneyReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const { ages, overdue, latest } = report.owed;
  const highest = Math.max(1, ...ages.map((row) => row.amount_minor)) * 1.08; // the longest bar stops short of the end, as drawn
  const oldest = latest[0];
  const title = fill("Late money by age");
  const foot = !oldest ? fill("No invoice is late.")
    : overdue.invoices === 1 ? fill("{invoices}: {client}, {days} late.", { invoices: counted(1, language, INVOICES), client: oldest.client.name, days: counted(oldest.days, language, DAYS) })
      : fill("{invoices}. The oldest: {client}, {days} late.", { invoices: counted(overdue.invoices, language, INVOICES), client: oldest.client.name, days: counted(oldest.days, language, DAYS) });
  return (
    <ReportCard title={title} sub={fill("As of today")} foot={foot}
      chart={<Meters rows={ages.map((row) => ({ key: row.age, label: fill(AGE[row.age]), share: row.amount_minor / highest, fill: "bad", value: <RowMoney minor={row.amount_minor} className={row.amount_minor > 0 ? "font-semibold text-bad" : "text-t2"} /> }))} />}
      table={<ReportTable label={title} columns={[{ key: "age", head: fill("Age · report") }, { key: "invoices", head: fill("Invoices") }, { key: "amount", head: fill("Amount") }]}
        rows={ages.map((row) => ({ key: row.age, cells: [fill(AGE[row.age]), <span className="font-mono">{countText(row.invoices)}</span>, <RowMoney minor={row.amount_minor} />] }))} />} />
  );
}

const KIND: Record<IncomeKind, { label: string; fill: Fill }> = {
  upfront: { label: "Lifetime licence", fill: "blue" }, revenue_share: { label: "Support share", fill: "blue2" }, khatwa_ai: { label: "Khatwa AI", fill: "blue3" },
  vstream: { label: "VStream", fill: "ink" }, other: { label: "Other", fill: "grey" }, untagged: { label: "No purpose written", fill: "pale" },
};

/** What the money that came in was for. A kind that brought nothing in all the months shown is left out. */
export function KindsCard({ report }: { report: MoneyReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const rows = report.by_kind;
  const kinds = INCOME_KINDS.filter((kind) => rows.some((row) => row[kind].amount_minor !== 0));
  const names = rows.map((row) => formatMonthNameIn(row.month, language));
  const title = fill("What came in each month, exactly?");
  const recurring = (row: MoneyReport["by_kind"][number]) => row.revenue_share.amount_minor + row.khatwa_ai.amount_minor;
  const [first, last] = [rows[0], rows.at(-1)];
  const sub = first && last && rows.length > 1 && (recurring(first) !== 0 || recurring(last) !== 0)
    ? fill("Recurring money went from {a} in {first} to {b} in {last}.", { a: moneyText(recurring(first), language), b: moneyText(recurring(last), language), first: names[0]!, last: names.at(-1)! })
    : fill("Every month, in pounds");
  if (kinds.length === 0) return <ReportCard title={title} chart={<CardNote>{fill("Nothing was collected in these months.")}</CardNote>} />;
  const label = (kind: IncomeKind) => fill(KIND[kind].label);
  return (
    <ReportCard title={title} sub={sub}
      chart={<Columns stacked height={160} labels={names} text={pounds} series={kinds.map((kind) => ({ label: label(kind), fill: KIND[kind].fill, values: rows.map((row) => row[kind].amount_minor / 100) }))} />}
      table={<ReportTable label={title} min={kinds.length > 4 ? 560 : undefined} columns={[{ key: "month", head: fill("Month") }, ...kinds.map((kind) => ({ key: kind, head: label(kind) }))]}
        rows={rows.map((row, index) => ({ key: row.month, cells: [names[index], ...kinds.map((kind) => <RowMoney key={kind} bare minor={row[kind].amount_minor} />)] }))} />} />
  );
}
