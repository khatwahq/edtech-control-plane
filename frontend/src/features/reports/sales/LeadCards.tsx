import { Link } from "react-router";

import { ExportBoardIcon } from "@/components/layout/boardIcons";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import { Soon } from "@/features/finance/expenses/bits";
import { useT } from "@/i18n";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { Donut } from "../kit/Donut";
import { RowMoney } from "../kit/Figures";
import { Meters } from "../kit/Meters";
import { CardNote, ReportCard } from "../kit/ReportCard";
import { ReportTable } from "../kit/ReportTable";
import type { SalesReport } from "../reportsApi";
import { amountText, counted, countText, moneyText, numberWord, percentOf } from "../words";
import { parts, planName } from "./words";

const LEADS_PATH = "/crm/leads";
const mono = (text: string) => <span className="font-mono">{text}</span>;
const percent = (bp: number | null) => (bp === null ? "—" : percentOf(bp));

/** The open leads that have not moved for more than two weeks, the longest first. */
export function StuckCard({ report }: { report: SalesReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Which leads are stuck?");
  const { stuck } = report;
  const more = stuck.count - stuck.rows.length;
  return (
    <ReportCard title={title} sub={fill("In the same stage for more than {n} days.", { n: stuck.after_days })} foot={more > 0 ? fill(more === 1 ? "{n} more is stuck. The total counts it." : "{n} more are stuck. The total counts them.", { n: numberWord(more, language) }) : undefined}
      action={<Button asChild variant="ghost" size="compact"><Link to={LEADS_PATH}>{fill("Open in the CRM")}</Link></Button>}
      table={stuck.rows.length === 0 ? <CardNote>{fill("No open lead is stuck.")}</CardNote> : (
        <ReportTable label={title} min={760} cols="1.2fr 1.1fr 1fr .8fr 1fr 1.1fr" columns={["Lead · report", "Brand · report", "Stage · report", "Days in it", "Worth", "Assigned to · report"].map((head) => ({ key: head, head: fill(head) }))}
          rows={[
            ...stuck.rows.map((row) => ({ key: row.id, cells: [
              <Link key="name" to={`${LEADS_PATH}/${encodeURIComponent(row.id)}`} dir="auto" title={row.name} className="block w-fit max-w-full truncate py-1.5 font-medium text-t1 hover:underline">{row.name}</Link>,
              <span key="brand" dir="auto" className="block w-fit max-w-full truncate">{row.brand_name || "—"}</span>,
              <StatusBadge key="stage" tone="blue" className="max-w-full"><span className="truncate">{fill(row.stage.name)}</span></StatusBadge>,
              <span key="days" className="font-mono font-semibold text-bad">{countText(row.days)}</span>,
              row.amount_minor === null ? <span key="none" className="text-t3">{fill("No estimate")}</span> : <RowMoney key="worth" minor={row.amount_minor} currency={row.currency ?? "EGP"} />,
              <span key="who" dir="auto" className="block w-fit max-w-full truncate">{row.assignee ?? fill("Nobody · report")}</span>,
            ] })),
            { key: "total", strong: true, tone: "soft" as const, cells: [fill("Total"), null, null, mono(countText(stuck.count)), amountText(stuck.amount_minor, stuck.without_rate, language), null] },
          ]} />
      )} />
  );
}

/** Why leads are lost, and after which stage. */
export function LostCard({ report }: { report: SalesReport }) {
  const fill = useFilledBoardText();
  const title = fill("Why do we lose them?");
  const { count, reasons } = report.lost;
  if (count === 0) return <ReportCard title={title} chart={<CardNote>{fill("No lead was lost in this period.")}</CardNote>} />;
  const stageName = new Map([...report.funnel, ...report.forecast.stages].map((row) => [row.stage, row.name]));
  const nameOf = (slug: string | null) => fill(slug === null ? "Not known · report" : stageName.get(slug) ?? slug);
  const stages = [...new Set(reasons.flatMap((row) => row.from_stages.map((one) => one.stage)))];
  const order = [...stageName.keys()];
  stages.sort((a, b) => order.indexOf(a ?? "") - order.indexOf(b ?? ""));
  const top = reasons[0]!;
  const alone = reasons[1]?.count !== top.count;
  const mostly = top.from_stages.find((one) => one.stage !== null && one.count * 2 > top.count);
  const sub = !alone || top.share_bp === null ? undefined
    : mostly && top.count > 1 ? fill("“{reason}” is {p} of the losses, most of it from “{stage}”.", { reason: fill(top.name), p: percentOf(top.share_bp), stage: nameOf(mostly.stage) })
      : fill("“{reason}” is {p} of the losses.", { reason: fill(top.name), p: percentOf(top.share_bp) });
  return (
    <ReportCard title={title} sub={sub}
      chart={<Donut slices={parts(reasons.map((row) => ({ key: row.reason, name: fill(row.name), count: row.count })), fill("The rest")).map((one) => ({ key: one.key, label: one.name, fill: one.fill, value: one.count, short: countText(one.count) }))}>
        <Middle n={count} text={fill("lost · report")} />
      </Donut>}
      table={<ReportTable label={title} min={180 + stages.length * 84} columns={[{ key: "reason", head: fill("Reason · report") }, ...stages.map((stage) => ({ key: stage ?? "none", head: fill("From “{stage}”", { stage: nameOf(stage) }) })), { key: "all", head: fill("In all") }]}
        rows={reasons.map((row) => ({ key: row.reason, cells: [fill(row.name), ...stages.map((stage) => mono(countText(row.from_stages.find((one) => one.stage === stage)?.count ?? 0))), mono(countText(row.count))] }))} />} />
  );
}
const Middle = ({ n, text }: { n: number; text: string }) => <><bdi dir="ltr" className="text-[18px] font-semibold leading-tight text-t1">{countText(n)}</bdi><span className="text-[11px] text-t3">{text}</span></>;

/** What the leads that came in ask for. */
export function PackagesCard({ report }: { report: SalesReport }) {
  const fill = useFilledBoardText();
  const title = fill("What do they want to buy?");
  const rows = report.packages;
  if (report.new.count === 0) return <ReportCard title={title} chart={<CardNote>{fill("No lead came in during this period.")}</CardNote>} />;
  const nameOf = (name: string | null) => (name === null ? fill("Not decided yet · report") : planName(name, fill));
  const top = rows.find((row) => row.name !== null);
  const sub = !top ? fill("Nobody chose a package yet.") : top.count * 2 > report.new.count ? fill("Most of them ask about {name}.", { name: nameOf(top.name) }) : fill("The most asked for: {name}.", { name: nameOf(top.name) });
  return (
    <ReportCard title={title} sub={sub}
      chart={<Donut slices={parts(rows.map((row) => ({ key: row.name ?? "", name: nameOf(row.name), count: row.count })), fill("The rest")).map((one) => ({ key: one.key, label: one.name, fill: one.fill, value: one.count, short: countText(one.count) }))}>
        <Middle n={report.new.count} text={fill("leads · report")} />
      </Donut>}
      table={<ReportTable label={title} columns={[{ key: "package", head: fill("Package · report") }, { key: "count", head: fill("Leads · report") }, { key: "won", head: fill("Won · report") }]}
        rows={rows.map((row) => ({ key: row.name ?? "none", cells: [nameOf(row.name), mono(countText(row.count)), mono(countText(row.won))] }))} />} />
  );
}

const OTHER_SUBJECTS: Parameters<typeof counted>[2] = { en: ["other subject", "other subjects"], ar: ["مادة تانية", "مادتين تانيين", "مواد تانية", "مادة تانية"] };
const ENOUGH = 5; // leads of a subject, before the page names it as the one that closes most

/** Which subjects' teachers become clients. */
export function SubjectsCard({ report }: { report: SalesReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Which teachers close the most?");
  const { rows, others } = report.subjects;
  if (report.new.count === 0) return <ReportCard title={title} chart={<CardNote>{fill("No lead came in during this period.")}</CardNote>} />;
  const all = [...rows.map((row) => ({ key: row.name ?? "none", name: row.name ?? fill("No subject written"), count: row.count, won: row.won, bp: row.won_bp })),
    ...(others.count > 0 ? [{ key: "others", name: others.subjects < 3 ? counted(others.subjects, language, OTHER_SUBJECTS) : fill("{n} other subjects", { n: others.subjects }), count: others.count, won: others.won, bp: others.won_bp }] : [])];
  const best = rows.filter((row) => row.name !== null && row.count >= ENOUGH && row.won > 0).sort((a, b) => (b.won_bp ?? 0) - (a.won_bp ?? 0));
  const sub = best[0] && best[0].won_bp !== best[1]?.won_bp ? fill("{subject} closes {p}, the most of those with {n} leads or more.", { subject: best[0].name!, p: percent(best[0].won_bp), n: ENOUGH }) : fill("The share of each that became a client.");
  const highest = Math.max(1, ...all.map((row) => row.bp ?? 0)) * 1.15;
  return (
    <ReportCard title={title} sub={sub}
      chart={<Meters names="client" rows={all.map((row) => ({ key: row.key, label: row.name, share: (row.bp ?? 0) / highest, value: <bdi dir="ltr" className="font-mono font-semibold text-t1">{percent(row.bp)}</bdi> }))} />}
      table={<ReportTable label={title} columns={[{ key: "subject", head: fill("Subject · report") }, { key: "count", head: fill("Leads · report") }, { key: "won", head: fill("Won · report") }, { key: "share", head: fill("Share won") }]}
        rows={all.map((row) => ({ key: row.key, cells: [<span key="name" dir="auto">{row.name}</span>, mono(countText(row.count)), mono(countText(row.won)), mono(percent(row.bp))] }))} />} />
  );
}

/** Each source: what came, how it went, and what those clients paid so far (for a reader of the revenue). */
export function SourcesTable({ report }: { report: SalesReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Which source is worth it?");
  const { rows, total, collected } = report.sources;
  if (rows.length === 0) return null;
  const nameOf = (row: (typeof rows)[number]) => fill(row.source === null ? "Not written" : row.name ?? row.source);
  const paid = !collected.hidden;
  const best = [...rows].sort((a, b) => (b.collected_minor ?? 0) - (a.collected_minor ?? 0))[0]!;
  const sub = paid && (best.collected_minor ?? 0) > 0 ? fill(rows.some((row) => row.without_rate?.length) ? "“{source}” brought the most in pounds so far: {amount}." : "“{source}” brought the most money so far: {amount}.", { source: nameOf(best), amount: moneyText(best.collected_minor!, language) }) : undefined;
  const cells = (row: typeof total) => [mono(countText(row.count)), mono(countText(row.demos)), mono(countText(row.won)), <span key="share" className="font-mono font-semibold text-t1">{percent(row.won_bp)}</span>, mono(row.days_to_win === null ? "—" : String(Math.round(row.days_to_win))),
    ...(paid ? [row.without_rate?.length ? <span key="paid" className="font-semibold text-t1">{amountText(row.collected_minor ?? 0, row.without_rate, language).split(" + ").map((one, index) => <span key={one}>{index > 0 && " + "}<span className="whitespace-nowrap">{one}</span></span>)}</span> : <RowMoney key="paid" minor={row.collected_minor ?? 0} className="font-semibold text-t1" />] : [])];
  return (
    <ReportCard title={title} sub={sub} foot={paid ? fill(total.without_rate?.length ? "An amount without an exchange rate stands beside the pounds and is not added to them." : "Paid so far counts pounds. A payment in another currency counts only when it has an exchange rate.") : fill("What the clients paid needs the revenue permission.")}
      action={<Soon><Button variant="ghost" size="compact" disabled><ExportBoardIcon aria-hidden="true" strokeWidth={1.75} className="size-3.5" />Excel</Button></Soon>}
      table={<ReportTable label={title} min={640} columns={["Source · report", "Leads · report", "Demos · report", "Won · report", "Share won", "Days to win", ...(paid ? ["Paid so far"] : [])].map((head) => ({ key: head, head: fill(head) }))}
        rows={[...rows.map((row) => ({ key: row.source ?? "none", cells: [nameOf(row), ...cells(row)] })), { key: "total", strong: true, tone: "soft" as const, cells: [fill("Total"), ...cells(total)] }]} />} />
  );
}
