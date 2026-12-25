import { Banknote, Info, Server, TrendingUp } from "lucide-react";
import { FinanceTabs } from "./expenses/bits";
import { lazy, type ReactNode, Suspense } from "react";
import { Link } from "react-router";

import { PeriodFilter } from "@/components/ui/period-filter";
import { FX_RATES_PATH, financeReaders } from "@/components/layout/navigation";
import { PageHeader } from "@/components/crm/PageHeader";
import { PHONE_CELL, PHONE_LABEL, STICKY_START } from "@/components/crm/stickyColumn";
import { EmptyState } from "@/components/ui/empty-state";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useT } from "@/i18n";
import { formatDayRange, formatMonth } from "@/lib/datetime";
import { usePeriod } from "@/lib/period";

import { type Amount, type Margin, type MonthAmounts, type Revenue, type RevenueCell, type RevenueRow, useGetRevenueQuery } from "./financeApi";
import { formatMinor } from "./format";

/**
 * The per-client table's fixed Client column (the shared sticky class, components/crm/stickyColumn.ts). Below 480 px it
 * is not fixed: the names would hold ~60% of a phone, and the months would have no room beside them.
 */
const STICKY = `${STICKY_START} max-[479px]:static max-[479px]:shadow-none ${PHONE_CELL}`;

const MoneyChart = lazy(() => import("./MoneyChart"));

/** What the page shows, in one line. */
const SUBTITLE = "Issued invoices less credit notes per client, by the month each was issued, over the last 12 closed months";
const PERIOD_SUBTITLE = "Issued invoices less credit notes per client, by the month each was issued, over the chosen period";
export const NOT_LINKED = "Paid / outstanding: not available until payments are linked to invoices.";

/** The amounts of one cell, one line per currency (two currencies are never added); "—" when there are none. */
function Amounts({ amounts }: { amounts: Amount[] | null | undefined }) {
  if (!amounts?.length) return <span className="text-muted-foreground">—</span>;
  return <>{amounts.map((one) => <span key={one.currency} className="block whitespace-nowrap">{formatMinor(one.amount_minor, one.currency)}</span>)}</>;
}

/** A month's margin, or why there is none: "No rate" names the currency that has no rate entered for the month. */
export function MarginText({ margin }: { margin: Margin | null | undefined }) {
  if (!margin) return <span className="text-muted-foreground">—</span>;
  if (margin.state === "several_currencies") return <span className="text-muted-foreground">Several currencies</span>;
  if (margin.state === "no_rate") {
    return (
      <span className="whitespace-nowrap text-muted-foreground" title={`No ${margin.missing.join(", ")} to ${margin.currency} rate entered for this month`}>
        No rate ({margin.missing.join(", ")})
      </span>
    );
  }
  const tone = margin.amount_minor < 0 ? "text-red-700" : "text-green-700";
  return (
    <span className={`whitespace-nowrap ${tone}`} title={margin.converted ? "The cost was converted with the month's rate" : undefined}>
      {formatMinor(margin.amount_minor, margin.currency)}{margin.converted ? " *" : ""}
    </span>
  );
}

function Cell({ cell, costs }: { cell: RevenueCell; costs: boolean }) {
  if (!costs) return <Amounts amounts={cell.revenue} />;
  return (
    <dl className="grid gap-0.5 text-xs">
      <div><dt className="sr-only">Revenue</dt><dd className="text-sm font-medium text-foreground"><Amounts amounts={cell.revenue} /></dd></div>
      <div className="flex gap-1"><dt className="text-muted-foreground">Cost</dt><dd><Amounts amounts={cell.cost} /></dd></div>
      <div className="flex gap-1"><dt className="text-muted-foreground">Margin</dt><dd><MarginText margin={cell.margin} /></dd></div>
    </dl>
  );
}

function rowName(row: RevenueRow): string {
  return row.client ? row.client.name : "Unassigned servers";
}

function ClientTable({ data, costs }: { data: Revenue; costs: boolean }) {
  return (
    <section aria-labelledby="revenue-clients" className="border border-border p-5 rounded-lg w-full shadow-md bg-white min-w-0">
      <h2 id="revenue-clients" className="text-lg font-semibold text-gray-800">Per client and month</h2>
      <p className="mb-4 text-sm text-muted-foreground">
        {costs
          ? "Each month: revenue, the servers' cost and the margin. A margin with * used the month's exchange rate."
          : "Each month's revenue, in each currency apart."}
      </p>
      <div className="overflow-x-auto">
        <Table aria-label="Revenue per client and month">
          <TableHeader>
            <TableRow>
              <TableHead className={STICKY}>Client</TableHead>
              {data.months.map((month) => <TableHead key={month} className="whitespace-nowrap">{formatMonth(month)}</TableHead>)}
              <TableHead>Total revenue</TableHead>
              {costs && <TableHead>Total cost</TableHead>}
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.clients.map((row) => (
              <TableRow key={row.client?.id ?? "unassigned"}>
                <TableHead scope="row" className={`${STICKY} font-medium text-foreground`}><span className={PHONE_LABEL} title={rowName(row)}>{rowName(row)}</span></TableHead>
                {row.months.map((cell) => <TableCell key={cell.month} className="align-top"><Cell cell={cell} costs={costs} /></TableCell>)}
                <TableCell className="align-top font-medium"><Amounts amounts={row.revenue_total} /></TableCell>
                {costs && <TableCell className="align-top"><Amounts amounts={row.cost_total} /></TableCell>}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </section>
  );
}

function ProviderTable({ data }: { data: Revenue }) {
  const providers = data.providers ?? [];
  return (
    <section aria-labelledby="revenue-providers" className="border border-border p-5 rounded-lg w-full shadow-md bg-white min-w-0">
      <h2 id="revenue-providers" className="mb-4 text-lg font-semibold text-gray-800">Server cost per provider</h2>
      {!providers.length ? <p className="text-sm text-muted-foreground">No server cost in these months.</p> : (
        <div className="overflow-x-auto">
          <Table aria-label="Server cost per provider">
            <TableHeader>
              <TableRow>
                <TableHead>Provider</TableHead>
                {data.months.map((month) => <TableHead key={month} className="whitespace-nowrap">{formatMonth(month)}</TableHead>)}
                <TableHead>Total</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {providers.map((row) => (
                <TableRow key={row.provider}>
                  <TableHead scope="row" className="font-medium text-foreground">{row.provider || "No provider"}</TableHead>
                  {data.months.map((month) => <TableCell key={month} className="align-top"><Amounts amounts={row.months.find((cell) => cell.month === month)?.amounts} /></TableCell>)}
                  <TableCell className="align-top font-medium"><Amounts amounts={row.total} /></TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </section>
  );
}

/** Every currency of a list of months, in order. */
function currencies(months: MonthAmounts[]): string[] {
  return [...new Set(months.flatMap((month) => month.amounts.map((one) => one.currency)))].sort();
}

/** A currency's value in each of `all` months (a month the list does not hold, such as an open month's cost, is null). */
function valuesIn(months: MonthAmounts[], currency: string, all?: string[]): (number | null)[] {
  const list = all ? all.map((month) => months.find((one) => one.month === month) ?? { month, amounts: [] }) : months;
  return list.map((month) => month.amounts.find((one) => one.currency === currency)?.amount_minor ?? null);
}

/** The CRM's info card (components/crm/InfoCard.tsx): a twelve-month total in one currency. */
function Total({ icon, name, amount, tone }: { icon: ReactNode; name: string; amount: Amount; tone: "primary" | "yellow" }) {
  const tones = { primary: { card: "bg-brand-soft", icon: "bg-primary" }, yellow: { card: "bg-yellow_card_soft", icon: "bg-yellow_card" } }[tone];
  const text = formatMinor(amount.amount_minor, amount.currency);
  return (
    <div className={`w-full p-5 rounded-lg ${tones.card}`} role="group" aria-label={`${name}: ${text}`}>
      <div className={`icon w-fit p-2 rounded-lg text-white ${tones.icon}`}>{icon}</div>
      <h2 className="text-2xl font-semibold mt-4">{text}</h2>
      <h3 className="text-base font-medium mb-1 text-gray-800">{name}</h3>
    </div>
  );
}

function sums(months: MonthAmounts[]): Amount[] {
  return currencies(months).map((currency) => {
    const values = valuesIn(months, currency).filter((value): value is number => value !== null);
    const first = months.flatMap((month) => month.amounts).find((one) => one.currency === currency)!;
    return { currency, exponent: first.exponent, amount_minor: values.reduce((total, value) => total + value, 0) };
  });
}

function Dashboard({ data }: { data: Revenue }) {
  const costs = data.columns.includes("cost");
  const labels = data.months.map(formatMonth);
  const costMonths = data.fleet.cost ?? [];
  const providers = data.providers ?? [];
  const span = data.period ? "selected period" : "12 months";
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {sums(data.fleet.revenue).map((amount) => (
          <Total key={`r-${amount.currency}`} icon={<TrendingUp className="h-5 w-5" aria-hidden="true" />} name={`Revenue, ${span} (${amount.currency})`} amount={amount} tone="primary" />
        ))}
        {costs && sums(costMonths).map((amount) => (
          <Total key={`c-${amount.currency}`} icon={<Server className="h-5 w-5" aria-hidden="true" />} name={`Server cost, ${span} (${amount.currency})`} amount={amount} tone="yellow" />
        ))}
      </div>
      <Suspense fallback={<Spinner />}>
        <div className="grid gap-6 lg:grid-cols-2">
          {currencies(data.fleet.revenue).map((currency) => (
            <MoneyChart key={`r-${currency}`} title={`Revenue per month (${currency})`} currency={currency} labels={labels}
              series={[{ label: "Revenue", values: valuesIn(data.fleet.revenue, currency, data.months) }]} />
          ))}
          {costs && currencies(costMonths).map((currency) => (
            <MoneyChart key={`c-${currency}`} title={`Server cost per month by provider (${currency})`} currency={currency} labels={labels}
              series={providers
                .filter((row) => row.total.some((one) => one.currency === currency))
                .map((row) => ({ label: row.provider || "No provider", values: valuesIn(row.months, currency, data.months) }))} />
          ))}
        </div>
      </Suspense>
      <ClientTable data={data} costs={costs} />
      {costs && <ProviderTable data={data} />}
    </>
  );
}

/**
 * The revenue dashboard (design/finance.md §6; the CRM's dashboard of info cards and chart cards). Needs
 * finance.revenue AND clients.business_metrics (the route and the API both ask). The cost, margin and provider
 * columns are drawn only when the API sends them (servers.costs): the page never hides a number it was given. Each
 * currency stays apart; a margin needing a rate that was not entered says "No rate". Nothing leaves the page: no
 * export, copy or print (decision 22).
 */
export function RevenuePage() {
  const me = useMe();
  const readsRates = financeReaders.some((key) => hasPermission(me, key));
  const { t, language } = useT();
  const period = usePeriod();
  const { currentData: data, error, refetch } = useGetRevenueQuery(period.params);
  return (
    <div className="container min-w-0 space-y-6">
      <PageHeader title="Revenue" subtitle={period.choice.name === "default" ? SUBTITLE : PERIOD_SUBTITLE} />
      <FinanceTabs current="revenue" />
      <div className="flex flex-wrap items-center gap-3">
        <PeriodFilter value={period.choice} onChange={period.setChoice} defaultLabel={t("period.defaultRevenue")} />
        {data?.period && (
          <span className="ms-auto text-[12.5px] text-t3">
            {formatDayRange(data.period.from, data.period.to, language)}
          </span>
        )}
      </div>
      {data?.period && (data.series_truncated || data.columns.includes("cost")) && (
        <p className="text-[12.5px] text-t3">
          {[data.series_truncated && t("period.truncated"), data.columns.includes("cost") && t("period.completeOnly")].filter(Boolean).join(" ")}
        </p>
      )}
      <p className="flex items-start gap-2 rounded-lg border border-border bg-white p-4 text-sm text-gray-700 shadow-sm">
        <Info className="mt-0.5 h-4 w-4 flex-shrink-0 text-primary-text" aria-hidden="true" />
        <span>
          {NOT_LINKED}
          {data?.columns.includes("margin") && (
            <>
              {" "}A margin in another currency uses the month's exchange rate, entered by hand
              {readsRates ? <> in <Link to={FX_RATES_PATH} className="text-primary-text underline">Exchange rates</Link></> : null}.
            </>
          )}
        </span>
      </p>
      {error ? (
        <QueryError title="Could not load the revenue" error={error} retry={refetch} />
      ) : !data ? (
        <Spinner />
      ) : !data.clients.length ? (
        <EmptyState icon={Banknote} title="No revenue yet" description="Issued invoices and server costs of the chosen period (by default the last 12 closed months) appear here." />
      ) : (
        <Dashboard data={data} />
      )}
    </div>
  );
}
