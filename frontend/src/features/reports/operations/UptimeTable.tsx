import { Link } from "react-router";

import { useT } from "@/i18n";
import { formatClock, formatDayShortIn, formatMonthLongIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { waitText } from "../crm/words";
import { NotMeasuredBox } from "../kit/Figures";
import { ReportCard } from "../kit/ReportCard";
import { ReportTable } from "../kit/ReportTable";
import type { OperationsReport } from "../reportsApi";
import { counted, SERVERS } from "../words";
import { dayAt, uptimeText } from "./words";

const CHECKED: Parameters<typeof counted>[2] = { en: ["day checked", "days checked"], ar: ["يوم واحد عليه مراقبة", "يومين عليهم مراقبة", "أيام عليها مراقبة", "يوم عليه مراقبة"] };

/** Each server's days of the period, how long it was down and the share of the checks it answered. */
export function UptimeTable({ report }: { report: OperationsReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Servers: up and down");
  const { rows, starts_at: startsAt } = report.uptime;
  const { from, to } = report.period;
  const daily = !startsAt && rows.some((row) => row.days.length > 0);
  const oneMonth = from.slice(0, 7) === to.slice(0, 7) && from.endsWith("-01") && from !== to; // not for "Today" or 7 days
  const unchecked = rows.filter((row) => row.bp === null);
  const sub = startsAt ? fill("The checks of today begin at {time}. Until then there is nothing to show.", { time: formatClock(startsAt) }) : unchecked.length === 0 ? undefined : unchecked.length === 1 ? fill("{server} is not checked, so it does not count.", { server: unchecked[0]!.server.label })
    : fill("{servers} are not checked, so they do not count.", { servers: counted(unchecked.length, language, SERVERS) });
  const strip = (days: (number | null)[]) => {
    const bad = days.flatMap((bp, index) => (bp !== null && bp < 10_000 ? [`${formatDayShortIn(dayAt(from, index), language)} ${uptimeText(bp)}`] : []));
    const checked = days.filter((bp) => bp !== null).length;
    const said = `${counted(checked, language, CHECKED)}. ${bad.length === 0 ? fill("Every check was answered.") : `${fill("Not every check was answered on:")} ${bad.join(language === "ar" ? "، " : ", ")}`}`;
    return (
      <span role="img" aria-label={said} className="flex h-4 w-full gap-0.5">
        {days.map((bp, index) => <span key={index} title={`${formatDayShortIn(dayAt(from, index), language)}: ${bp === null ? fill("Not measured") : uptimeText(bp)}`} className={cn("h-full min-w-0 max-w-3.5 flex-1 rounded-[2px]", bp === null ? "bg-soft" : bp < 10_000 ? "bg-bad-fill" : "bg-success")} />)}
      </span>
    );
  };
  return (
    <ReportCard title={title} sub={sub} foot={startsAt ? undefined : daily ? fill("Green: every check of the day was answered. Red: at least one was not. Grey: not checked.") : fill("The days show for a period of up to 92 days.")}
      table={<ReportTable label={title} min={daily ? 860 : 560} cols={daily ? "1.1fr 1.1fr 2.8fr .8fr .7fr" : undefined}
        columns={[{ key: "server", head: fill("Server · report") }, { key: "client", head: fill("Client · section") },
          ...(daily ? [{ key: "days", head: oneMonth ? fill("Every day of {month}", { month: formatMonthLongIn(from.slice(0, 7), language) }) : fill("Every day of the period") }] : []),
          { key: "down", head: fill("Down for") }, { key: "up", head: fill("Up · report") }]}
        rows={rows.map((row) => ({ key: row.server.id, cells: [
          <Link key="server" to={`/fleet/servers/${encodeURIComponent(row.server.id)}/status`} dir="ltr" title={row.server.label} className="block w-fit max-w-full truncate py-1.5 font-mono text-[12.5px] text-t1 hover:underline">{row.server.label}</Link>,
          <span key="client" dir="auto" title={row.client?.name} className="block w-fit max-w-full truncate">{row.client?.name ?? "—"}</span>,
          ...(daily ? [row.bp === null ? <NotMeasuredBox key="days" /> : <span key="days">{strip(row.days)}</span>] : []),
          row.down_minutes === null ? <NotMeasuredBox key="down" /> : <span key="down" className={cn(row.down_minutes > 0 && "text-t1")}>{waitText(row.down_minutes, language)}</span>,
          row.bp === null ? <NotMeasuredBox key="up" /> : <span key="up" className="font-mono">{uptimeText(row.bp)}</span>,
        ] }))} />} />
  );
}
