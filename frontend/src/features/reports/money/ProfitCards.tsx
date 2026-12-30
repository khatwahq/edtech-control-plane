import { useT } from "@/i18n";
import { categoryName } from "@/features/finance/expenses/helpers";
import { cn } from "@/lib/utils";
import { formatDayRange, formatMonthLongIn, formatMonthNameIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { Columns } from "../kit/Columns";
import { RowMoney } from "../kit/Figures";
import { Meters } from "../kit/Meters";
import { CardNote, ReportCard } from "../kit/ReportCard";
import { ReportTable } from "../kit/ReportTable";
import type { MoneyReport } from "../reportsApi";
import { counted, digitsOf, MONTHS, moneyText, percentOf } from "../words";

/** Money in against money out, and the months under it. One client has none: the expenses are the company's. */
export function ProfitCard({ report }: { report: MoneyReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Profit and loss: cash in and out");
  const { profit } = report;
  if (profit.by_month === null) return <ReportCard title={title} chart={<CardNote>{fill("Expenses belong to the whole company, so one client has no profit and loss. What this client leaves after its own cost is below.")}</CardNote>} />;
  const months = profit.by_month;
  const names = months.map((row) => formatMonthNameIn(row.month, language));
  const lost = months.filter((row) => row.profit_minor < 0);
  const sub = lost.length === 1 ? fill("In pounds. {month} lost {amount}.", { month: formatMonthLongIn(lost[0]!.month, language), amount: moneyText(-lost[0]!.profit_minor, language) })
    : lost.length > 1 ? fill("In pounds. {months} of {all} lost money.", { months: counted(lost.length, language, MONTHS), all: months.length }) : fill("In pounds");
  const line = (key: "revenue_minor" | "expenses_minor" | "profit_minor" | "running_minor", label: string) => ({
    key, strong: key === "profit_minor",
    cells: [<span key="name" className="font-normal text-t2">{fill(label)}</span>, ...months.map((row) => <RowMoney key={row.month} bare minor={row[key]} className={cn(row[key] < 0 && "text-bad")} />)],
  });
  const table = (
    <ReportTable label={title} cols={`1.3fr repeat(${months.length}, minmax(64px, 1fr))`} min={130 + months.length * 78}
      columns={[{ key: "name", head: <span className="sr-only">{fill("Line")}</span> }, ...months.map((row, index) => ({ key: row.month, head: names[index] }))]}
      rows={[line("revenue_minor", "Revenue"), line("expenses_minor", "Expenses"), line("profit_minor", "Profit"), line("running_minor", "Cash so far")]} />
  );
  return (
    <ReportCard title={title} sub={sub} foot={profit.rates_missing ? fill("Some amounts have no exchange rate and are not in these numbers.") : undefined}
      chart={<><Columns height={130} labels={names} text={(value) => digitsOf(Math.round(value * 100))} series={[
        { label: fill("In · report"), fill: "blue", values: months.map((row) => row.revenue_minor / 100) },
        { label: fill("Out · report"), fill: "grey", values: months.map((row) => row.expenses_minor / 100) },
      ]} />{table}</>}
      table={table} />
  );
}

const SHOWN = 6;

/** The period's expenses by what they were for. */
export function CategoriesCard({ report }: { report: MoneyReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Expenses by type");
  const rows = report.profit.expenses_by_category?.filter((row) => row.amount_minor !== 0);
  const { from, to } = report.period;
  const span = from.endsWith("-01") && from.slice(0, 7) === to.slice(0, 7) ? formatMonthLongIn(from.slice(0, 7), language) : formatDayRange(from, to, language);
  if (!rows) return <ReportCard title={title} chart={<CardNote>{fill("Only for all clients together.")}</CardNote>} />;
  if (rows.length === 0) return <ReportCard title={title} sub={span} chart={<CardNote>{fill("No expense was recorded in this period.")}</CardNote>} />;
  const total = rows.reduce((sum, row) => sum + row.amount_minor, 0);
  const highest = Math.max(1, ...rows.map((row) => row.amount_minor));
  return (
    <ReportCard title={title} sub={span} foot={rows.length > SHOWN ? fill("The {n} largest. The table has them all.", { n: SHOWN }) : undefined}
      chart={<Meters rows={rows.slice(0, SHOWN).map((row) => ({ key: row.category.id, label: categoryName(row.category, language), share: row.amount_minor / highest, value: <RowMoney minor={row.amount_minor} className="text-t2" /> }))} />}
      table={<ReportTable label={title} columns={[{ key: "type", head: fill("Type · report") }, { key: "amount", head: fill("Amount") }, { key: "share", head: fill("Share · report") }]}
        rows={rows.map((row) => ({ key: row.category.id, cells: [categoryName(row.category, language), <RowMoney minor={row.amount_minor} />, <bdi dir="ltr" className="font-mono">{total > 0 ? percentOf((row.amount_minor / total) * 10_000) : "—"}</bdi>] }))} />} />
  );
}
