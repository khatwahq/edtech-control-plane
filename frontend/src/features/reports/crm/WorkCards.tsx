import { useT } from "@/i18n";
import { formatDayShortIn, formatMonthLongIn, formatMonthNameIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { Columns } from "../kit/Columns";
import { Donut } from "../kit/Donut";
import { NotMeasured } from "../kit/Figures";
import { Lines } from "../kit/Lines";
import { Meters } from "../kit/Meters";
import { CardNote, ReportCard } from "../kit/ReportCard";
import { ReportTable } from "../kit/ReportTable";
import type { CrmActivityReport } from "../reportsApi";
import { parts } from "../sales/words";
import { counted, countText, numberWord, percentOf } from "../words";
import { CONTACT_COUNTS, CONTACTS, outcomes, SPEED } from "./words";

const mono = (text: string) => <span className="font-mono">{text}</span>;
const percent = (bp: number | null) => (bp === null ? "—" : percentOf(bp));

/** The contacts of the newest 8 weeks, by kind. */
export function WeeksCard({ report }: { report: CrmActivityReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("How much does the team work?");
  const weeks = report.by_week.map((row) => ({ ...row, all: row.calls + row.whatsapp + row.meetings }));
  const highest = Math.max(...weeks.map((row) => row.all));
  if (highest === 0) return <ReportCard title={title} chart={<CardNote>{fill("Nothing was logged in these 8 weeks.")}</CardNote>} />;
  const top = weeks.filter((row) => row.all === highest);
  const names = weeks.map((row) => formatDayShortIn(row.from, language));
  const contacts = counted(highest, language, CONTACTS);
  const sub = top.length > 1 ? undefined : top[0] === weeks.at(-1) ? fill("The last week was the highest: {contacts}.", { contacts }) : fill("The week of {day} was the highest: {contacts}.", { day: formatDayShortIn(top[0]!.from, language), contacts });
  return (
    <ReportCard title={title} sub={sub} foot={fill("Each week begins on the Saturday written under it.")}
      chart={<Columns stacked whole wide height={160} labels={names} text={countText} series={[
        { label: fill("Calls · report"), fill: "blue", values: weeks.map((row) => row.calls) }, { label: fill("WhatsApp"), fill: "blue2", values: weeks.map((row) => row.whatsapp) }, { label: fill("Meetings and demos"), fill: "blue3", values: weeks.map((row) => row.meetings) },
      ]} />}
      table={<ReportTable label={title} columns={["Week", "Calls · report", "WhatsApp", "Meetings and demos"].map((head) => ({ key: head, head: fill(head) }))}
        rows={weeks.map((row, index) => ({ key: row.from, cells: [names[index], mono(countText(row.calls)), mono(countText(row.whatsapp)), mono(countText(row.meetings))] }))} />} />
  );
}

const NOT_CONTACTED: Parameters<typeof counted>[2] = {
  en: ["lead not contacted yet.", "leads not contacted yet."],
  ar: ["عميل محتمل واحد لسه محدش كلّمه.", "عميلين محتملين لسه محدش كلّمهم.", "عملاء محتملين لسه محدش كلّمهم.", "عميل محتمل لسه محدش كلّمهم."],
};
const WAITED: Parameters<typeof counted>[2] = {
  en: ["lead waited more than a day.", "leads waited more than a day."],
  ar: ["عميل محتمل واحد استنى أكتر من يوم.", "عميلين محتملين استنوا أكتر من يوم.", "عملاء محتملين استنوا أكتر من يوم.", "عميل محتمل استنوا أكتر من يوم."],
};
const ENOUGH = 5; // leads in a group, before the page answers its question with it

/** Whether a quick first contact wins more. */
export function SpeedCard({ report }: { report: CrmActivityReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Does a quick answer win more?");
  const rows = report.by_speed;
  const waiting = report.first_response.not_contacted;
  const waitingText = waiting > 0 ? counted(waiting, language, NOT_CONTACTED) : "";
  if (rows.every((row) => row.leads === 0)) return <ReportCard title={title} foot={waitingText || undefined} chart={<CardNote>{fill("No lead of this period was contacted.")}</CardNote>} />;
  const [quick, slow] = [rows[0]!, rows.at(-1)!];
  const values = { a: percent(quick.won_bp), b: percent(slow.won_bp) };
  const sub = quick.leads < ENOUGH || slow.leads < ENOUGH || quick.won_bp === null || slow.won_bp === null ? fill("Too few leads to say. The share won of each:")
    : quick.won_bp > slow.won_bp ? fill("Yes: {a} are won within an hour, and {b} after a day.", values) : fill("Not here: {a} are won within an hour, and {b} after a day.", values);
  const highest = Math.max(1, ...rows.map((row) => row.won_bp ?? 0)) * 1.2;
  const late = slow.leads > 0 ? counted(slow.leads, language, WAITED) : "";
  return (
    <ReportCard title={title} sub={sub} foot={[late, waitingText].filter(Boolean).join(" ") || undefined}
      chart={<Meters names="client" rows={rows.map((row) => ({ key: row.speed, label: fill(SPEED[row.speed] ?? row.speed), share: (row.won_bp ?? 0) / highest, value: <bdi dir="ltr" className="font-mono font-semibold text-t1">{percent(row.won_bp)}</bdi> }))} />}
      table={<ReportTable label={title} columns={["First contact", "Leads · report", "Won · report", "Share won"].map((head) => ({ key: head, head: fill(head) }))}
        rows={rows.map((row) => ({ key: row.speed, cells: [fill(SPEED[row.speed] ?? row.speed), mono(countText(row.leads)), mono(countText(row.won)), mono(percent(row.won_bp))] }))} />} />
  );
}

/** How many contacts the leads won in the period took. */
export function ContactsCard({ report }: { report: CrmActivityReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("How many contacts does it take to win?");
  const rows = report.contacts_to_win.filter((row) => row.contacts !== "0" || row.won > 0);
  const all = rows.reduce((sum, row) => sum + row.won, 0);
  if (all === 0) return <ReportCard title={title} chart={<CardNote>{fill("No lead was won in this period.")}</CardNote>} />;
  // "5-6" and "7+" in the order they are written, in Arabic too
  const names = rows.map((row) => { const name = CONTACT_COUNTS[row.contacts] ?? row.contacts; return language === "ar" ? `\u2066${name}\u2069` : name; });
  const from = (start: string) => rows.slice(Math.max(0, rows.findIndex((row) => row.contacts === start))).reduce((sum, row) => sum + row.won, 0);
  const few = all - from("3_4");
  const most = ([["7_plus", 7], ["5_6", 5], ["3_4", 3]] as const).find(([start]) => from(start) * 2 > all);
  const sub = [most ? fill("Most took {n} or more.", { n: most[1] }) : few * 2 > all ? fill("Most took two or fewer.") : "", few === 0 ? fill("Nobody was won with one or two.") : ""].filter(Boolean).join(" ");
  return (
    <ReportCard title={title} sub={sub || undefined}
      chart={<Columns whole labels={names} text={countText} series={[{ label: fill("Won · report"), fill: "blue", values: rows.map((row) => row.won) }]} />}
      table={<ReportTable label={title} columns={[{ key: "contacts", head: fill("Contacts · report") }, { key: "won", head: fill("Won · report") }]} rows={rows.map((row, index) => ({ key: row.contacts, cells: [mono(names[index]!), mono(countText(row.won))] }))} />} />
  );
}

/** The share of each month's follow-ups that were done before they were late. */
export function OnTimeCard({ report }: { report: CrmActivityReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Are follow-ups done on time?");
  const rows = report.on_time;
  const known = rows.filter((row): row is (typeof rows)[number] & { bp: number } => row.bp !== null);
  if (known.length === 0) return <ReportCard title={title} chart={<CardNote>{fill("No follow-up was due in these months.")}</CardNote>} />;
  const sorted = [...known].sort((a, b) => b.bp - a.bp);
  const [best, worst, last] = [sorted[0]!, sorted.at(-1)!, known.at(-1)!];
  const month = (row: { month: string }) => formatMonthLongIn(row.month, language);
  const now = { p: percentOf(last.bp), month: month(last) };
  const alone = known.length > 2 && best.bp > sorted[1]!.bp && worst.bp < sorted.at(-2)!.bp;
  const sub = !alone ? fill("{p} in {month}.", now)
    : last === best ? fill("{p} in {month}, the best month. The worst was {worst}.", { ...now, worst: month(worst) })
      : last === worst ? fill("{p} in {month}, the worst month. The best was {best}.", { ...now, best: month(best) }) : fill("{p} in {month}. The best was {best}, the worst {worst}.", { ...now, best: month(best), worst: month(worst) });
  const names = rows.map((row) => formatMonthNameIn(row.month, language));
  return (
    <ReportCard title={title} sub={sub} foot={fill("A follow-up that was moved counts by its new day.")}
      chart={<Lines top={100} labels={names} text={(value) => `${Math.round(value)}%`} series={[{ label: fill("On time"), fill: "blue", values: rows.map((row) => (row.bp === null ? null : row.bp / 100)) }]} />}
      table={<ReportTable label={title} columns={[{ key: "month", head: fill("Month") }, { key: "due", head: fill("Due · report") }, { key: "share", head: fill("On time") }]}
        rows={rows.map((row, index) => ({ key: row.month, cells: [names[index], mono(countText(row.due)), row.bp === null ? <NotMeasured key="none" /> : mono(percentOf(row.bp))] }))} />} />
  );
}

/** How the calls ended. */
export function OutcomesCard({ report }: { report: CrmActivityReport }) {
  const fill = useFilledBoardText();
  const title = fill("How do the calls end?");
  const rows = outcomes(report.outcomes, fill);
  const all = report.calls.count;
  if (all === 0 || rows.length === 0) return <ReportCard title={title} chart={<CardNote>{fill("No call in this period")}</CardNote>} />;
  const share = (key: string) => { const count = rows.find((row) => row.key === key)?.count ?? 0; return count > 0 ? percentOf((count / all) * 10_000) : null; };
  const [silent, keen] = [share("no_answer"), share("interested")];
  const sub = [silent ? fill("{p} got no answer.", { p: silent }) : "", keen ? fill("{p} turned out interested.", { p: keen }) : ""].filter(Boolean).join(" ");
  return (
    <ReportCard title={title} sub={sub || undefined}
      chart={<Donut slices={parts(rows, fill("The rest")).map((one) => ({ key: one.key, label: one.name, fill: one.fill, value: one.count, short: countText(one.count) }))}>
        <bdi dir="ltr" className="text-[18px] font-semibold leading-tight text-t1">{countText(all)}</bdi><span className="text-[11px] text-t3">{fill("calls · report")}</span>
      </Donut>}
      table={<ReportTable label={title} columns={[{ key: "outcome", head: fill("Result · report") }, { key: "calls", head: fill("Calls · report") }]} rows={rows.map((row) => ({ key: row.key, cells: [row.name, mono(countText(row.count))] }))} />} />
  );
}

/** The leads with a demo booked in each month, and those that had it. */
export function DemosCard({ report }: { report: CrmActivityReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Do the booked demos happen?");
  const rows = report.demos;
  const sum = (key: "booked" | "held") => rows.reduce((total, row) => total + row[key], 0);
  if (sum("booked") === 0) return <ReportCard title={title} chart={<CardNote>{fill("No demo was booked in these months.")}</CardNote>} />;
  const names = rows.map((row) => formatMonthNameIn(row.month, language));
  const [held, booked] = [sum("held"), sum("booked")];
  const sub = held === 0 ? fill("None of {booked} happened so far.", { booked }) : held === 1 ? fill("One of {booked} happened so far.", { booked }) : fill("{held} of {booked} happened so far.", { held: numberWord(held, language), booked });
  return (
    <ReportCard title={title} sub={sub} foot={fill("Leads with a demo in the month: a lead counts once, and a demo still to come counts as booked.")}
      chart={<Columns whole labels={names} text={countText} series={[{ label: fill("Booked · report"), fill: "grey", values: rows.map((row) => row.booked) }, { label: fill("Happened"), fill: "blue", values: rows.map((row) => row.held) }]} />}
      table={<ReportTable label={title} columns={["Month", "Booked · report", "Happened"].map((head) => ({ key: head, head: fill(head) }))} rows={rows.map((row, index) => ({ key: row.month, cells: [names[index], mono(countText(row.booked)), mono(countText(row.held))] }))} />} />
  );
}
