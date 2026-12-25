import { ArrowUpDown } from "lucide-react";
import { type ReactNode, useState } from "react";

import { PeriodSegments } from "@/components/ui/period-filter";
import { ExportBoardIcon } from "@/components/layout/boardIcons";
import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";
import { cairoToday, formatMonthIn, formatMonthLongIn, formatMonthNameIn } from "@/lib/datetime";
import type { PeriodParams } from "@/lib/period";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";
import { TrendingUp, TriangleAlert } from "lucide-react";

import { Amount, FinanceHeader, Mono, Soon } from "./bits";
import { HOME } from "./expenseMath";
import { SERVICES, type ProfitFigures, useGetProfitAndLossQuery } from "./expensesApi";
import { Bar, EmptyBlock, ErrorBanner, LoadingLine } from "./states";
import { useAutoRetry } from "./useExpenseData";
import { amountText, niceMax, paramsOf, percentText, serviceName } from "./helpers";


type Choice = "last6" | "this_year" | "last_year" | "custom" | "lifetime";
const CHOICES: Choice[] = ["last6", "this_year", "last_year", "custom", "lifetime"];
const LABEL: Record<Choice, string> = { last6: "Last 6 months", this_year: "This year", last_year: "Last year", custom: "Custom", lifetime: "Lifetime" };
const COLS = "grid grid-cols-[minmax(0,1.2fr)_repeat(3,minmax(0,1fr))_70px_repeat(4,minmax(0,1fr))] gap-x-3";
const COLS_UNTAGGED = "grid grid-cols-[minmax(0,1.2fr)_repeat(3,minmax(0,1fr))_70px_repeat(5,minmax(0,1fr))] gap-x-3";
const GREY = "bg-[color-mix(in_srgb,var(--color-t3)_58%,var(--color-surface))]";

const thousands = (minor: number) => (minor / 100 / 1000).toFixed(1);

function Kpi({ label, children, sub }: { label: string; children: ReactNode; sub: ReactNode }) {
  return (
    <div className="@container flex min-w-0 flex-col gap-[7px] rounded-xl border border-line px-[18px] py-4">
      <span className="text-[12.5px] font-medium text-t3">{label}</span>
      <span className="flex min-h-[34px] items-center text-[clamp(16px,10.5cqi,24px)] font-semibold tracking-[-0.03em] text-t1 [&_bdi]:font-sans">{children}</span>
      <span className="text-[12.5px] leading-[1.5] text-t3 [&_bdi]:font-sans">{sub}</span>
    </div>
  );
}

function Legend() {
  const tx = useBoardText();
  return (
    <span className="inline-flex gap-4">
      <span className="inline-flex items-center gap-[7px] text-[12.5px] text-t2"><span className="size-2.5 rounded-[3px] bg-primary" />{tx("Revenue")}</span>
      <span className="inline-flex items-center gap-[7px] text-[12.5px] text-t2"><span className={cn("size-2.5 rounded-[3px]", GREY)} />{tx("Expenses")}</span>
    </span>
  );
}

/** Grouped bars per month, in thousands of pounds, drawn as the board does (no chart library: gridlines, bars, values). */
function Bars({ months, revenue, expenses, height, small }: { months: string[]; revenue: number[]; expenses: number[]; height: number; small?: boolean }) {
  const { language } = useT();
  const highest = Math.max(...revenue.map((v) => v / 100000), ...expenses.map((v) => v / 100000), 0);
  const top = niceMax(highest || 1);
  const ticks = highest ? [0, top / 2, top] : [0];
  // each month's name stands under its own bars: both rows have the same equal columns, and a month in a narrow one is a number
  const many = months.length > 6;
  const gap = small ? "gap-3" : many ? "gap-1.5 @min-[800px]:gap-4" : "gap-3 @min-[520px]:gap-10";
  const short = language !== "ar" && !many; // "Jul" fits under the bars at every width, "يوليو" does not
  const names = short ? "" : small ? "hidden" : many ? "hidden @min-[800px]:inline" : "hidden @min-[520px]:inline";
  const numbers = short ? "hidden" : small ? "" : many ? "@min-[800px]:hidden" : "@min-[520px]:hidden";
  const values = small || months.length > 12 ? "hidden" : many ? "hidden @min-[800px]:block" : "hidden @min-[520px]:block";
  return (
    <div className={cn("@container", !small && "pt-3.5")}>
      <div className="flex gap-2.5">
        <div className="relative flex-none" style={{ width: 26, height }}>
          {ticks.map((tick) => (
            <div key={tick} className="absolute inset-x-0 flex h-0 items-center justify-end" style={{ bottom: `${(tick / top) * 100}%` }}>
              <Mono className="text-[11px] text-t3">{Number.isInteger(tick) ? tick : tick.toFixed(1)}</Mono>
            </div>
          ))}
        </div>
        <div className="flex min-w-0 flex-1 flex-col gap-2">
          <div className="relative" style={{ height }}>
            {ticks.map((tick) => <div key={tick} className="absolute inset-x-0 h-px bg-line" style={{ bottom: `${(tick / top) * 100}%` }} />)}
            <div className={cn("absolute inset-0 flex items-end", gap)}>
              {months.map((month, index) => (
                <div key={month} className={cn("flex h-full min-w-0 flex-1 items-end", small || !many ? "gap-1" : "gap-0.5")}>
                  <Column value={revenue[index] ?? 0} top={top} className="bg-primary" label={values} />
                  <Column value={expenses[index] ?? 0} top={top} className={GREY} label={values} />
                </div>
              ))}
            </div>
          </div>
          <div className={cn("flex", gap)}>
            {months.map((month) => <span key={month} className={cn("min-w-0 flex-1 text-center text-t3", small ? "text-[11px]" : "text-[12.5px]")}>
              <span className={names}>{formatMonthNameIn(month, language)}</span><span className={numbers}>{Number(month.slice(5, 7))}</span>
            </span>)}
          </div>
        </div>
      </div>
    </div>
  );
}

function Column({ value, top, className, label }: { value: number; top: number; className: string; label: string }) {
  return (
    <div className={cn("relative flex-1 rounded-t-[3px]", className)} style={{ height: `${Math.max(0, (value / 100000 / top) * 100)}%` }}>
      <span className={cn("absolute -inset-x-3.5 bottom-full pb-1 text-center", label)}><Mono className="text-[11px] text-t2">{thousands(value)}</Mono></span>
    </div>
  );
}

/**
 * Finance, Profit and loss: the money in against the money out per month and per service, in pounds. Every figure is the
 * API's (it wants the revenue and the expense permissions together); nothing is added up here. What the board has no place
 * for is still said: money received with no service, and money left out for want of a rate.
 */
export function ProfitLossPage() {
  const tx = useBoardText();
  const { language } = useT();
  const [choice, setChoice] = useState<Choice>("last6");
  const [custom, setCustom] = useState({ from: "", to: "" });
  const [applied, setApplied] = useState<PeriodParams>(() => paramsOf("last6", { from: "", to: "" })!);
  const monthNow = cairoToday().slice(0, 7);

  const report = useGetProfitAndLossQuery(applied);
  useAutoRetry(report.isError, () => void report.refetch());

  const data = report.currentData?.converted;
  const months = data?.by_month ?? [];
  const names = months.map((row) => row.month);
  const total = data?.total;
  const untagged = Boolean(total?.untagged_revenue_minor) || months.some((row) => row.untagged_revenue_minor !== 0);
  const left = data ? [...data.revenue_rows.totals_without_rate.map((row) => ({ ...row, side: "Revenue" })), ...data.expense_rows.totals_without_rate.map((row) => ({ ...row, side: "Expenses" }))] : [];
  const noData = Boolean(data) && left.length === 0 && months.every((row) => !row.revenue_minor && !row.expenses_minor);
  const nowRow = months.find((row) => row.month === monthNow);
  const first = names[0];
  const last = names.at(-1);
  const range = first && last ? `${tx("{a} to {b}").replace("{a}", first.slice(0, 4) === last.slice(0, 4) ? formatMonthNameIn(first, language) : formatMonthIn(first, language)).replace("{b}", formatMonthIn(last, language))}.${last === monthNow ? ` ${tx("{month} is not finished yet.").replace("{month}", formatMonthLongIn(last, language))}` : ""}` : "";
  const percent = (bps: number | null) => (bps === null ? "—" : percentText(Math.round(bps / 100), language));
  const cols = untagged ? COLS_UNTAGGED : COLS;
  const heads = ["Revenue", "Expenses", "Profit", "Margin", "LMS", "Khatwa AI", "VStream", ...(untagged ? ["No service"] : []), "Shared costs"];
  const cells = (row: ProfitFigures, strong?: boolean) => (
    <>
      <Num value={row.revenue_minor} strong={strong} /><Num value={row.expenses_minor} strong={strong} /><Num value={row.profit_minor} strong tone={row.profit_minor < 0 ? "bad" : undefined} />
      <span className="text-end text-t3"><Mono>{percent(row.margin_bps)}</Mono></span>
      {SERVICES.map((service) => <Num key={service} value={row.services[service].profit_minor} tone={row.services[service].profit_minor < 0 ? "bad" : undefined} />)}
      {untagged && <Num value={row.untagged_revenue_minor} tone={row.untagged_revenue_minor < 0 ? "bad" : undefined} />}
      <Num value={-row.shared_expenses_minor} />
    </>
  );

  function select(next: string) {
    setChoice(next as Choice);
    const params = paramsOf(next as Choice, custom);
    if (params) setApplied(params);
  }

  return (
    <div className="flex flex-col gap-6 [line-height:normal]">
      <FinanceHeader current="profit" crumbs={[{ label: tx("Profit and loss") }]} title={tx("Profit and loss")}
        actions={<Soon><Button variant="secondary" disabled><ExportBoardIcon aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Export")}</Button></Soon>} />
      <div className="flex flex-wrap items-center gap-3">
        <PeriodSegments value={choice} custom={custom} options={CHOICES.map((value) => ({ value, label: tx(LABEL[value]) }))}
          onSelect={select} onCustom={(from, to) => { setCustom({ from, to }); setChoice("custom"); const params = paramsOf("custom", { from, to }); if (params) setApplied(params); }}/>
        <span className="ms-auto text-[12.5px] text-t3">{range}</span>
      </div>

      {report.isError && <ErrorBanner title={tx("We could not load profit and loss")} since={null} retrying onRetry={() => void report.refetch()} />}
      {!report.isError && !data ? (
        <div className="flex flex-col gap-4"><LoadingLine>{tx("Loading profit and loss…")}</LoadingLine>
          <div className="grid grid-cols-1 gap-4 min-[520px]:grid-cols-2 min-[1180px]:grid-cols-4" aria-hidden="true">{[0, 1, 2, 3].map((i) => <div key={i} className="flex flex-col gap-[7px] rounded-xl border border-line px-[18px] py-4"><Bar className="h-2.5 w-[70%]" /><Bar className="h-5 w-[90%]" /><Bar className="h-2.5 w-1/2" /></div>)}</div></div>
      ) : !data || !total ? null : noData ? (
        <EmptyBlock icon={TrendingUp} title={tx("Not enough to compare yet")} text={tx("This page needs one payment from a client or one expense. After that it fills in by itself.")} />
      ) : (
        <>
          {left.length > 0 && (
            <div role="status" className="flex items-start gap-2.5 rounded-[10px] bg-warn-tint px-3.5 py-3 text-[12.5px] leading-[1.65] text-warn-text ar:text-[13px]">
              <TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 shrink-0" />
              <span>{tx("Not counted here, because there is no exchange rate:")} {left.map((row) => `${tx(row.side)} ${formatMonthIn(row.month, language)}: ${amountText(row.amount_minor, row.currency, language)}`).join(" · ")}</span>
            </div>
          )}
          <div className="grid grid-cols-1 gap-4 min-[520px]:grid-cols-2 min-[1180px]:grid-cols-4">
            <Kpi label={tx("Revenue")} sub={tx("Money received, minus refunds")}><Amount minor={total.revenue_minor} currency={HOME} /></Kpi>
            <Kpi label={tx("Expenses")} sub={tx("Reversed expenses not counted")}><Amount minor={total.expenses_minor} currency={HOME} /></Kpi>
            <Kpi label={tx("Profit")} sub={total.margin_bps === null ? "—" : tx("{p}% of revenue").replace("{p}%", percent(total.margin_bps))}><Amount minor={total.profit_minor} currency={HOME} /></Kpi>
            <Kpi label={tx("{month} so far").replace("{month}", formatMonthLongIn(monthNow, language))}
              sub={!nowRow ? "—" : language === "ar"
                ? <>{tx("in,")} <Amount minor={nowRow.revenue_minor} currency={HOME} className="text-[12.5px]" />، {tx("out")} <Amount minor={nowRow.expenses_minor} currency={HOME} className="text-[12.5px]" /></>
                : <><Amount minor={nowRow.revenue_minor} currency={HOME} className="text-[12.5px]" /> {tx("in,")} <Amount minor={nowRow.expenses_minor} currency={HOME} className="text-[12.5px]" /> {tx("out")}</>}>
              {nowRow ? <Amount minor={nowRow.profit_minor} currency={HOME} /> : <span className="text-t3">—</span>}
            </Kpi>
          </div>

          <section className="flex min-w-0 overflow-x-auto flex-col gap-3.5 rounded-xl border border-line p-[18px]">
            <div className="flex flex-wrap items-center gap-2.5"><h2 className="m-0 text-[14px] font-semibold text-t1">{tx("Revenue and expenses per month, in thousands of pounds")}</h2><span className="ms-auto"><Legend /></span></div>
            <Bars months={names} revenue={months.map((row) => row.revenue_minor)} expenses={months.map((row) => row.expenses_minor)} height={220} />
          </section>

          <div className="flex flex-col gap-6">
            <div className="flex flex-wrap items-baseline gap-3"><h2 className="m-0 text-[15px] ar:text-[16px] font-semibold text-t1">{tx("By service")}</h2><span className="text-[12.5px] text-t3">{tx("In thousands of pounds. Each chart has its own scale.")}</span><span className="ms-auto"><Legend /></span></div>
            <div className="grid grid-cols-1 gap-4 min-[900px]:grid-cols-3">
              {SERVICES.map((service) => {
                const sum = total.services[service];
                const uncosted = report.currentData?.notes.some((note) => note.code === "no_expenses_recorded" && note.service === service);
                return (
                  <section key={service} className="flex min-w-0 overflow-x-auto flex-col gap-3.5 rounded-xl border border-line p-[18px]">
                    <h3 className="m-0 text-[14px] font-semibold text-t1">{serviceName(service, tx)}</h3>
                    <Bars small months={names} revenue={months.map((row) => row.services[service].revenue_minor)} expenses={months.map((row) => row.services[service].expenses_minor)} height={110} />
                    <div className="flex items-center border-t border-line pt-3.5">
                      <span className="text-[12.5px] text-t3">{tx(sum.profit_minor < 0 ? "Loss" : "Profit")}</span>
                      <span className="ms-auto"><Amount minor={Math.abs(sum.profit_minor)} currency={HOME} className={cn("text-[13.5px] font-semibold", sum.profit_minor < 0 ? "text-bad" : "text-t1")} /></span>
                    </div>
                    {uncosted && <p className="m-0 text-[12.5px] leading-[1.6] text-warn-text">{tx("No costs are recorded for it in this period, so the profit looks higher than it is.")}</p>}
                  </section>
                );
              })}
            </div>
          </div>

          <div className="rounded-xl border border-line px-1.5 pt-1.5"><div className="overflow-x-auto"><div className="min-w-[900px]">
            <div role="row" className={cn(cols, "border-b border-line px-3.5 py-2.5 text-[12px] font-medium text-t3")}>
              <span className="flex items-center gap-1 font-semibold text-t2">{tx("Month")}<ArrowUpDown aria-hidden="true" strokeWidth={1.75} className="size-3" /></span>
              {heads.map((name) => <span key={name} className="text-end">{tx(name)}</span>)}
            </div>
            <div className="flex flex-col gap-0.5 pt-1">
              {[...months].reverse().map((row) => (
                <div key={row.month} role="row" className={cn(cols, "h-[46px] items-center rounded-[10px] px-3.5 text-[12.5px]")}>
                <span className="flex items-center gap-2 text-[13.5px] font-medium text-t1">{formatMonthIn(row.month, language)}{!row.complete && <span className="inline-flex h-5 items-center whitespace-nowrap rounded-sm border border-blue-tint-edge bg-blue-tint px-[7px] text-[11.5px] font-medium text-primary-text">{tx("So far")}</span>}</span>
                  {cells(row)}
                </div>
              ))}
              <div role="row" className={cn(cols, "h-[46px] items-center rounded-[10px] bg-soft px-3.5 text-[12.5px] font-semibold text-t1")}>
                <span>{tx("Total")}</span>{cells(total, true)}
              </div>
            </div>
          </div></div>
            <p className="m-0 border-t border-line px-3.5 py-3 text-[12.5px] leading-[1.6] text-t3">{tx("In pounds. The LMS, Khatwa AI and VStream columns show each service's profit. Shared costs are expenses with no service.")} {tx("Revenue is counted when the money arrives, so it differs from the Revenue page, which counts invoices when they are issued. Khatwa AI's costs are only the ones recorded as expenses: the server and model costs under Khatwa AI, Money are not in its profit.")}{untagged && ` ${tx("“No service” is money received with no service named on it: the columns add up to the profit only with it.")}`}</p>
          </div>
        </>
      )}
    </div>
  );
}

/** A whole-pound figure of a table cell: "38,500", "−2,700" (a real minus). */
function Num({ value, strong, tone }: { value: number; strong?: boolean; tone?: "bad" }) {
  const digits = amountText(Math.abs(value), HOME, "en").replace(/^EGP /, "");
  return <span className="text-end"><Mono className={cn("text-[12.5px]", strong ? "font-semibold text-t1" : "text-t2", tone === "bad" && "text-bad")}>{value < 0 ? `−${digits}` : digits}</Mono></span>;
}
