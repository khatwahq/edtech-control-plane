import { useT } from "@/i18n";
import { cairoToday, formatDayIn, formatDayShortIn, formatMonthLongIn, formatMonthNameIn, formatWeekdayIn, weekdayOf } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { Columns } from "../kit/Columns";
import { ClientName, NotMeasured } from "../kit/Figures";
import { Lines } from "../kit/Lines";
import { Meters } from "../kit/Meters";
import { CardNote, ReportCard } from "../kit/ReportCard";
import { ReportTable } from "../kit/ReportTable";
import type { AiReport } from "../reportsApi";
import { ATTEMPTS, CLIENTS, counted, countText, MONTHS, numberWord } from "../words";
import { UNKNOWN, whyText } from "./words";

const number = (value: number | null) => (value === null ? <NotMeasured /> : <span className="font-mono">{countText(value)}</span>);

/** The weekday with the least use, when each weekday was seen twice or more and one is clearly under the rest; its day, to be named. */
function quietest(rows: { day: string; minutes: number | null }[]): string | null {
  const found = new Map<number, { day: string; sum: number; n: number }>();
  for (const row of rows) {
    if (row.minutes === null) continue;
    const key = weekdayOf(row.day);
    const held = found.get(key) ?? { day: row.day, sum: 0, n: 0 };
    found.set(key, { ...held, sum: held.sum + row.minutes, n: held.n + 1 });
  }
  const days = [...found.values()].map((one) => ({ day: one.day, n: one.n, mean: one.sum / one.n })).sort((a, b) => a.mean - b.mean);
  return days.length === 7 && days.every((one) => one.n > 1) && days[0]!.mean < days[1]!.mean ? days[0]!.day : null;
}

/** The minutes of each day; of each month when the period is longer than the daily list. */
export function DaysCard({ report }: { report: AiReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const daily = report.by_day.length > 0;
  const rows = daily ? report.by_day.map((row) => ({ ...row, key: row.day })) : report.by_month.map((row) => ({ ...row, key: row.month }));
  const oneMonth = daily && rows[0]!.key.slice(0, 7) === rows.at(-1)!.key.slice(0, 7);
  const title = daily ? fill("Minutes each day") : fill("Minutes each month");
  const long = rows.map((row) => (daily ? formatDayShortIn(row.key, language) : formatMonthNameIn(row.key, language)));
  if (rows.every((row) => row.minutes === null)) return <ReportCard title={title} chart={<CardNote>{fill("No client sent its Khatwa AI numbers for these days.")}</CardNote>} />;
  const { minutes, attempts } = report;
  const rate = minutes.count && attempts.count ? attempts.count / minutes.count : null;
  const quiet = daily ? quietest(report.by_day) : null;
  const foot = [rate !== null && rate >= 1 ? fill("About {attempts} a minute.", { attempts: counted(Math.round(rate), language, ATTEMPTS) }) : "", quiet ? fill("{day} is the quietest day.", { day: formatWeekdayIn(quiet, language) }) : ""].filter(Boolean).join(" ");
  return (
    <ReportCard title={title} sub={oneMonth ? formatMonthLongIn(rows[0]!.key.slice(0, 7), language) : undefined} foot={foot || undefined}
      chart={<Columns dense={daily} wide={daily && !oneMonth} labels={oneMonth ? rows.map((row) => String(Number(row.key.slice(8)))) : long} said={long} text={countText} series={[{ label: fill("Minutes"), fill: "blue", values: rows.map((row) => row.minutes) }]} />}
      table={<div className="max-h-[340px] overflow-y-auto"><ReportTable label={title} columns={[{ key: "day", head: daily ? fill("Day") : fill("Month") }, { key: "minutes", head: fill("Minutes") }, { key: "attempts", head: fill("Attempts · report") }]}
        rows={rows.map((row, index) => ({ key: row.key, cells: [long[index], number(row.minutes), number(row.attempts)] }))} /></div>} />
  );
}

/** The average speaking score of each month, from the first one that has a score. */
export function ScoreCard({ report }: { report: AiReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Average speaking score");
  const rows = report.by_month.slice(report.by_month.findIndex((row) => row.score !== null));
  if (report.by_month.every((row) => row.score === null)) return <ReportCard title={title} chart={<CardNote>{fill("No recording was scored in these months.")}</CardNote>} />;
  const names = rows.map((row) => formatMonthNameIn(row.month, language));
  return (
    <ReportCard title={title} sub={fill("Out of 100")}
      chart={<Lines top={100} labels={names} text={countText} series={[{ label: fill("Average score"), fill: "blue", values: rows.map((row) => row.score) }]} />}
      table={<ReportTable label={title} columns={[{ key: "month", head: fill("Month") }, { key: "score", head: fill("Average score") }]} rows={rows.map((row, index) => ({ key: row.month, cells: [names[index], number(row.score)] }))} />} />
  );
}

/** Each client's minutes of the cycle it is in today: who runs out before the cycle renews. */
export function LeftCard({ report }: { report: AiReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("When do the minutes run out?");
  const { why, clients } = report.minutes_left;
  if (!clients) return <ReportCard title={title} chart={<CardNote>{whyText(why, fill) ?? fill("Not measured")}</CardNote>} />;
  if (clients.length === 0) return <ReportCard title={title} chart={<CardNote>{fill("No client has a minutes balance today.")}</CardNote>} />;
  const minutes = (ms: number) => Math.floor(ms / 60_000);
  // a day that has come is not "around 27 Dec" any more: the balance is empty, or about to be
  const today = cairoToday();
  const isOut = (row: (typeof clients)[number]) => row.left_ms <= 0 || (row.runs_out_on !== null && row.runs_out_on < today);
  const out = clients.filter(isOut);
  const ending = clients.filter((row) => row.runs_out_on !== null && !isOut(row));
  const first = ending[0];
  const day = (on: string) => (on === today ? fill("today · report") : formatDayShortIn(on, language));
  const over = out.length === 0 ? "" : out.length === 1 ? fill("{client} has run out: offer it a top-up.", { client: out[0]!.client.name }) : fill("{clients} have run out: offer them a top-up.", { clients: counted(out.length, language, CLIENTS) });
  const soon = !first ? (over ? "" : fill("Every balance lasts until it renews."))
    : first.runs_out_on === today ? fill("{client} runs out today, before it renews: offer it a top-up.", { client: first.client.name })
      : ending.length === 1 ? fill("{client} runs out around {day}, before it renews: offer it a top-up.", { client: first.client.name, day: formatDayShortIn(first.runs_out_on, language) })
      : fill("{n} run out before they renew. The first: {client}, around {day}.", { n: numberWord(ending.length, language), client: first.client.name, day: formatDayShortIn(first.runs_out_on, language) });
  const sub = [over, soon].filter(Boolean).join(" ");
  const ends = (row: (typeof clients)[number]) => (isOut(row) ? fill("Has run out") : row.runs_out_on ? day(row.runs_out_on) : fill("Lasts · report"));
  return (
    <ReportCard title={title} sub={sub} foot={fill("Minutes left of today's cycle. A plan's minutes renew every month.")}
      chart={<Meters names="client" rows={clients.map((row) => ({ key: row.client.id, label: row.client.name, share: row.limit_ms ? row.left_ms / row.limit_ms : 0, fill: isOut(row) ? "bad" : row.runs_out_on ? "warn" : "blue", value: <bdi dir="ltr" className="font-mono font-semibold text-t1">{countText(minutes(row.left_ms))}</bdi> }))} />}
      table={<ReportTable label={title} min={460} columns={[{ key: "client", head: fill("Client · section") }, { key: "left", head: fill("Minutes left") }, { key: "of", head: fill("Of · report") }, { key: "ends", head: fill("Runs out") }, { key: "renews", head: fill("Renews") }]}
        rows={clients.map((row) => ({ key: row.client.id, cells: [<ClientName key="name" name={row.client.name} />, number(minutes(row.left_ms)), number(minutes(row.limit_ms)),
          <span key="ends" className={cn(isOut(row) ? "font-medium text-bad" : row.runs_out_on && "font-medium text-warn-text")}>{ends(row)}</span>, formatDayIn(row.renews_on, language)] }))} />} />
  );
}

/** What the providers charge us for a minute, month by month. */
export function CostCard({ report }: { report: AiReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Is a minute getting cheaper for us?");
  const all = report.provider_cost_per_minute;
  const rows = all.slice(Math.max(0, all.findIndex((row) => row.micro_usd !== null)));
  const known = rows.filter((row): row is { month: string; micro_usd: number } => row.micro_usd !== null);
  if (known.length === 0) return <ReportCard title={title} chart={<CardNote>{fill("No cost is recorded for these months.")}</CardNote>} />;
  const cents = (micro: number) => (micro / 10_000).toFixed(1);
  const [first, last] = [known[0]!, known.at(-1)!];
  const values = { a: cents(first.micro_usd), b: cents(last.micro_usd), months: counted(rows.length, language, MONTHS) };
  const sub = known.length === 1 ? fill("{a} cents in {month}.", { a: values.a, month: formatMonthLongIn(first.month, language) })
    : values.a === values.b ? fill("The same in {months}: {a} cents.", { months: values.months, a: values.a })
      : last.micro_usd < first.micro_usd ? fill("Yes: from {a} to {b} cents in {months}.", values) : fill("No: from {a} to {b} cents in {months}.", values);
  const names = rows.map((row) => formatMonthNameIn(row.month, language));
  return (
    <ReportCard title={title} sub={sub} foot={fill("What Azure and the feedback models charge, without our server.")}
      chart={<Lines labels={names} text={(value) => value.toFixed(1)} series={[{ label: fill("Cents a minute"), fill: "blue", values: rows.map((row) => (row.micro_usd === null ? null : row.micro_usd / 10_000)) }]} />}
      table={<ReportTable label={title} columns={[{ key: "month", head: fill("Month") }, { key: "cents", head: fill("Cents a minute") }]}
        rows={rows.map((row, index) => ({ key: row.month, cells: [names[index], row.micro_usd === null ? <NotMeasured key="none" /> : <span key="cents" className="font-mono">{cents(row.micro_usd)}</span>] }))} />} />
  );
}

/** The board's last questions: no platform sends what they need, so the page says so instead of drawing them. */
export function UnknownCard({ names }: { names: string[] }) {
  const fill = useFilledBoardText();
  return (
    <ReportCard title={fill("Not known yet")} sub={fill("The platforms do not report these yet. They come with “Students and learning”.")}
      chart={<ul className="m-0 flex list-none flex-col p-0">{names.map((name) => <li key={name} className="border-t border-line py-2.5 text-[13px] leading-[1.65] text-t2">{fill(UNKNOWN[name] ?? name)}</li>)}</ul>} />
  );
}
