import { useT } from "@/i18n";
import { formatDayShortIn, formatMonthLongIn, formatMonthNameIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { Columns } from "../kit/Columns";
import { Donut } from "../kit/Donut";
import { ClientName, NotMeasured, RowMoney } from "../kit/Figures";
import { Lines } from "../kit/Lines";
import { Meters } from "../kit/Meters";
import { CardNote, ReportCard } from "../kit/ReportCard";
import { ReportTable } from "../kit/ReportTable";
import { SignedColumns } from "../kit/SignedColumns";
import { KIND } from "../kinds";
import { INCOME_KINDS, type OverviewMoney, type OverviewReport } from "../reportsApi";
import { CLIENTS, counted, countText, digitsOf, MONTHS, moneyText, numberWord, percentOf, shortText } from "../words";

const pounds = (value: number) => digitsOf(Math.round(value * 100));
const NO_RATE = "Some amounts have no exchange rate and are not in these numbers.";

/** What came in and what went out, month by month. One client has no expenses of its own: the company's are not drawn as its. */
export function MoneyFlowCard({ money }: { money: OverviewMoney }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const rows = money.by_month;
  const names = rows.map((row) => formatMonthNameIn(row.month, language));
  const title = fill("Money in and out, {months}", { months: counted(rows.length, language, MONTHS) });
  const spent = rows.some((row) => row.expenses_minor !== null);
  const amount = (minor: number | null) => (minor === null ? <NotMeasured /> : <RowMoney minor={minor} className={cn(minor < 0 && "text-bad")} />);
  return (
    <ReportCard title={title} sub={fill("In pounds, from the panel's own records")} foot={!spent ? fill("Expenses belong to the whole company, so they are not here for one client.") : rows.some((row) => row.rates_missing) ? fill(NO_RATE) : undefined}
      chart={<Columns height={160} labels={names} text={pounds} series={[
        { label: fill("Collected"), fill: "blue", values: rows.map((row) => row.collected.amount_minor / 100) },
        ...(spent ? [{ label: fill("Expenses"), fill: "grey" as const, values: rows.map((row) => (row.expenses_minor === null ? null : row.expenses_minor / 100)) }] : []),
      ]} />}
      table={<ReportTable label={title} columns={[{ key: "month", head: fill("Month") }, { key: "in", head: fill("Collected") }, ...(spent ? [{ key: "out", head: fill("Expenses") }, { key: "net", head: fill("Net · report") }] : [])]}
        rows={rows.map((row, index) => ({ key: row.month, cells: [names[index], amount(row.collected.amount_minor), ...(spent ? [amount(row.expenses_minor), amount(row.profit_minor)] : [])] }))} />} />
  );
}

/** The students active in 30 and in 7 days, at the end of each of the last weeks. */
export function StudentsCard({ students }: { students: OverviewReport["students"] }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Active students · report");
  const rows = students.by_week;
  const names = rows.map((row) => formatDayShortIn(row.day, language));
  const clients = counted(students.clients, language, CLIENTS);
  const sub = students.measured === students.clients ? fill("From {clients}", { clients }) : fill("From {n} of {clients}", { n: numberWord(students.measured, language), clients });
  if (rows.every((row) => row.active_30d === null)) return <ReportCard title={title} chart={<CardNote>{fill("No client sent a report in these weeks.")}</CardNote>} />;
  const [first, last] = [rows.find((row) => row.measured > 0)!, rows.at(-1)!];
  const number = (value: number | null) => (value === null ? <NotMeasured /> : <span className="font-mono">{countText(value)}</span>);
  return (
    <ReportCard title={title} sub={sub} foot={first.measured !== last.measured ? fill("{a} sent a report in the first of these weeks and {b} in the last, so part of the change is new reports.", { a: counted(first.measured, language, CLIENTS), b: numberWord(last.measured, language) }) : undefined}
      chart={<Lines height={160} wide whole labels={names} text={countText} series={[
        { label: fill("Active in 30 days"), fill: "blue", values: rows.map((row) => row.active_30d) },
        { label: fill("Active in 7 days"), fill: "grey", values: rows.map((row) => row.active_7d) },
      ]} />}
      table={<ReportTable label={title} columns={[{ key: "week", head: fill("Week ending") }, { key: "month", head: fill("Active in 30 days") }, { key: "seven", head: fill("Active in 7 days") }]}
        rows={rows.map((row, index) => ({ key: row.day, cells: [names[index], number(row.active_30d), number(row.active_7d)] }))} />} />
  );
}

/** What the money of the months shown was for, and how much of it comes back every month. */
export function SourcesCard({ money }: { money: OverviewMoney }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Where does our money come from?");
  const kinds = INCOME_KINDS.filter((kind) => money.by_kind[kind] > 0).sort((a, b) => money.by_kind[b] - money.by_kind[a]);
  const total = kinds.reduce((sum, kind) => sum + money.by_kind[kind], 0);
  if (total === 0) return <ReportCard title={title} chart={<CardNote>{fill("Nothing was collected in these months.")}</CardNote>} />;
  const share = (...parts: (typeof INCOME_KINDS)[number][]) => percentOf((parts.reduce((sum, kind) => sum + Math.max(0, money.by_kind[kind]), 0) / total) * 10_000);
  const label = (kind: (typeof INCOME_KINDS)[number]) => fill(KIND[kind].label);
  return (
    <ReportCard title={title} sub={fill("{a} is licences paid once. {b} comes back every month.", { a: share("upfront"), b: share("revenue_share", "khatwa_ai") })}
      chart={<Donut slices={kinds.map((kind) => ({ key: kind, label: label(kind), fill: KIND[kind].fill, value: money.by_kind[kind], short: shortText(money.by_kind[kind] / 100) }))}>
        <bdi dir="ltr" className="text-[18px] font-semibold leading-tight text-t1">{shortText(total / 100, total >= 10_000_000 ? 0 : 1)}</bdi>
        <span className="text-[11px] text-t3">{fill("since {month}", { month: formatMonthLongIn(money.by_month[0]!.month, language) })}</span>
      </Donut>}
      table={<ReportTable label={title} columns={[{ key: "type", head: fill("Type · report") }, { key: "amount", head: fill("Amount") }, { key: "share", head: fill("Share · report") }]}
        rows={kinds.map((kind) => ({ key: kind, cells: [label(kind), <RowMoney key="amount" minor={money.by_kind[kind]} />, <span key="share" className="font-mono">{share(kind)}</span>] }))} />} />
  );
}

/** How much of the money hangs on the largest clients. */
export function DependenceCard({ money }: { money: OverviewMoney }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("How many clients do we depend on?");
  const { rows, others, top_share_bp: top } = money.by_client;
  if (rows.length === 0) return <ReportCard title={title} chart={<CardNote>{fill("Nothing was collected in these months.")}</CardNote>} />;
  const rest = others.clients > 0 ? fill("The other {clients}", { clients: counted(others.clients, language, CLIENTS) }) : "";
  const highest = Math.max(others.amount_minor, ...rows.map((row) => row.amount_minor)) * 1.03; // the longest bar stops short of the end, as drawn
  const total = others.amount_minor + rows.reduce((sum, row) => sum + row.amount_minor, 0);
  const sub = top !== null && rows.length > 3 ? fill("The 3 largest bring {p} of all the money.", { p: percentOf(top) }) : fill(rows.length === 1 ? "Only {clients} paid in these months." : "{clients} paid in these months.", { clients: counted(rows.length, language, CLIENTS) });
  const value = (minor: number) => <RowMoney bare minor={minor} className="font-semibold text-t1" />;
  return (
    <ReportCard title={title} sub={sub}
      chart={<Meters names="client" rows={[...rows.map((row) => ({ key: row.client.id, label: row.client.name, share: row.amount_minor / highest, value: value(row.amount_minor) })),
        ...(rest ? [{ key: "others", label: rest, share: others.amount_minor / highest, fill: "grey" as const, value: value(others.amount_minor) }] : [])]} />}
      table={<ReportTable label={title} columns={[{ key: "client", head: fill("Client · section") }, { key: "amount", head: fill("Revenue · section") }, { key: "share", head: fill("Share · report") }]}
        rows={[...rows.map((row) => ({ key: row.client.id, cells: [<ClientName key="name" name={row.client.name} />, <RowMoney key="amount" minor={row.amount_minor} />, <span key="share" className="font-mono">{row.share_bp === null ? "—" : percentOf(row.share_bp)}</span>] })),
          ...(rest ? [{ key: "others", cells: [rest, <RowMoney key="amount" minor={others.amount_minor} />, <span key="share" className="font-mono">{percentOf((others.amount_minor / total) * 10_000)}</span>] }] : [])]} />} />
  );
}

/** Each month's profit or loss. */
export function ProfitTrendCard({ money }: { money: OverviewMoney }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Is the profit growing?");
  const rows = money.by_month.flatMap((row) => (row.profit_minor === null ? [] : [{ ...row, profit: row.profit_minor }]));
  if (rows.length === 0 || rows.every((row) => row.profit === 0)) return <ReportCard title={title} chart={<CardNote>{fill("Nothing came in or went out in these months.")}</CardNote>} />;
  const lost = rows.filter((row) => row.profit < 0);
  const streak = [...rows].reverse().findIndex((row) => row.profit <= 0);
  const month = (one: (typeof rows)[number]) => formatMonthLongIn(one.month, language);
  const last = rows.at(-1)!;
  const inARow = fill("{months} of profit in a row.", { months: counted(streak, language, MONTHS) });
  const lostText = lost.length === 1 ? fill("Only {month} lost money.", { month: month(lost[0]!) }) : lost.length > 1 ? fill("{months} of {all} lost money.", { months: counted(lost.length, language, MONTHS), all: rows.length }) : "";
  const sub = last.profit < 0 ? fill("{month} lost {amount}.", { month: month(last), amount: moneyText(-last.profit, language) })
    : streak === -1 ? fill("Every one of these months made a profit.") : [streak > 1 ? inARow : "", lostText].filter(Boolean).join(" ") || fill("In pounds");
  return (
    <ReportCard title={title} sub={sub} foot={rows.some((row) => row.rates_missing) ? fill(NO_RATE) : undefined}
      chart={<SignedColumns rows={rows.map((row) => ({ key: row.month, label: formatMonthNameIn(row.month, language), value: row.profit, short: shortText(row.profit / 100), said: moneyText(row.profit, language) }))} />}
      table={<ReportTable label={title} columns={[{ key: "month", head: fill("Month") }, { key: "profit", head: fill("Net profit") }]}
        rows={rows.map((row) => ({ key: row.month, cells: [formatMonthNameIn(row.month, language), <RowMoney key="profit" minor={row.profit} className={cn(row.profit < 0 && "text-bad")} />] }))} />} />
  );
}

/** How many of the clients that are live today were live at the end of each month. */
export function ClientsCard({ clients }: { clients: OverviewReport["clients"] }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Are we adding clients?");
  const rows = clients.by_month;
  const names = rows.map((row) => formatMonthNameIn(row.month, language));
  const [first, last] = [rows[0]!, rows.at(-1)!];
  const added = last.clients - first.clients;
  const months = counted(rows.length, language, MONTHS);
  const sub = added === 0 ? fill("The same number in {months}.", { months }) : fill("From {a} to {b} in {months}.", { a: first.clients, b: last.clients, months });
  return (
    <ReportCard title={title} sub={sub} foot={fill("Only the clients that are live today: a trial or an archived one is in no month.")}
      chart={<Lines whole labels={names} text={countText} series={[{ label: fill("Live clients"), fill: "blue", values: rows.map((row) => row.clients) }]} />}
      table={<ReportTable label={title} columns={[{ key: "month", head: fill("Month") }, { key: "clients", head: fill("Live clients") }]}
        rows={rows.map((row, index) => ({ key: row.month, cells: [names[index], <span key="n" className="font-mono">{countText(row.clients)}</span>] }))} />} />
  );
}
