import { ExportBoardIcon } from "@/components/layout/boardIcons";
import { Button } from "@/components/ui/button";
import { Soon } from "@/features/finance/expenses/bits";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";
import { formatMonthLongIn, formatMonthNameIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { Dash, NotMeasured, RowMoney } from "../kit/Figures";
import { Meters } from "../kit/Meters";
import { CardNote, ReportCard } from "../kit/ReportCard";
import { ReportTable } from "../kit/ReportTable";
import type { MoneyReport } from "../reportsApi";
import { CLIENTS, counted, countText, DAYS, numberWord, percentOf } from "../words";

const SHOWN = 6;
const HALF = 5000; // basis points

function ClientName({ name }: { name: string }) {
  return <span dir="auto" title={name} className="block w-fit max-w-full truncate text-[13.5px] font-medium text-t1">{name}</span>;
}

/** The board's "What should come in over the next 3 months?": nothing in the panel says it yet, so the card says that. */
export function ForecastCard() {
  const fill = useFilledBoardText();
  return <ReportCard title={fill("What should come in over the next 3 months?")} chart={<CardNote>{fill("Not possible yet: the panel does not record the instalments a client still has to pay. When it does, they add up here.")}</CardNote>} />;
}

const UNPAID: Parameters<typeof counted>[2] = {
  en: ["invoice not fully paid yet, so not in this.", "invoices not fully paid yet, so not in this."],
  ar: ["فاتورة واحدة لسه ما اتدفعتش كلها، فمش محسوبة هنا.", "فاتورتين لسه ما اتدفعوش كلهم، فمش محسوبين هنا.", "فواتير لسه ما اتدفعتش كلها، فمش محسوبة هنا.", "فاتورة لسه ما اتدفعتش كلها، فمش محسوبة هنا."],
};

/** How long each client takes from the invoice to the money; the slowest first. */
export function PayDaysCard({ report }: { report: MoneyReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Who pays late?");
  const { days, by_client: rows, unpaid } = report.days_to_pay;
  const open = unpaid > 0 ? counted(unpaid, language, UNPAID) : undefined;
  if (days === null || rows.length === 0) return <ReportCard title={title} foot={open} chart={<CardNote>{fill("No invoice of these months has been fully paid yet.")}</CardNote>} />;
  const slowest = rows[0]!;
  const top = Math.max(1, slowest.days) * 1.15;
  const several = rows.length > 1 && slowest.days > rows[1]!.days;
  const sub = `${fill("On average {days} from the invoice to the money.", { days: counted(days, language, DAYS) })}${several ? ` ${fill("{client} is the slowest.", { client: slowest.client.name })}` : ""}`;
  return (
    <ReportCard title={title} sub={sub} foot={open}
      chart={<Meters names="client" rows={rows.slice(0, SHOWN).map((row, index) => ({ key: row.client.id, label: row.client.name, share: row.days / top, fill: several && index === 0 ? "bad" : "blue", value: <bdi dir="ltr" className="font-mono font-semibold text-t1">{countText(row.days)}</bdi> }))} />}
      table={<ReportTable label={title} columns={[{ key: "client", head: fill("Client · section") }, { key: "days", head: fill("Days until paid") }, { key: "invoices", head: fill("Invoices") }]}
        rows={rows.map((row) => ({ key: row.client.id, cells: [<ClientName name={row.client.name} />, <span className="font-mono">{countText(row.days)}</span>, <span className="font-mono">{countText(row.invoices)}</span>] }))} />} />
  );
}

/** What each client leaves of its money after the cost the ledger gives to it. */
export function MarginCard({ report }: { report: MoneyReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("What does each client leave us after its cost?");
  const known = report.by_client.filter((row) => row.margin_bp !== null).sort((a, b) => b.margin_bp! - a.margin_bp!);
  const under = known.filter((row) => row.margin_bp! < HALF);
  const names = under.slice(-2).reverse().map((row) => row.client.name);
  const sub = under.length === 0 ? fill("Every measured client leaves half or more.")
    : under.length === 1 ? fill("{a} leaves less than half.", { a: names[0]! })
      : under.length === 2 ? fill("{a} and {b} leave less than half.", { a: names[0]!, b: names[1]! })
        : fill("{clients} leave less than half. The least: {a}.", { clients: counted(under.length, language, CLIENTS), a: names[0]! });
  const without = report.by_client.length - known.length;
  const foot = without > 0 ? fill(without === 1 ? "{n} of {all} has no cost recorded or paid nothing, so it is not measured." : "{n} of {all} have no cost recorded or paid nothing, so they are not measured.", { n: numberWord(without, language), all: report.by_client.length }) : undefined;
  if (known.length === 0) return <ReportCard title={title} chart={<CardNote>{fill("No expense is recorded on a client in these months, so there is nothing to subtract yet.")}</CardNote>} />;
  // the board's six bars: the best and the worst, so that a client under half is never hidden behind the good ones
  const shown = known.length <= SHOWN ? known : [...known.slice(0, SHOWN / 2), ...known.slice(-SHOWN / 2)];
  const percent = (bp: number) => <bdi dir="ltr" className={cn("font-mono font-semibold", bp < HALF ? "text-bad" : "text-t1")}>{percentOf(bp)}</bdi>;
  return (
    <ReportCard title={title} sub={sub} foot={foot}
      chart={<Meters names="client" rows={shown.map((row) => ({ key: row.client.id, label: row.client.name, share: row.margin_bp! / 10_000, fill: row.margin_bp! < HALF ? "bad" : "blue", value: percent(row.margin_bp!) }))} />}
      table={<ReportTable label={title} columns={[{ key: "client", head: fill("Client · section") }, { key: "revenue", head: fill("Revenue · section") }, { key: "cost", head: fill("Cost · report") }, { key: "margin", head: fill("Margin · section") }]}
        rows={report.by_client.map((row) => ({ key: row.client.id, cells: [<ClientName name={row.client.name} />, <RowMoney bare minor={row.amount_minor} />, row.cost_minor === null ? <NotMeasured /> : <RowMoney bare minor={row.cost_minor} />, row.margin_bp === null ? <NotMeasured /> : <span className={cn("font-mono", row.margin_bp < HALF && "text-bad")}>{percentOf(row.margin_bp)}</span>] }))} />} />
  );
}

/** Every client's money, month by month, with what it paid in all and per student. */
export function ByClientCard({ report }: { report: MoneyReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const { months, by_client: rows } = report;
  if (rows.length === 0) return null;
  const since = formatMonthLongIn(months[0]!, language);
  const title = fill("Money per client and month");
  const totals = months.map((_, index) => rows.reduce((sum, row) => sum + (row.by_month[index] ?? 0), 0));
  const cell = (minor: number) => (minor === 0 ? <span className="font-mono text-[12.5px] text-t3">0</span> : <RowMoney bare minor={minor} className="text-[12.5px]" />);
  return (
    <ReportCard title={title} sub={fill("In pounds, since {month}. A zero here means nothing was paid in that month.", { month: since })}
      action={<Soon><Button variant="ghost" size="compact" disabled><ExportBoardIcon aria-hidden="true" strokeWidth={1.75} className="size-3.5" />Excel</Button></Soon>}
      table={<ReportTable label={title} min={420 + months.length * 76} cols={`1.5fr repeat(${months.length}, minmax(0, .8fr)) 1fr 1fr`}
        columns={[{ key: "client", head: fill("Client · section") }, ...months.map((month) => ({ key: month, head: formatMonthNameIn(month, language) })), { key: "total", head: fill("Paid in all") }, { key: "student", head: fill("Per student since {month}", { month: since }) }]}
        rows={[
          ...rows.map((row) => ({ key: row.client.id, cells: [<ClientName name={row.client.name} />, ...row.by_month.map(cell), <RowMoney bare minor={row.amount_minor} className="text-[12.5px] font-semibold text-t1" />, row.per_student_minor === null ? <span className="text-[12.5px]"><Dash why={fill("This client has no students yet, or sent no number of them, or it is not counted: a trial, our own, or archived.")} /></span> : <RowMoney minor={row.per_student_minor} className="text-[12.5px]" />] })),
          { key: "total", strong: true, cells: [fill("Total"), ...totals.map(cell), <RowMoney bare minor={rows.reduce((sum, row) => sum + row.amount_minor, 0)} className="text-[12.5px]" />, null] },
        ]} />} />
  );
}
