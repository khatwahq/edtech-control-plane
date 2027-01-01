import type { ReactNode } from "react";

import { useClientOptions } from "@/features/finance/expenses/useExpenseData";
import { amountDigits } from "@/features/khatwa-ai/format";
import { useT } from "@/i18n";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { BigMoney, Change, KpiCard, NotMeasured } from "../kit/Figures";
import { LeftOut } from "../kit/LeftOut";
import { ReportBody } from "../kit/ReportFrame";
import { ReportShell } from "../kit/ReportShell";
import { NoClients } from "../kit/ReportStates";
import { type OverviewAi, type OverviewMoney, type OverviewReport, useGetOverviewReportQuery } from "../reportsApi";
import { useReportFilters } from "../useReportFilters";
import { againstText, counted, countText, DAYS, INVOICES, moneyText, platformSource } from "../words";
import { AttentionCard, WeekCard } from "./NowCards";
import { ClientsCard, DependenceCard, MoneyFlowCard, ProfitTrendCard, SourcesCard, StudentsCard } from "./TrendCards";

const PAIR = "grid grid-cols-1 gap-3.5 min-[1100px]:grid-cols-2";

/**
 * Reports, Overview (Screen 75): the eight numbers, what needs a person today, what changed this week, and where it is going. It repeats the
 * figures of the other reports, so a card agrees with the page behind it. What this person may not read is left out (docs/design/reports.md §6).
 */
export function ReportsOverviewPage() {
  const fill = useFilledBoardText();
  const { language } = useT();
  const filters = useReportFilters();
  const { clients } = useClientOptions();
  const query = useGetOverviewReportQuery(filters.params);
  const data = query.isError ? undefined : query.currentData;
  const chosen = data?.client && !clients.some((client) => client.id === data.client!.id) ? [data.client] : [];

  return (
    <ReportShell current="overview" filters={filters} clients={[...clients, ...chosen]} period={data?.period} before={data?.compared_with} partial={data && data.students.measured < data.students.clients}
      asked={data?.clients.count ? data.client : null} moneyCounts={data && !(data.money.hidden && data.khatwa_ai.hidden)}
      source={data && platformSource({ ...data.students, client: data.client }, language, fill)}>
      <ReportBody query={query} filters={filters}>
        {(report) => report.clients.count === 0 ? <NoClients client={report.client} text={fill("The first client that goes live shows here, with its money and its students.")} onAll={() => filters.setClient("")} /> : (
          <>
            {!report.money.hidden && <LeftOut lists={[report.money.collected.without_rate, report.money.owed.without_rate]} />}
            <OverviewKpis report={report} compare={filters.compare} />
            <div className={PAIR}><AttentionCard report={report} query={filters.query} /><WeekCard week={report.week} oneClient={report.client !== null} /></div>
            <div className={PAIR}>{!report.money.hidden && <MoneyFlowCard money={report.money} />}<StudentsCard students={report.students} />
              {!report.money.hidden && <SourcesCard money={report.money} />}{!report.money.hidden && !report.client && <DependenceCard money={report.money} />}
              {!report.money.hidden && report.money.profit && <ProfitTrendCard money={report.money} />}{!report.client && <ClientsCard clients={report.clients} />}</div>
          </>
        )}
      </ReportBody>
    </ReportShell>
  );
}

const SENT_TODAY: Parameters<typeof counted>[2] = {
  en: ["client sent a report today", "clients sent a report today"], ar: ["عميل واحد بعت تقرير النهارده", "عميلين بعتوا تقرير النهارده", "عملاء بعتوا تقرير النهارده", "عميل بعتوا تقرير النهارده"],
};

function OverviewKpis({ report, compare }: { report: OverviewReport; compare: boolean }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const { money, khatwa_ai: ai, clients, students } = report;
  const before = compare ? report.compared_with : null;
  const change = (bp: number | null, up?: "good" | "bad") => (!before ? null : bp === null ? fill("Nothing to compare with") : <Change bp={bp} up={up} against={againstText(before, language, fill)} />);
  return (
    <div className="grid grid-cols-2 gap-3 min-[1000px]:grid-cols-4 min-[1000px]:gap-y-[18px]">
      {!money.hidden && <MoneyKpis money={money} ai={ai.hidden ? null : ai} change={change} oneMonth={report.period.name === "this_month" || report.period.name === "last_month"} />}
      {!ai.hidden && <AiKpi ai={ai} />}
      {/* all of them: customers that are live now, no trial and none of our own. One that was asked for alone may be any */}
      <KpiCard label={fill(report.client ? "Client · section" : "Live clients")} sub={clients.reported_today === 0 ? fill("No client sent a report today") : counted(clients.reported_today, language, SENT_TODAY)}>{countText(clients.count)}</KpiCard>
      <KpiCard label={fill("Students, active in 30 days")}
        sub={students.active_30d === null ? fill("No report in the last 7 days") : <span className="inline-flex flex-wrap gap-x-2">{change(students.change.change_bp)}{students.students !== null && <span>{fill("of {n}", { n: countText(students.students) })}</span>}</span>}>
        {students.active_30d === null ? <Words><NotMeasured /></Words> : countText(students.active_30d)}
      </KpiCard>
    </div>
  );
}

/** Words where a number would stand. */
const Words = ({ children }: { children: ReactNode }) => <span className="text-[16px] font-medium tracking-normal text-t3">{children}</span>;

function MoneyKpis({ money, ai, change, oneMonth }: { money: OverviewMoney; ai: OverviewAi | null; change: (bp: number | null, up?: "good" | "bad") => ReactNode; oneMonth: boolean }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const { overdue, latest } = money.owed;
  const late = latest[0] ? counted(latest[0].days, language, DAYS) : "";
  const invoices = counted(overdue.invoices, language, INVOICES);
  // the support share is of a whole month: its payments may also be among the collected ones, so what has no rate is named here and never added to theirs
  const noRate = money.recurring.without_rate.map((one) => moneyText(one.amount_minor, language, one.currency)).join(" + ");
  const support = oneMonth && ai?.revenue_micro ? fill("Support share, and {amount} from Khatwa AI beside it", { amount: `$${amountDigits(ai.revenue_micro, 0)}` }) : fill("Support share");
  const company = <Words>{fill("Only for all clients together.")}</Words>;
  return (
    <>
      <KpiCard label={fill("Collected")} sub={change(money.collected.change_bp)}><BigMoney minor={money.collected.amount_minor} /></KpiCard>
      <KpiCard label={fill("Comes back every month")} sub={noRate ? `${support} · ${fill("without {amount}, which has no exchange rate", { amount: noRate })}` : support}>
        <BigMoney minor={money.recurring.amount_minor} />
      </KpiCard>
      <KpiCard label={fill("Late · report")} tone={overdue.invoices > 0 ? "bad" : undefined}
        sub={overdue.invoices === 0 ? fill("No invoice is late.") : <span className="text-bad">{overdue.invoices === 1 ? fill("{invoices}, {days} late", { invoices, days: late }) : fill("{invoices}, the oldest {days} late", { invoices, days: late })}</span>}>
        <BigMoney minor={overdue.amount_minor} />
      </KpiCard>
      <KpiCard label={fill("Expenses")} sub={money.expenses && change(money.expenses.change_bp, "bad")}>{money.expenses ? <BigMoney minor={money.expenses.amount_minor} /> : company}</KpiCard>
      <KpiCard label={fill("Net profit")} tone={money.profit && money.profit.amount_minor < 0 ? "bad" : undefined} sub={money.profit && change(money.profit.change_bp)}>{money.profit ? <BigMoney minor={money.profit.amount_minor} /> : company}</KpiCard>
    </>
  );
}

function AiKpi({ ai }: { ai: OverviewAi }) {
  const fill = useFilledBoardText();
  const known = ai.margin_bp !== null && ai.cost_micro !== null && ai.revenue_micro !== null;
  const sub = known ? fill("Cost {cost} of {revenue} revenue", { cost: `$${amountDigits(ai.cost_micro!, 0)}`, revenue: `$${amountDigits(ai.revenue_micro!, 0)}` })
    : ai.why === "ai_reviewer_off" ? fill("The panel is not connected to the AI service.") : ai.why ? fill("The AI service could not be reached.") : fill("No Khatwa AI money in this period");
  return (
    <KpiCard label={fill("Khatwa AI margin")} sub={<>{sub}{known && ai.incomplete.length > 0 && ` · ${fill("not complete")}`}</>}>
      {known ? <bdi dir="ltr" className="font-sans">{Math.round(ai.margin_bp! / 100)}%</bdi> : <Words><NotMeasured /></Words>}
    </KpiCard>
  );
}
