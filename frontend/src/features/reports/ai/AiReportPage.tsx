import { useClientOptions } from "@/features/finance/expenses/useExpenseData";
import { SparkleIcon } from "@/components/layout/boardIcons";
import { amountDigits } from "@/features/khatwa-ai/format";
import { useT } from "@/i18n";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { Change, KpiCard, NotMeasured } from "../kit/Figures";
import { ReportBody } from "../kit/ReportFrame";
import { ReportShell } from "../kit/ReportShell";
import { ReportEmpty } from "../kit/ReportStates";
import { UnknownCard } from "../kit/UnknownCard";
import { type AiReport, useGetAiReportQuery } from "../reportsApi";
import { useReportFilters } from "../useReportFilters";
import { againstText, CLIENTS, counted, countText, numberWord, percentOf, sinceText } from "../words";
import { CostCard, DaysCard, LeftCard, ScoreCard } from "./AiCards";
import { AiClientsCard } from "./AiClientsCard";
import { UNKNOWN, whyText } from "./words";

const isEmpty = (report: AiReport) => report.subscribed === 0 && report.by_client.length === 0;

/**
 * Reports, Khatwa AI (Screen 79): how much it is used, how good the scores are, and what it leaves. Two sources side by side, never mixed:
 * the platforms' daily reports for the use, the Khatwa AI service for the money, in dollars (docs/design/reports.md §4).
 */
export function AiReportPage() {
  const fill = useFilledBoardText();
  const { language } = useT();
  const filters = useReportFilters();
  const { clients, loaded } = useClientOptions();
  const query = useGetAiReportQuery(filters.params);
  const data = query.isError ? undefined : query.currentData;
  const chosen = data?.client && !clients.some((client) => client.id === data.client!.id) ? [data.client] : [];
  // the answer does not say that a client is archived; the list of clients leaves out only those, for a reader of it and when it is whole
  const missing = data?.client?.counted === false && chosen.length > 0;
  const archived = missing && loaded && clients.length < 200;
  const whyEmpty = archived ? "It is archived, and there is nothing of its Khatwa AI in this period."
    : missing ? "There is nothing of its Khatwa AI in this period."
      : data?.client ? "It shows here after Khatwa AI is turned on for it and its students record." : "A live client shows here after Khatwa AI is turned on for it and its students record.";

  return (
    <ReportShell current="khatwa-ai" filters={filters} clients={[...clients, ...chosen]} period={data?.period} before={data?.compared_with} partial={data && data.measured < data.subscribed}
      asked={data?.client} moneyCounts
      source={data && (data.client ? fill("Platform numbers: {name} only.", { name: data.client.name }) + sinceText(data.client, language, fill)
        : fill(data.measured === 0 ? "{clients} on Khatwa AI, none sent its numbers this week." : data.subscribed === 1 ? "{clients} on Khatwa AI, and it sent its numbers this week." : data.measured === 1 ? "{clients} on Khatwa AI, one sent its numbers this week." : "{clients} on Khatwa AI, {n} sent their numbers this week.", { clients: counted(data.subscribed, language, CLIENTS), n: numberWord(data.measured, language) }))}>
      <ReportBody query={query} filters={filters}>
        {(report) => isEmpty(report) ? (
          <ReportEmpty icon={SparkleIcon} title={report.client ? fill("{name} does not use Khatwa AI", { name: report.client.name }) : fill("No live client uses Khatwa AI")} text={fill(whyEmpty)} />
        ) : (
          <>
            <AiKpis report={report} compare={filters.compare} />
            <div className="grid grid-cols-1 gap-3.5 min-[1100px]:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]"><DaysCard report={report} /><ScoreCard report={report} /></div>
            <AiClientsCard report={report} />
            <div className="grid grid-cols-1 gap-3.5 min-[1100px]:grid-cols-2"><LeftCard report={report} /><CostCard report={report} /></div>
            {report.not_reported.length > 0 && <UnknownCard why={fill("The platforms do not report these yet. They come with “Students and learning”.")} questions={report.not_reported.map((name) => fill(UNKNOWN[name] ?? name))} />}
          </>
        )}
      </ReportBody>
    </ReportShell>
  );
}

function AiKpis({ report, compare }: { report: AiReport; compare: boolean }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const before = compare ? report.compared_with : null;
  const { students } = report;
  const totals = report.money.totals;
  const none = <span className="text-[16px] font-medium tracking-normal"><NotMeasured /></span>;
  // the change is of the clients that were live in both periods, not of all that the number counts; one client alone needs no such line
  const basis = (n: number | null | undefined) => (report.client || typeof n !== "number" ? null
    : <span className="block">{n === 1 ? fill("Compares the one client that was live in both periods") : fill("Compares {clients} that were live in both periods", { clients: counted(n, language, CLIENTS) })}</span>);
  const card = (label: string, one: AiReport["minutes"]) => (
    <KpiCard label={label} sub={!before || one.count === null ? null : one.change_bp === null || one.compared_clients === 0 ? fill("Nothing to compare with")
      : <><Change bp={one.change_bp} against={againstText(before, language, fill)} />{basis(one.compared_clients)}</>}>
      {one.count === null ? none : countText(one.count)}
    </KpiCard>
  );
  const margin = totals?.margin_bp ?? null;
  return (
    <div className="grid grid-cols-2 gap-3 min-[1000px]:grid-cols-4">
      {card(fill("Minutes used"), report.minutes)}
      {card(fill("Attempts · report"), report.attempts)}
      <KpiCard label={fill("Students who used it")} sub={students.count === null ? null : students.share_of_active_bp === null ? fill("In 30 days") : fill("{p} of the active ones at its clients, in 30 days", { p: percentOf(students.share_of_active_bp) })}>
        {students.count === null ? none : countText(students.count)}
      </KpiCard>
      <KpiCard label={fill("Our margin")} tone={margin !== null && margin < 0 ? "bad" : undefined}
        sub={margin === null ? whyText(report.money.why, fill) ?? fill("The table below says what is missing") : fill("{profit} of {revenue}", { profit: dollars(totals!.profit_micro!), revenue: dollars(totals!.revenue_micro!) })}>
        {margin === null ? none : <bdi dir="ltr" className="font-sans">{percentOf(margin)}</bdi>}
      </KpiCard>
    </div>
  );
}
const dollars = (micro: number) => `${micro < 0 ? "−" : ""}$${amountDigits(Math.abs(micro), 0)}`;
