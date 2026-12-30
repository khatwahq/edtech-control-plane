import { TriangleAlert } from "lucide-react";

import { ReportsIcon } from "@/components/layout/boardIcons";
import { Button } from "@/components/ui/button";
import { useClientOptions } from "@/features/finance/expenses/useExpenseData";
import { useT } from "@/i18n";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { BigMoney, Change, KpiCard, NotMeasured } from "../kit/Figures";
import { ReportBody } from "../kit/ReportFrame";
import { ReportShell } from "../kit/ReportShell";
import { ReportEmpty } from "../kit/ReportStates";
import { type ComparedAmount, type MoneyReport, useGetMoneyReportQuery } from "../reportsApi";
import { type ReportFilters, useReportFilters } from "../useReportFilters";
import { againstText, CLIENTS, counted, leftOut, moneyText, STUDENTS } from "../words";
import { AgesCard, BilledCard, KindsCard } from "./IncomeCards";
import { ByClientCard, ForecastCard, MarginCard, PayDaysCard } from "./ClientCards";
import { CategoriesCard, ProfitCard } from "./ProfitCards";

/** Nothing was billed, paid, spent or owed in anything the page shows. */
function isEmpty(report: MoneyReport): boolean {
  const spent = report.profit.by_month?.some((row) => row.expenses_minor !== 0) ?? false;
  return !spent && report.by_client.length === 0 && report.owed.amount_minor === 0
    && report.by_month.every((row) => row.invoiced.amount_minor === 0 && row.collected.amount_minor === 0)
    && leftOut([report.collected.without_rate, report.invoiced.without_rate, report.owed.without_rate]).length === 0;
}

/**
 * Reports, Money (Screen 76): what came in, what was billed, what is owed and what each client leaves, in pounds. One request; every figure
 * is the server's (docs/design/reports.md §2), and what it does not know is said in words, never shown as a zero.
 */
export function MoneyReportPage() {
  const fill = useFilledBoardText();
  const { language } = useT();
  const filters = useReportFilters();
  const { clients } = useClientOptions();
  const report = useGetMoneyReportQuery(filters.params);
  const data = report.isError ? undefined : report.currentData;
  const chosen = data?.client && !clients.some((client) => client.id === data.client!.id) ? [data.client] : [];
  const left = data ? leftOut([data.collected.without_rate, data.invoiced.without_rate, data.owed.without_rate]) : [];

  return (
    <ReportShell current="money" filters={filters} clients={[...clients, ...chosen]} period={data?.period} before={data?.compared_with} asked={data?.client} moneyCounts
      source={data && (data.client ? fill("From the panel's own records: {name} only.", { name: data.client.name })
        : fill("From the panel's own records: the money of every client."))}>
      <ReportBody query={report} filters={filters}>
        {(data) => isEmpty(data) ? (
            <ReportEmpty icon={ReportsIcon} title={fill("Nothing in this period")} text={fill("No payments and no invoices between these days. Try a longer period.")}>
              {filters.period !== "this_year" && <Button size="compact" className="h-7 px-3" onClick={() => filters.setPeriod("this_year")}>{fill("Show this year")}</Button>}
            </ReportEmpty>
          ) : (
            <>
              {left.length > 0 && (
                <div role="status" className="flex items-start gap-2.5 rounded-lg bg-warn-tint px-3.5 py-3 text-meta leading-[1.65] text-warn-text">
                  <TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 shrink-0" />
                  <span>{fill("Not counted here, because there is no exchange rate:")} {left.map((one) => moneyText(one.amount_minor, language, one.currency)).join(" · ")}</span>
                </div>
              )}
              <MoneyKpis report={data} filters={filters} />
              <div className="grid grid-cols-1 gap-3.5 min-[1100px]:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]"><BilledCard report={data} /><AgesCard report={data} /></div>
              <div className="grid grid-cols-1 gap-3.5 min-[1100px]:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]"><ProfitCard report={data} /><CategoriesCard report={data} /></div>
              <div className="grid grid-cols-1 gap-3.5 min-[1100px]:grid-cols-2"><KindsCard report={data} /><ForecastCard /></div>
              <div className="grid grid-cols-1 gap-3.5 min-[1100px]:grid-cols-2"><PayDaysCard report={data} /><MarginCard report={data} /></div>
              <ByClientCard report={data} />
            </>
          )}
      </ReportBody>
    </ReportShell>
  );
}

function MoneyKpis({ report, filters }: { report: MoneyReport; filters: ReportFilters }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const before = filters.compare ? report.compared_with : null;
  const change = (card: ComparedAmount) => {
    if (!before) return null;
    const against = againstText(before, language, fill);
    return card.change_bp === null ? fill("Nothing to compare with") : <Change bp={card.change_bp} against={against} />;
  };
  const { overdue } = report.owed;
  const student = report.per_student;
  // the money of the clients whose students are known, not all that was collected
  const perStudent = { students: counted(student.students ?? 0, language, STUDENTS), clients: counted(student.measured, language, CLIENTS) };
  return (
    <div className="grid grid-cols-2 gap-3 min-[1000px]:grid-cols-4">
      <KpiCard label={fill("Collected")} sub={change(report.collected)}><BigMoney minor={report.collected.amount_minor} /></KpiCard>
      <KpiCard label={fill("Invoiced")} sub={change(report.invoiced)}><BigMoney minor={report.invoiced.amount_minor} /></KpiCard>
      <KpiCard label={fill("Not collected yet")}
        sub={overdue.invoices > 0 ? <span className="text-bad">{fill("{amount} of it is late", { amount: moneyText(overdue.amount_minor, language) })}</span> : fill("None of it is late")}>
        <BigMoney minor={report.owed.amount_minor} />
      </KpiCard>
      <KpiCard label={fill("Collected per student")}
        sub={student.amount_minor === null ? fill(student.measured > 0 && student.students === 0 ? "No students yet · report" : "No client sent its student numbers") : typeof student.collected_minor === "number" ? fill("{amount} from {clients} ÷ {students}", { ...perStudent, amount: moneyText(student.collected_minor, language) })
          : fill("Collected ÷ {students} ({clients})", perStudent)}>
        {student.amount_minor === null ? <span className="text-[16px] tracking-normal"><NotMeasured /></span> : <BigMoney minor={student.amount_minor} />}
      </KpiCard>
    </div>
  );
}
