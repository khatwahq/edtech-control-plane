import { Banknote } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { FX_RATES_PATH, financeReaders } from "@/components/layout/navigation";
import { PeriodFilter } from "@/components/ui/period-filter";
import { QueryError } from "@/components/ui/query-error";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useT } from "@/i18n";
import { formatDayRange } from "@/lib/datetime";
import { usePeriod } from "@/lib/period";
import { cn } from "@/lib/utils";

import { FinanceHeader } from "./expenses/bits";
import { Bar, EmptyBlock, LoadingLine } from "./expenses/states";
import { type Amount, type Margin, type MonthAmounts, type Revenue, type RevenueCell, useGetRevenueQuery } from "./financeApi";
import MoneyChart from "./MoneyChart";
import { useFinanceText } from "./text";

const CARD = "flex min-w-0 flex-col gap-3.5 rounded-xl border border-line p-[18px]";
/** The table's first column stays while the months scroll; on a phone the names would hold most of the width, so it scrolls too. */
const NAME = "sticky start-0 z-10 bg-surface pe-4 text-start align-top";

/** The amounts of one cell, one line per currency (two currencies are never added); "—" when there are none. */
function Amounts({ amounts }: { amounts: Amount[] | null | undefined }) {
  const { money } = useFinanceText();
  if (!amounts?.length) return <span className="text-t3">—</span>;
  return <>{amounts.map((one) => <span key={one.currency} className="block whitespace-nowrap">{money(one.amount_minor, one.currency)}</span>)}</>;
}

/** A month's margin, or why there is none: "No rate" names the currency that has no rate entered for the month. */
function MarginText({ margin }: { margin: Margin | null | undefined }) {
  const { tx, money, unit } = useFinanceText();
  if (!margin) return <span className="text-t3">—</span>;
  if (margin.state === "several_currencies") return <span className="text-t3">{tx("Several currencies")}</span>;
  if (margin.state === "no_rate") {
    const missing = margin.missing.map(unit).join(", ");
    return <span className="whitespace-nowrap text-t3" title={tx("No {missing} to {currency} rate entered for this month", { missing, currency: unit(margin.currency) })}>{tx("No rate ({missing})", { missing })}</span>;
  }
  return (
    <span className={cn("whitespace-nowrap", margin.amount_minor < 0 ? "text-bad" : "text-ok-text")} title={margin.converted ? tx("The cost was converted with the month's rate") : undefined}>
      {money(margin.amount_minor, margin.currency)}{margin.converted ? " *" : ""}
    </span>
  );
}

function Cell({ cell, costs }: { cell: RevenueCell; costs: boolean }) {
  const { tx } = useFinanceText();
  if (!costs) return <Amounts amounts={cell.revenue} />;
  return (
    <dl className="m-0 grid gap-1 text-[12px]">
      <div><dt className="sr-only">{tx("Revenue")}</dt><dd className="m-0 text-[13px] font-medium text-t1"><Amounts amounts={cell.revenue} /></dd></div>
      <div className="flex gap-1.5"><dt className="text-t3">{tx("Cost")}</dt><dd className="m-0"><Amounts amounts={cell.cost} /></dd></div>
      <div className="flex gap-1.5"><dt className="text-t3">{tx("Margin · section")}</dt><dd className="m-0"><MarginText margin={cell.margin} /></dd></div>
    </dl>
  );
}

/** A table of months: its headings and its values start at the same edge, and it scrolls sideways inside its card. */
function MonthsTable({ id, title, text, heads, rows }: {
  id: string; title: string; text?: string; heads: string[]; rows: { key: string; name: string; cells: ReactNode[]; strong: number }[];
}) {
  return (
    <section aria-labelledby={id} className={CARD}>
      <div className="flex flex-col gap-1">
        <h2 id={id} className="m-0 text-[14px] font-semibold text-t1 ar:text-[14.5px]">{title}</h2>
        {text && <p className="m-0 text-[12.5px] leading-[1.6] text-t3">{text}</p>}
      </div>
      <div className="relative overflow-x-auto">
        <table aria-label={title} className="border-collapse text-[13px] text-t2">
          <thead>
            <tr className="border-b border-line">
              {heads.map((head, index) => <th key={head} scope="col" className={cn("whitespace-nowrap py-2.5 pe-6 text-start text-[12px] font-medium text-t3 ar:text-[12.5px]", index === 0 && NAME)}>{head}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.key} className="border-b border-line last:border-b-0">
                <th scope="row" className={cn("py-3 font-medium text-t1", NAME)}><span title={row.name} className="block max-w-[220px] truncate max-[480px]:max-w-[28vw]"><span dir="auto">{row.name}</span></span></th>
                {row.cells.map((cell, index) => <td key={heads[index + 1]} className={cn("py-3 pe-6 text-start align-top", index === row.strong && "font-medium text-t1")}>{cell}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** Every currency of a list of months, in order. */
function currencies(months: MonthAmounts[]): string[] {
  return [...new Set(months.flatMap((month) => month.amounts.map((one) => one.currency)))].sort();
}

/** A currency's value in each of `all` months (a month the list does not hold, such as an open month's cost, is null). */
function valuesIn(months: MonthAmounts[], currency: string, all: string[]): (number | null)[] {
  return all.map((month) => months.find((one) => one.month === month)?.amounts.find((one) => one.currency === currency)?.amount_minor ?? null);
}

/** What a list of months adds up to, each currency apart. */
function sums(months: MonthAmounts[]): { currency: string; minor: number }[] {
  return currencies(months).map((currency) => ({ currency, minor: months.flatMap((month) => month.amounts).filter((one) => one.currency === currency).reduce((total, one) => total + one.amount_minor, 0) }));
}

function Totals({ rows }: { rows: { name: string; minor: number; currency: string }[] }) {
  const { money } = useFinanceText();
  return (
    <div className="flex flex-wrap gap-x-12 gap-y-1 border-y border-line">
      {rows.map(({ name, minor, currency }) => (
        <div key={name} role="group" aria-label={`${name}: ${money(minor, currency)}`} className="flex min-w-0 flex-col gap-1.5 py-3.5">
          <span className="text-[12.5px] font-medium text-t3">{name}</span>
          <span className="text-[24px] font-semibold leading-[1.2] text-t1 en:tracking-[-0.03em]">{money(minor, currency)}</span>
        </div>
      ))}
    </div>
  );
}

function Dashboard({ data }: { data: Revenue }) {
  const { tx, month, unit } = useFinanceText();
  const costs = data.columns.includes("cost");
  const costMonths = data.fleet.cost ?? [];
  const providers = data.providers ?? [];
  const names = data.months.map(month);
  const span = tx(data.period ? "selected period" : "12 months");
  return (
    <>
      <Totals rows={[
        ...sums(data.fleet.revenue).map((sum) => ({ ...sum, name: tx("Revenue, {span} ({currency})", { span, currency: unit(sum.currency) }) })),
        ...(costs ? sums(costMonths) : []).map((sum) => ({ ...sum, name: tx("Server cost, {span} ({currency})", { span, currency: unit(sum.currency) }) })),
      ]} />
      <div className="grid gap-4 min-[1000px]:grid-cols-2">
        {currencies(data.fleet.revenue).map((currency) => (
          <MoneyChart key={`r-${currency}`} title={tx("Revenue per month ({currency})", { currency: unit(currency) })} currency={currency} months={data.months}
            series={[{ label: tx("Revenue"), values: valuesIn(data.fleet.revenue, currency, data.months) }]} />
        ))}
        {costs && currencies(costMonths).map((currency) => (
          <MoneyChart key={`c-${currency}`} title={tx("Server cost per month by provider ({currency})", { currency: unit(currency) })} currency={currency} months={data.months}
            series={providers.filter((row) => row.total.some((one) => one.currency === currency)).map((row) => ({ label: row.provider || tx("No provider · section"), values: valuesIn(row.months, currency, data.months) }))} />
        ))}
      </div>
      <MonthsTable id="revenue-clients" title={tx("Revenue per client and month")}
        text={tx(costs ? "Each month: revenue, the servers' cost and the margin. A margin with * used the month's exchange rate." : "Each month's revenue, in each currency apart.")}
        heads={[tx("Client"), ...names, tx("Total revenue"), ...(costs ? [tx("Total cost")] : [])]}
        rows={data.clients.map((row) => ({
          key: row.client?.id ?? "unassigned", name: row.client ? row.client.name : tx("Unassigned servers"), strong: row.months.length,
          cells: [...row.months.map((cell) => <Cell key={cell.month} cell={cell} costs={costs} />), <Amounts key="revenue" amounts={row.revenue_total} />, ...(costs ? [<Amounts key="cost" amounts={row.cost_total} />] : [])],
        }))} />
      {costs && providers.length > 0 && (
        <MonthsTable id="revenue-providers" title={tx("Server cost per provider")} heads={[tx("Provider"), ...names, tx("Total")]}
          rows={providers.map((row) => ({
            key: row.provider, name: row.provider || tx("No provider · section"), strong: data.months.length,
            cells: [...data.months.map((one) => <Amounts key={one} amounts={row.months.find((cell) => cell.month === one)?.amounts} />), <Amounts key="total" amounts={row.total} />],
          }))} />
      )}
      {costs && !providers.length && <p className="m-0 text-[13px] text-t3">{tx("No server cost in these months.")}</p>}
    </>
  );
}

/**
 * Revenue per month (design/finance.md §6). Needs finance.revenue AND clients.business_metrics (the route and the API
 * both ask). The cost, margin and provider columns are drawn only when the API sends them (servers.costs): the page
 * never hides a number it was given. Each currency stays apart; a margin needing a rate that was not entered says "No
 * rate". Nothing leaves the page: no export, copy or print (decision 22).
 */
export function RevenuePage() {
  const me = useMe();
  const readsRates = financeReaders.some((key) => hasPermission(me, key));
  const { t, language } = useT();
  const { tx } = useFinanceText();
  const period = usePeriod();
  const { currentData: data, error, refetch } = useGetRevenueQuery(period.params);
  const costs = data?.columns.includes("cost") ?? false;
  const notes = [
    tx("Issued invoices less credit notes, by the month each was issued. Paid and outstanding show here once payments are linked to invoices."),
    data?.series_truncated && t("period.truncated"),
    data?.period && costs && t("period.completeOnly"),
    data?.columns.includes("margin") && tx("A margin in another currency uses the month's exchange rate, entered by hand."),
  ].filter(Boolean).join(" ");
  return (
    <div className="container flex min-w-0 flex-col gap-6">
      <FinanceHeader current="revenue" title={tx("Revenue per month")}
        crumbs={[hasPermission(me, "finance.view") ? { label: tx("Revenue"), to: "/finance/revenue" } : { label: tx("Revenue") }, { label: tx("Per month") }]} />
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <PeriodFilter value={period.choice} onChange={period.setChoice} defaultLabel={t("period.defaultRevenue")} />
          {data?.period && <span className="ms-auto text-[12.5px] text-t3">{formatDayRange(data.period.from, data.period.to, language)}</span>}
        </div>
        <p className="m-0 text-[12.5px] leading-[1.65] text-t3">
          {notes}
          {data?.columns.includes("margin") && readsRates && <>{" "}<Link to={FX_RATES_PATH} className="font-medium text-primary-text hover:underline">{tx("Exchange rates")}</Link></>}
        </p>
      </div>
      {error ? (
        <QueryError title={tx("Could not load the revenue")} error={error} retry={refetch} />
      ) : !data ? (
        <><LoadingLine>{tx("Loading finance…")}</LoadingLine><Bar className="h-[76px] w-full rounded-xl" /><Bar className="h-[264px] w-full rounded-xl" /></>
      ) : !data.clients.length ? (
        <EmptyBlock icon={Banknote} title={tx("No revenue yet")} text={tx("Issued invoices and server costs of the chosen period (by default the last 12 closed months) appear here.")} />
      ) : (
        <Dashboard data={data} />
      )}
    </div>
  );
}
