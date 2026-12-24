import { ArrowUpDown } from "lucide-react";
import { type ReactNode, useMemo, useState } from "react";

import { PeriodSegments } from "@/components/ui/period-filter";
import { ExportBoardIcon } from "@/components/layout/boardIcons";
import { Button } from "@/components/ui/button";
import { revenueReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useGetRevenueQuery } from "@/features/finance/financeApi";
import { useT } from "@/i18n";
import { cairoToday, formatMonthIn, formatMonthLongIn, formatMonthNameIn } from "@/lib/datetime";
import type { PeriodParams } from "@/lib/period";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";
import { TrendingUp } from "lucide-react";

import { Amount, FinanceHeader, Mono, Soon } from "./bits";
import { HOME, converted, counts } from "./expenseMath";
import { useGetExpensesQuery } from "./expensesApi";
import { SERVICES, type Expense, type Service } from "./expensesApi";
import { Bar, EmptyBlock, LoadingLine } from "./states";
import { useAutoRetry, useExpenseAccess } from "./useExpenseData";
import { amountText, serviceName, paramsOf, niceMax } from "./helpers";


type Choice = "last6" | "this_year" | "last_year" | "custom" | "lifetime";
const CHOICES: Choice[] = ["last6", "this_year", "last_year", "custom", "lifetime"];
const LABEL: Record<Choice, string> = { last6: "Last 6 months", this_year: "This year", last_year: "Last year", custom: "Custom", lifetime: "Lifetime" };
const COLS = "grid grid-cols-[minmax(0,1.2fr)_repeat(3,minmax(0,1fr))_70px_repeat(4,minmax(0,1fr))] gap-x-3";
const GREY = "bg-[color-mix(in_srgb,var(--color-t3)_58%,var(--color-surface))]";




const thousands = (minor: number) => (minor / 100 / 1000).toFixed(1);

function Kpi({ label, children, sub }: { label: string; children: ReactNode; sub: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col items-start gap-[7px] rounded-xl border border-line px-[18px] py-4">
      <span className="text-[12.5px] font-medium text-t3">{label}</span>
      <span className="flex min-h-[34px] items-center text-[24px] font-semibold tracking-[-0.03em] text-t1 [&_bdi]:font-sans">{children}</span>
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
function Bars({ months, revenue, expenses, height, small, showRevenue = true }: { months: string[]; revenue: (number | null)[]; expenses: number[]; height: number; small?: boolean; showRevenue?: boolean }) {
  const { language } = useT();
  const top = niceMax(Math.max(...revenue.map((v) => (v ?? 0) / 100000), ...expenses.map((v) => v / 100000), 0.001));
  const ticks = [0, top / 2, top];
  return (
    <div className={small ? undefined : "pt-3.5"}>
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
            <div className={cn("absolute inset-0 flex items-end", small ? "gap-3" : "gap-10")}>
              {months.map((month, index) => (
                <div key={month} className="flex h-full flex-1 items-end gap-1">
                  {showRevenue && <Column value={revenue[index] ?? 0} top={top} className="bg-primary" label={!small} />}
                  <Column value={expenses[index] ?? 0} top={top} className={GREY} label={!small} />
                </div>
              ))}
            </div>
          </div>
          <div className={cn("flex", small ? "gap-3" : "gap-10")}>
            {months.map((month) => <span key={month} className={cn("flex-1 text-center text-t3", small ? "text-[11px]" : "text-[12.5px]")}>{small && language === "ar" ? String(Number(month.slice(5, 7))) : formatMonthNameIn(month, language)}</span>)}
          </div>
        </div>
      </div>
    </div>
  );
}

function Column({ value, top, className, label }: { value: number; top: number; className: string; label: boolean }) {
  return (
    <div className={cn("relative flex-1 rounded-t-[3px]", className)} style={{ height: `${Math.max(0, (value / 100000 / top) * 100)}%` }}>
      {label && <span className="absolute -inset-x-3.5 bottom-full pb-1 text-center"><Mono className="text-[11px] text-t2">{thousands(value)}</Mono></span>}
    </div>
  );
}

/**
 * Finance, Profit and loss: the money in (revenue) against the money out (expenses) per month. Revenue is what the revenue
 * dashboard reports in pounds (finance.revenue with clients.business_metrics); expenses are the ledger through the rate
 * typed on each (finance.expenses.view). A service's own profit needs revenue per service, which no endpoint gives yet.
 */
export function ProfitLossPage() {
  const tx = useBoardText();
  const { language } = useT();
  const me = useMe();
  const access = useExpenseAccess();
  const revenueAllowed = revenueReaders.every((key) => hasPermission(me, key));
  const [choice, setChoice] = useState<Choice>("last6");
  const [custom, setCustom] = useState({ from: "", to: "" });
  const [applied, setApplied] = useState<PeriodParams>(() => paramsOf("last6", { from: "", to: "" })!);
  const today = cairoToday();
  const monthNow = today.slice(0, 7);

  const revenue = useGetRevenueQuery(applied, { skip: !revenueAllowed });
  const ledger = useGetExpensesQuery(applied, { skip: !access.reads });
  useAutoRetry(revenue.isError || ledger.isError, () => { void revenue.refetch(); void ledger.refetch(); });

  const model = useMemo(() => {
    const rows: Expense[] = (ledger.currentData?.results ?? []).filter((row) => row.kind === "expense" && counts(row));
    const perMonth = new Map<string, { total: number; shared: number; services: Record<Service, number>; unknown: boolean }>();
    for (const row of rows) {
      const month = row.spent_on.slice(0, 7);
      const entry = perMonth.get(month) ?? { total: 0, shared: 0, services: { lms: 0, khatwa_ai: 0, vstream: 0 }, unknown: false };
      const value = converted(row);
      if (value === null) entry.unknown = true;
      else {
        entry.total += value;
        // shared = what no service carries (the whole company's, or a client's without a service): the columns add up to the total
        let carried = 0;
        for (const line of row.allocations) {
          if (!line.service) continue;
          const part = converted({ ...row, amount_minor: line.amount_minor }) ?? 0;
          entry.services[line.service] += part;
          carried += part;
        }
        entry.shared += value - carried;
      }
      perMonth.set(month, entry);
    }
    const revenueByMonth = new Map<string, number>();
    for (const row of revenue.currentData?.fleet.revenue ?? []) revenueByMonth.set(row.month.slice(0, 7), row.amounts.find((a) => a.currency === HOME)?.amount_minor ?? 0);
    const months = (revenueAllowed && revenue.currentData ? revenue.currentData.months.map((m) => m.slice(0, 7)) : [...perMonth.keys()].sort());
    const complete = [...new Set([...months, ...perMonth.keys()])].sort().filter((m) => months.includes(m) || perMonth.has(m));
    const series = complete.map((month) => {
      const spent = perMonth.get(month);
      const money = revenueByMonth.get(month) ?? null;
      return { month, revenue: money, expenses: spent?.total ?? 0, shared: spent?.shared ?? 0, services: spent?.services ?? { lms: 0, khatwa_ai: 0, vstream: 0 }, partial: spent?.unknown ?? false };
    });
    const sum = (pick: (s: (typeof series)[number]) => number | null) => series.reduce((total, s) => total + (pick(s) ?? 0), 0);
    return { series, revenue: revenueAllowed ? sum((s) => s.revenue) : null, expenses: sum((s) => s.expenses), reversed: (ledger.currentData?.results ?? []).filter((row) => row.kind === "expense" && row.reversed_by).length };
  }, [ledger.currentData, revenue.currentData, revenueAllowed]);

  const loading = (access.reads && ledger.isLoading && !ledger.data) || (revenueAllowed && revenue.isLoading && !revenue.data);
  const noData = !loading && model.series.every((s) => !s.revenue && !s.expenses);
  const profit = model.revenue !== null ? model.revenue - model.expenses : null;
  const nowRow = model.series.find((s) => s.month === monthNow);
  const first = model.series[0]?.month;
  const last = model.series.at(-1)?.month;
  const finished = last !== monthNow;
  const range = first && last ? `${tx("{a} to {b}").replace("{a}", formatMonthNameIn(first, language)).replace("{b}", formatMonthIn(last, language))}.${!finished ? ` ${tx("{month} is not finished yet.").replace("{month}", formatMonthLongIn(last, language))}` : ""}` : "";
  const hidden = <span className="text-[16px] font-medium text-t3">{tx("Hidden for your role")}</span>;
  const margin = (r: number | null, p: number | null) => (r && p !== null ? `${Math.round((p / r) * 100)}%` : "—");

  function select(next: string) {
    setChoice(next as Choice);
    const params = paramsOf(next as Choice, custom);
    if (params) setApplied(params);
  }

  return (
    <div className="flex flex-col gap-6 [line-height:normal]">
      <FinanceHeader current="profit" crumbs={[{ label: tx("Profit and loss") }]} title={tx("Profit and loss")}
        actions={<Soon><Button variant="secondary" disabled><ExportBoardIcon aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Export")}</Button></Soon>} />
      <div className="flex items-center gap-3">
        <PeriodSegments value={choice} custom={custom} options={CHOICES.map((value) => ({ value, label: tx(LABEL[value]) }))}
          onSelect={select} onCustom={(from, to) => { setCustom({ from, to }); setChoice("custom"); const params = paramsOf("custom", { from, to }); if (params) setApplied(params); }} />
        <span className="ms-auto text-[12.5px] text-t3">{range}</span>
      </div>

      {loading ? (
        <div className="flex flex-col gap-4"><LoadingLine>{tx("Loading profit and loss…")}</LoadingLine>
          <div className="grid grid-cols-4 gap-4" aria-hidden="true">{[0, 1, 2, 3].map((i) => <div key={i} className="flex flex-col gap-[7px] rounded-xl border border-line px-[18px] py-4"><Bar className="h-2.5 w-[70%]" /><Bar className="h-5 w-[90%]" /><Bar className="h-2.5 w-1/2" /></div>)}</div></div>
      ) : noData ? (
        <EmptyBlock icon={TrendingUp} title={tx("Not enough to compare yet")} text={tx("This page needs one payment from a client or one expense. After that it fills in by itself.")} />
      ) : (
        <>
          <div className="grid grid-cols-4 gap-4">
            <Kpi label={tx("Revenue")} sub={tx("Money received from clients")}>{model.revenue !== null ? <Amount minor={model.revenue} currency={HOME} /> : hidden}</Kpi>
            <Kpi label={tx("Expenses")} sub={model.reversed ? tx("Reversed expenses not counted") : tx("Expenses counted")}>{access.reads ? <Amount minor={model.expenses} currency={HOME} /> : hidden}</Kpi>
            <Kpi label={tx("Profit")} sub={profit !== null && model.revenue ? tx("{p}% of revenue").replace("{p}%", language === "ar" ? `\u2066${margin(model.revenue, profit)}\u2069` : margin(model.revenue, profit)) : "—"}>{profit !== null ? <Amount minor={profit} currency={HOME} className={cn(profit < 0 && "text-bad")} /> : <span className="text-t3">—</span>}</Kpi>
            <Kpi label={tx("{month} so far").replace("{month}", formatMonthLongIn(monthNow, language))}
              sub={nowRow && nowRow.revenue !== null ? (language === "ar"
                ? <>{tx("in,")} <Amount minor={nowRow.revenue} currency={HOME} className="text-[12.5px]" />، {tx("out")} <Amount minor={nowRow.expenses} currency={HOME} className="text-[12.5px]" /></>
                : <><Amount minor={nowRow.revenue} currency={HOME} className="text-[12.5px]" /> {tx("in,")} <Amount minor={nowRow.expenses} currency={HOME} className="text-[12.5px]" /> {tx("out")}</>) : nowRow ? <><Amount minor={nowRow.expenses} currency={HOME} className="text-[12.5px]" /> {tx("out")}</> : "—"}>
              {nowRow && nowRow.revenue !== null ? <Amount minor={nowRow.revenue - nowRow.expenses} currency={HOME} /> : <span className="text-t3">—</span>}
            </Kpi>
          </div>

          <section className="flex min-w-0 flex-col gap-3.5 rounded-xl border border-line p-[18px]">
            <div className="flex items-center gap-2.5"><h2 className="m-0 text-[14px] font-semibold text-t1">{tx("Revenue and expenses per month, in thousands of pounds")}</h2><span className="ms-auto"><Legend /></span></div>
            <Bars months={model.series.map((s) => s.month)} revenue={model.series.map((s) => s.revenue)} expenses={model.series.map((s) => s.expenses)} height={220} showRevenue={revenueAllowed} />
          </section>

          <div className="flex flex-col gap-6">
            <div className="flex items-baseline gap-3"><h2 className="m-0 text-[15px] ar:text-[16px] font-semibold text-t1">{tx("By service")}</h2><span className="text-[12.5px] text-t3">{tx("In thousands of pounds. Each chart has its own scale.")}</span><span className="ms-auto"><Legend /></span></div>
            <div className="grid grid-cols-3 gap-4">
              {SERVICES.map((service) => {
                const costs = model.series.map((s) => s.services[service]);
                const total = costs.reduce((a, b) => a + b, 0);
                return (
                  <section key={service} className="flex min-w-0 flex-col gap-3.5 rounded-xl border border-line p-[18px]">
                    <h3 className="m-0 text-[14px] font-semibold text-t1">{serviceName(service, tx)}</h3>
                    <Bars small months={model.series.map((s) => s.month)} revenue={[]} expenses={costs} height={110} showRevenue={false} />
                    <div className="flex items-center border-t border-line pt-3.5">
                      <span className="text-[12.5px] text-t3">{tx("Spent")}</span>
                      <span className="ms-auto"><Amount minor={total} currency={HOME} className="text-[13.5px] font-semibold text-t1" /></span>
                    </div>
                  </section>
                );
              })}
            </div>
          </div>

          <div className="rounded-xl border border-line px-1.5 pt-1.5">
            <div role="row" className={cn(COLS, "border-b border-line px-3.5 py-2.5 text-[12px] font-medium text-t3")}>
              <span className="flex items-center gap-1 font-semibold text-t2">{tx("Month")}<ArrowUpDown aria-hidden="true" strokeWidth={1.75} className="size-3" /></span>
              {["Revenue", "Expenses", "Profit", "Margin", "LMS", "Khatwa AI", "VStream", "Shared costs"].map((name) => <span key={name} className="text-end">{tx(name)}</span>)}
            </div>
            <div className="flex flex-col gap-0.5 pt-1">
              {[...model.series].reverse().map((row) => {
                const p = row.revenue !== null ? row.revenue - row.expenses : null;
                return (
                  <div key={row.month} role="row" className={cn(COLS, "h-[46px] items-center rounded-[10px] px-3.5 text-[12.5px]")}>
                    <span className="flex items-center gap-2 text-[13.5px] font-medium text-t1">{formatMonthIn(row.month, language)}{row.month === monthNow && <span className="inline-flex h-5 items-center whitespace-nowrap rounded-sm border border-blue-tint-edge bg-blue-tint px-[7px] text-[11.5px] font-medium text-primary-text">{tx("So far")}</span>}</span>
                    <Num value={row.revenue} />
                    <Num value={row.expenses} />
                    <Num value={p} strong tone={p !== null && p < 0 ? "bad" : undefined} />
                    <span className="text-end text-t3"><Mono>{margin(row.revenue, p)}</Mono></span>
                    {SERVICES.map((service) => <span key={service} className="text-end text-t3">—</span>)}
                    <Num value={row.shared ? -row.shared : 0} />
                  </div>
                );
              })}
              <div role="row" className={cn(COLS, "h-[46px] items-center rounded-[10px] bg-soft px-3.5 text-[12.5px] font-semibold text-t1")}>
                <span>{tx("Total")}</span><Num value={model.revenue} strong /><Num value={model.expenses} strong /><Num value={profit} strong tone={profit !== null && profit < 0 ? "bad" : undefined} />
                <span className="text-end text-t3"><Mono>{margin(model.revenue, profit)}</Mono></span>
                {SERVICES.map((service) => <span key={service} className="text-end text-t3">—</span>)}
                <Num value={-model.series.reduce((a, s) => a + s.shared, 0)} strong />
              </div>
            </div>
            <p className="m-0 border-t border-line px-3.5 py-3 text-[12.5px] leading-[1.6] text-t3">{tx("In pounds. The LMS, Khatwa AI and VStream columns need revenue per service, which is not available yet. Shared costs are expenses counted on the whole company.")}</p>
          </div>
        </>
      )}
    </div>
  );
}

/** A whole-pound figure of a table cell: "38,500", "−2,700" (a real minus), "—" for none. */
function Num({ value, strong, tone }: { value: number | null; strong?: boolean; tone?: "bad" }) {
  if (value === null) return <span className="text-end text-t3">—</span>;
  const digits = amountText(Math.abs(value), HOME, "en").replace(/^EGP /, "");
  return <span className="text-end"><Mono className={cn("text-[12.5px]", strong ? "font-semibold text-t1" : "text-t2", tone === "bad" && "text-bad")}>{value < 0 ? `−${digits}` : digits}</Mono></span>;
}
