import { FileSearch } from "lucide-react";
import { useState } from "react";

import { ReportsIcon } from "@/components/layout/boardIcons";
import { Button } from "@/components/ui/button";
import { ErrorBanner } from "@/features/finance/expenses/states";
import { useAutoRetry, useClientOptions } from "@/features/finance/expenses/useExpenseData";
import { useT } from "@/i18n";
import { cairoDayOf, cairoToday, formatDayIn, formatDayShortIn, formatExactIn } from "@/lib/datetime";
import type { ApiError } from "@/lib/api/errors";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { ReportExport } from "../kit/ReportExport";
import { ReportShell } from "../kit/ReportShell";
import { ReportEmpty, ReportSkeleton } from "../kit/ReportStates";
import { ReportTable } from "../kit/ReportTable";
import { ABOUT_LEADS, tabOf } from "../paths";
import { type LibraryReport, useGetReportLibraryQuery } from "../reportsApi";
import { useReportFilters } from "../useReportFilters";
import { counted, DAYS, whyNot } from "../words";

/** The question each report answers, in the panel's words (the API gives its name only). */
const ANSWERS: Record<string, string> = {
  overview: "How is the company doing today?",
  money: "How much came in, and what are we still owed?",
  profit: "Did we make money in each month?",
  client_value: "Who paid us the most?",
  client_health: "Who may leave us?",
  learning: "Where do students stop, and when do they study?",
  khatwa_ai: "Does the service make us money?",
  sales: "Where do leads drop out, and which source is worth it?",
  crm_activity: "Who follows up, and how fast do they answer?",
  operations: "Is the platform stable?",
};

/** When a report was last downloaded, by anybody: "Today", "2 days ago", then the day. */
function LastExported({ at }: { at: string | null }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  if (!at) return <span className="text-[12.5px] text-t3">{fill("Never · report")}</span>;
  const [day, today] = [cairoDayOf(at), cairoToday()];
  const ago = Math.round((Date.parse(today) - Date.parse(day)) / 86_400_000);
  const text = ago <= 0 ? fill("Today · report") : ago === 1 ? fill("Yesterday") : ago < 7 ? fill("{days} ago", { days: counted(ago, language, DAYS) })
    : day.slice(0, 4) === today.slice(0, 4) ? formatDayShortIn(day, language) : formatDayIn(day, language);
  return <time dateTime={at} title={formatExactIn(at, language)} className="text-[12.5px] text-t3">{text}</time>;
}

/**
 * Reports, All reports (Screen 82): every report this reader's pages show, the question it answers, when it was last exported, and its Excel
 * file of the days and the client chosen above. The server lists them, makes the files and says who may (docs/design/reports.md §9).
 */
export function LibraryPage() {
  const fill = useFilledBoardText();
  const { language } = useT();
  const filters = useReportFilters();
  const { clients } = useClientOptions();
  const library = useGetReportLibraryQuery();
  const [search, setSearch] = useState("");
  const status = Number((library.error as Partial<ApiError> | undefined)?.status);
  const failed = library.isError && !library.data;
  const refused = failed && status >= 400 && status < 500 && status !== 429;
  useAutoRetry(failed && !refused, () => void library.refetch());

  const all = library.data?.results ?? [];
  const pageOf = (row: LibraryReport) => { const tab = tabOf(row.page); return tab ? fill(tab.label) : row.page; };
  const wanted = search.trim().toLocaleLowerCase();
  const rows = all.filter((row) => [row.name.en, row.name.ar, fill(ANSWERS[row.report] ?? ""), pageOf(row)].some((text) => text.toLocaleLowerCase().includes(wanted)));
  const foot = [
    all.some((row) => row.ready) && !all.some((row) => row.can_export) ? fill("Your role cannot export reports.") : "",
    filters.client && all.some((row) => ABOUT_LEADS.includes(row.page)) ? fill("The CRM reports are about leads, so the chosen client does not change their files.") : "",
  ].filter(Boolean).join(" ");

  const find = (
    <label className="ms-auto flex h-8 w-[220px] items-center rounded-md border border-line-panel bg-surface px-2.5 focus-within:border-primary focus-within:shadow-field-focus max-sm:w-full">
      <input type="search" aria-label={fill("Search the reports")} placeholder={fill("Search the reports")} value={search} maxLength={100} onChange={(event) => setSearch(event.target.value)}
        className="h-full min-w-0 flex-1 border-0 bg-transparent p-0 leading-[1.7] text-[13.5px] text-t1 outline-none placeholder:overflow-visible placeholder:text-t3 [&::-webkit-search-cancel-button]:hidden" />
    </label>
  );

  return (
    <ReportShell current="library" filters={filters} clients={clients} sentence="">
      {failed ? <ErrorBanner title={fill("We could not load the list of reports")} since={null} retrying={!refused} onRetry={() => void library.refetch()} />
        : !library.data ? <ReportSkeleton text={fill("Getting the reports…")} />
          : all.length === 0 ? <ReportEmpty icon={ReportsIcon} title={fill("No report opens for your role")} text={fill("A report shows here when your role can open its page.")} /> : (
            <section aria-label={fill("Report library")} className="flex min-w-0 flex-col gap-3 rounded-xl border border-line p-4">
              <div className="flex flex-wrap items-center gap-2.5">
                <div className="flex min-w-0 flex-col gap-0.5">
                  <h2 className="m-0 text-[14.5px] font-semibold text-t1">{fill("Report library")}</h2>
                  <p className="m-0 text-[12.5px] leading-[1.65] text-t3">{fill("An export follows the days and the client you chose. It never holds a student's name.")}</p>
                </div>
                {find}
              </div>
              {rows.length === 0 ? (
                <ReportEmpty icon={FileSearch} title={fill("No report has these words")} text={fill("Try another word, or see them all.")}>
                  <Button size="compact" className="h-7 px-3" onClick={() => setSearch("")}>{fill("Show all the reports")}</Button>
                </ReportEmpty>
              ) : (
                <ReportTable label={fill("Report library")} tall min={820} cols="1.3fr 1.8fr 1fr .8fr 1fr"
                  columns={["Report · report", "Answers · report", "Page · report", "Last exported", "Export"].map((head) => ({ key: head, head: fill(head) }))}
                  rows={rows.map((row) => ({ key: row.report, cells: [
                    <span key="name" className="text-[13.5px] font-semibold text-t1">{row.name[language]}</span>,
                    ANSWERS[row.report] ? fill(ANSWERS[row.report]!) : "—",
                    <span key="page" className="inline-flex h-5 items-center whitespace-nowrap rounded-[5px] border border-line-panel bg-soft px-[7px] text-[12px] font-medium text-t2">{pageOf(row)}</span>,
                    <LastExported key="last" at={row.last_exported_at} />,
                    <span key="export" className="flex flex-col items-start gap-1 py-1">
                      <ReportExport small report={row.report} name={row.name[language]} params={ABOUT_LEADS.includes(row.page) ? { ...filters.params, client: undefined } : filters.params} />
                      {!row.ready && <span className="text-[12px] leading-[1.5] text-t3">{fill(whyNot(row)!)}</span>}
                    </span>,
                  ] }))} />
              )}
              {foot && <p className="m-0 text-[12.5px] leading-[1.65] text-t3">{foot}</p>}
            </section>
          )}
    </ReportShell>
  );
}
