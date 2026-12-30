import { ALERT_KIND_TITLES } from "@/i18n/alertKinds";
import { useT } from "@/i18n";
import { formatInstantDayIn, formatMonthLongIn, formatMonthNameIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { Columns } from "../kit/Columns";
import { Meters } from "../kit/Meters";
import { CardNote, ReportCard } from "../kit/ReportCard";
import { ReportTable } from "../kit/ReportTable";
import type { OperationsAlerts, OperationsDeployments, OperationsReport } from "../reportsApi";
import { CLIENTS, counted, countText, MONTHS, numberWord, percentOf, SERVERS } from "../words";

const mono = (text: string) => <span className="font-mono">{text}</span>;
const MORE_KINDS: Parameters<typeof counted>[2] = {
  en: ["more kind is in the table.", "more kinds are in the table."], ar: ["نوع واحد كمان في الجدول.", "نوعين كمان في الجدول.", "أنواع كمان في الجدول.", "نوع كمان في الجدول."],
};
const SHOWN = 6; // bars in a card; the table has them all

/** The deployments that ended in each month: those whose version was seen running, and the rest. */
export function DeploymentsCard({ deployments }: { deployments: OperationsDeployments }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Deployments · report");
  const rows = deployments.by_month;
  if (rows.every((row) => row.worked + row.failed === 0)) return <ReportCard title={title} chart={<CardNote>{fill("Nothing was deployed in these months.")}</CardNote>} />;
  const names = rows.map((row) => formatMonthNameIn(row.month, language));
  return (
    <ReportCard title={title} sub={rows.length === 1 ? formatMonthLongIn(rows[0]!.month, language) : fill("The last {months}", { months: counted(rows.length, language, MONTHS) })}
      chart={<Columns whole labels={names} text={countText} series={[{ label: fill("Worked"), fill: "blue", values: rows.map((row) => row.worked) }, { label: fill("Failed · report"), fill: "bad", values: rows.map((row) => row.failed) }]} />}
      table={<ReportTable label={title} columns={["Month", "Worked", "Failed · report", "Share that worked"].map((head) => ({ key: head, head: fill(head) }))}
        rows={rows.map((row, index) => ({ key: row.month, cells: [names[index], mono(countText(row.worked)), mono(countText(row.failed)), mono(row.worked + row.failed === 0 ? "—" : percentOf((row.worked / (row.worked + row.failed)) * 10_000))] }))} />} />
  );
}

/** The alerts opened in the period, by kind. */
export function AlertsCard({ alerts }: { alerts: OperationsAlerts }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Alerts by kind");
  const rows = alerts.by_kind;
  if (rows.length === 0) return <ReportCard title={title} chart={<CardNote>{fill("No alert was opened in this period.")}</CardNote>} />;
  const name = (kind: string) => ALERT_KIND_TITLES[kind]?.[language] ?? kind;
  const open = rows.filter((row) => row.open > 0);
  const closed = alerts.count - alerts.open;
  const state = alerts.open === 0 ? fill("All of them are closed.")
    : fill(closed === 0 ? "None closed, {open} still open ({kinds})." : closed === 1 ? "One closed, {open} still open ({kinds})." : "{closed} closed, {open} still open ({kinds}).", { closed: numberWord(closed, language), open: numberWord(alerts.open, language), kinds: open.slice(0, 2).map((row) => name(row.kind)).join(language === "ar" ? "، " : ", ") + (open.length > 2 ? "…" : "") });
  const more = rows.length - SHOWN;
  const highest = rows[0]!.count;
  return (
    <ReportCard title={title} foot={more > 0 ? `${state} ${counted(more, language, MORE_KINDS)}` : state}
      chart={<Meters names="long" rows={rows.slice(0, SHOWN).map((row) => ({ key: row.kind, label: name(row.kind), share: row.count / highest, value: <span className="font-mono font-semibold text-t1">{countText(row.count)}</span> }))} />}
      table={<ReportTable label={title} cols="2.4fr 1fr 1fr" columns={[{ key: "kind", head: fill("Kind · report") }, { key: "count", head: fill("Alerts · report") }, { key: "open", head: fill("Still open") }]}
        rows={rows.map((row) => ({ key: row.kind, cells: [name(row.kind), mono(countText(row.count)), mono(countText(row.open))] }))} />} />
  );
}

/** What is installed now, the newest version first. */
export function VersionsCard({ report }: { report: OperationsReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Which version are the clients on?");
  const { newest, unknown, rows, pinned } = report.versions;
  const all = report.servers;
  const value = (n: number) => <span className="font-semibold text-t1">{fill("{a} of {b}", { a: n, b: all })}</span>;
  const more = rows.length - SHOWN;
  const held = pinned.length === 0 ? undefined : pinned.length === 1 ? fill("{client} is held at {tag}, so it gets no updates.", { client: pinned[0]!.client.name, tag: pinned[0]!.tag }) : fill("{clients} are held at their version, so they get no updates.", { clients: counted(pinned.length, language, CLIENTS) });
  return (
    <ReportCard title={title} sub={counted(all, language, SERVERS)} foot={[more > 0 ? fill("The {n} newest versions are drawn. The table has them all.", { n: SHOWN }) : "", held].filter(Boolean).join(" ") || undefined}
      chart={<Meters rows={[...rows.slice(0, SHOWN).map((row) => ({ key: row.tag, label: row.tag, share: row.servers / all, fill: row.tag === newest ? "blue" as const : "grey" as const, value: value(row.servers) })),
        ...(unknown > 0 ? [{ key: "unknown", label: fill("Not known · report"), share: unknown / all, fill: "pale" as const, value: value(unknown) }] : [])]} />}
      table={<ReportTable label={title} columns={[{ key: "tag", head: fill("Version · report") }, { key: "day", head: fill("Released") }, { key: "servers", head: fill("Servers · report") }]}
        rows={[...rows.map((row) => ({ key: row.tag, cells: [<bdi key="tag" dir="ltr" className="font-sans">{row.tag}</bdi>, row.published_at ? formatInstantDayIn(row.published_at, language) : "—", mono(countText(row.servers))] })),
          ...(unknown > 0 ? [{ key: "unknown", cells: [fill("Not known · report"), "—", mono(countText(unknown))] }] : [])]} />} />
  );
}
