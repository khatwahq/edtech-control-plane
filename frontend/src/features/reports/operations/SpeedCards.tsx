import { useT } from "@/i18n";
import { formatMonthLongIn, formatMonthNameIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { waitText } from "../crm/words";
import { Columns } from "../kit/Columns";
import { NotMeasured } from "../kit/Figures";
import { Lines } from "../kit/Lines";
import { Meters } from "../kit/Meters";
import { CardNote, ReportCard } from "../kit/ReportCard";
import { ReportTable } from "../kit/ReportTable";
import type { OperationsReport } from "../reportsApi";
import { counted, countText, DAYS, percentOf, SERVERS } from "../words";

const mono = (text: string) => <span className="font-mono">{text}</span>;
type Disk = OperationsReport["disks"][number];
const NOT_MEASURED: Parameters<typeof counted>[2] = {
  en: ["server not measured.", "servers not measured."], ar: ["سيرفر واحد مش متقاس.", "سيرفرين مش متقاسين.", "سيرفرات مش متقاسة.", "سيرفر مش متقاس."],
};
const SHOWN = 8;
const SOON_DAYS = 90; // a disk that passes the limit later than this is no warning yet

/** The fullest disk of each server now, and when it passes the panel's limit. */
export function DisksCard({ disks }: { disks: Disk[] }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Which server runs out of space first?");
  const known = disks.filter((row): row is Disk & { used_bp: number } => row.used_bp !== null);
  if (known.length === 0) return <ReportCard title={title} chart={<CardNote>{fill("No server sent its disk use yet.")}</CardNote>} />;
  const passed = known.filter((row) => row.forecast.status === "passed");
  const next = known.filter((row) => row.forecast.status === "growing" && row.forecast.days !== null).sort((a, b) => a.forecast.days! - b.forecast.days!)[0];
  const limit = `${known[0]!.forecast.threshold_pct}%`;
  const over = passed.length === 0 ? "" : passed.length === 1 ? fill("{server} is at {p}, past the limit of {limit}.", { server: passed[0]!.server.label, p: percentOf(passed[0]!.used_bp), limit })
    : fill("{servers} are past the limit of {limit}, the fullest is {server} at {p}.", { servers: counted(passed.length, language, SERVERS), limit, server: passed[0]!.server.label, p: percentOf(passed[0]!.used_bp) });
  const then = next ? fill("{server} passes {limit} in about {days}.", { server: next.server.label, limit, days: counted(next.forecast.days!, language, DAYS) }) : "";
  const missing = disks.length - known.length;
  const foot = [known.length > SHOWN ? fill("The {n} fullest are drawn. The table has them all.", { n: SHOWN }) : "", missing > 0 ? counted(missing, language, NOT_MEASURED) : ""].filter(Boolean).join(" ");
  const when = ({ status, days }: Disk["forecast"]) => status === "passed" ? <span className="text-bad">{fill("Already past it")}</span> : status === "growing" && days !== null ? <span className="text-warn-text">{fill("In about {days}", { days: counted(days, language, DAYS) })}</span> : status === "not_growing" ? fill("Not growing") : fill("Too few days to say");
  return (
    <ReportCard title={title} sub={[over, then].filter(Boolean).join(" ") || fill("No disk is on its way to {limit}.", { limit })} foot={foot || undefined}
      chart={<Meters names="client" rows={known.slice(0, SHOWN).map((row) => ({ key: row.server.id, label: row.server.label, share: row.used_bp / 10_000, fill: row.forecast.status === "passed" ? "bad" as const : row.forecast.days !== null && row.forecast.days <= SOON_DAYS ? "warn" as const : "blue" as const, value: <bdi dir="ltr" className="font-mono font-semibold text-t1">{percentOf(row.used_bp)}</bdi> }))} />}
      table={<ReportTable label={title} columns={[{ key: "server", head: fill("Server · report") }, { key: "used", head: fill("Space used") }, { key: "when", head: fill("Passes {limit}", { limit }) }]}
        rows={disks.map((row) => ({ key: row.server.id, cells: [<span key="name" dir="ltr" title={row.server.label} className="block w-fit max-w-full truncate">{row.server.label}</span>, row.used_bp === null ? <NotMeasured key="none" /> : mono(percentOf(row.used_bp)), <span key="when" className={cn(row.used_bp === null && "text-t3")}>{row.used_bp === null ? "—" : when(row.forecast)}</span>] }))} />} />
  );
}

/** The platforms' mean time to answer, month by month. */
export function ResponseCard({ rows }: { rows: OperationsReport["response"] }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Are the platforms fast?");
  const known = rows.filter((row): row is { month: string; ms: number } => row.ms !== null);
  if (known.length === 0) return <ReportCard title={title} chart={<CardNote>{fill("No platform sent its response time in these months.")}</CardNote>} />;
  const [first, last] = [known[0]!, known.at(-1)!];
  const values = { a: countText(first.ms), b: countText(last.ms) };
  // under a tenth is no change worth a word
  const sub = known.length === 1 ? fill("{a} milliseconds in {month}.", { a: values.a, month: formatMonthLongIn(first.month, language) })
    : last.ms < first.ms * 0.9 ? fill("They are getting faster: from {a} to {b} milliseconds.", values) : last.ms > first.ms * 1.1 ? fill("They are getting slower: from {a} to {b} milliseconds.", values) : fill("About the same: from {a} to {b} milliseconds.", values);
  const names = rows.map((row) => formatMonthNameIn(row.month, language));
  return (
    <ReportCard title={title} sub={sub} foot={fill("The mean time to answer a request, over all the servers.")}
      chart={<Lines labels={names} text={countText} series={[{ label: fill("Response time (ms)"), fill: "blue", values: rows.map((row) => row.ms) }]} />}
      table={<ReportTable label={title} columns={[{ key: "month", head: fill("Month") }, { key: "ms", head: fill("Response time (ms)") }]} rows={rows.map((row, index) => ({ key: row.month, cells: [names[index], row.ms === null ? <NotMeasured key="none" /> : mono(countText(row.ms))] }))} />} />
  );
}

/** How long an outage lasted, on average, by the month it began in. */
export function RecoveryCard({ rows }: { rows: OperationsReport["recovery"] }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("How long until a server is back?");
  const known = rows.filter((row): row is (typeof rows)[number] & { minutes: number } => row.minutes !== null);
  if (known.length === 0) return <ReportCard title={title} chart={<CardNote>{fill("No outage began and ended in these months.")}</CardNote>} />;
  const [first, last] = [known[0]!, known.at(-1)!];
  const values = { month: formatMonthLongIn(last.month, language), time: waitText(last.minutes, language) };
  const names = rows.map((row) => formatMonthNameIn(row.month, language));
  return (
    <ReportCard title={title} sub={known.length === 1 ? fill("{time} on average in {month}.", values) : fill("{time} on average in {month}, after {before} in {first}.", { ...values, before: waitText(first.minutes, language), first: formatMonthLongIn(first.month, language) })}
      foot={known.length < rows.length ? fill("A month without a bar had no outage that ended.") : undefined}
      chart={<Columns whole labels={names} text={countText} series={[{ label: fill("Minutes until it is back"), fill: "blue", values: rows.map((row) => row.minutes) }]} />}
      table={<ReportTable label={title} columns={["Month", "Outages", "Minutes until it is back"].map((head) => ({ key: head, head: fill(head) }))} rows={rows.map((row, index) => ({ key: row.month, cells: [names[index], mono(countText(row.outages)), mono(row.minutes === null ? "—" : countText(row.minutes))] }))} />} />
  );
}
