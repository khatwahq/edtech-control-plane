import { Banknote, Info, Server, TrendingUp } from "lucide-react";
import { lazy, type ReactNode, Suspense } from "react";
import { Link } from "react-router";

import { FX_RATES_PATH, financeReaders } from "@/components/layout/navigation";
import { PageHeader } from "@/components/crm/PageHeader";
import { PHONE_CELL, PHONE_LABEL, STICKY_START } from "@/components/crm/stickyColumn";
import { EmptyState } from "@/components/ui/empty-state";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { formatMonth } from "@/lib/datetime";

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
export const NOT_LINKED = "Paid / outstanding: not available until payments are linked to invoices.";

/** The amounts of one cell, one line per currency (two currencies are never added); "—" when there are none. */
function Amounts({ amounts }: { amounts: Amount[] | undefined }) {
  if (!amounts?.length) return <span className="text-ui-ink-muted">—</span>;
  return <>{amounts.map((one) => <span key={one.currency} className="block whitespace-nowrap">{formatMinor(one.amount_minor, one.currency)}</span>)}</>;
}

/** A month's margin, or why there is none: "No rate" names the currency that has no rate entered for the month. */
export function MarginText({ margin }: { margin: Margin | null | undefined }) {
  if (!margin) return <span className="text-ui-ink-muted">—</span>;
  if (margin.state === "several_currencies") return <span className="text-ui-ink-muted">Several currencies</span>;
  if (margin.state === "no_rate") {
    return (
      <span className="whitespace-nowrap text-ui-ink-muted" title={`No ${margin.missing.join(", ")} to ${margin.currency} rate entered for this month`}>
        No rate ({margin.missing.join(", ")})
      </span>
    );
  }
  const tone = margin.amount_minor < 0 ? "text-ui-bad" : "text-ui-good";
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
      <div><dt className="sr-only">Revenue</dt><dd className="text-sm font-medium text-ui-ink"><Amounts amounts={cell.revenue} /></dd></div>
      <div className="flex gap-1"><dt className="text-ui-ink-muted">Cost</dt><dd><Amounts amounts={cell.cost} /></dd></div>
      <div className="flex gap-1"><dt className="text-ui-ink-muted">Margin</dt><dd><MarginText margin={cell.margin} /></dd></div>
    </dl>
  );
}

function rowName(row: RevenueRow): string {
  return row.client ? row.client.name : "Unassigned servers";
}

function ClientTable({ data, costs }: { data: Revenue; costs: boolean }) {
  return (
    <section aria-labelledby="revenue-clients" className="rounded-2xl border border-ui-line bg-ui-card p-5 w-full min-w-0">
      <h2 id="revenue-clients" className="text-[15px] font-semibold text-ui-ink">Per client and month</h2>
      <p className="mb-4 text-sm text-ui-ink-muted">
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
                <TableHead scope="row" className={`${STICKY} font-medium text-ui-ink`}><span className={PHONE_LABEL} title={rowName(row)}>{rowName(row)}</span></TableHead>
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
    <section aria-labelledby="revenue-providers" className="rounded-2xl border border-ui-line bg-ui-card p-5 w-full min-w-0">
      <h2 id="revenue-providers" className="mb-4 text-[15px] font-semibold text-ui-ink">Server cost per provider</h2>
      {!providers.length ? <p className="text-sm text-ui-ink-muted">No server cost in these months.</p> : (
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
                  <TableHead scope="row" className="font-medium text-ui-ink">{row.provider || "No provider"}</TableHead>
                  {row.months.map((cell) => <TableCell key={cell.month} className="align-top"><Amounts amounts={cell.amounts} /></TableCell>)}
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

function valuesIn(months: MonthAmounts[], currency: string): (number | null)[] {
  return months.map((month) => month.amounts.find((one) => one.currency === currency)?.amount_minor ?? null);
}

/** The CRM's info card (components/crm/InfoCard.tsx): a twelve-month total in one currency. */
function Total({ icon, name, amount, tone }: { icon: ReactNode; name: string; amount: Amount; tone: "primary" | "yellow" }) {
  const tones = { primary: { card: "bg-ui-tint-primary", icon: "bg-ui-primary text-ui-on-primary" }, yellow: { card: "bg-ui-warn-bg", icon: "bg-ui-warn text-ui-card" } }[tone];
  const text = formatMinor(amount.amount_minor, amount.currency);
  return (
    <div className={`w-full p-5 rounded-2xl ${tones.card}`} role="group" aria-label={`${name}: ${text}`}>
      <div className={`icon w-fit p-2 rounded-lg ${tones.icon}`}>{icon}</div>
      <h2 className="text-2xl font-semibold mt-4 text-ui-ink">{text}</h2>
      <h3 className="text-base font-medium mb-1 text-ui-ink">{name}</h3>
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
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {sums(data.fleet.revenue).map((amount) => (
          <Total key={`r-${amount.currency}`} icon={<TrendingUp className="h-5 w-5" aria-hidden="true" />} name={`Revenue, 12 months (${amount.currency})`} amount={amount} tone="primary" />
        ))}
        {costs && sums(costMonths).map((amount) => (
          <Total key={`c-${amount.currency}`} icon={<Server className="h-5 w-5" aria-hidden="true" />} name={`Server cost, 12 months (${amount.currency})`} amount={amount} tone="yellow" />
        ))}
      </div>
      <Suspense fallback={<Spinner />}>
        <div className="grid gap-6 lg:grid-cols-2">
          {currencies(data.fleet.revenue).map((currency) => (
            <MoneyChart key={`r-${currency}`} title={`Revenue per month (${currency})`} currency={currency} labels={labels}
              series={[{ label: "Revenue", values: valuesIn(data.fleet.revenue, currency) }]} />
          ))}
          {costs && currencies(costMonths).map((currency) => (
            <MoneyChart key={`c-${currency}`} title={`Server cost per month by provider (${currency})`} currency={currency} labels={labels}
              series={providers
                .filter((row) => row.total.some((one) => one.currency === currency))
                .map((row) => ({ label: row.provider || "No provider", values: valuesIn(row.months, currency) }))} />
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
  const { currentData: data, error, refetch } = useGetRevenueQuery();
  return (
    <div className="container min-w-0 space-y-6">
      <PageHeader title="Revenue" subtitle={SUBTITLE} />
      <p className="flex items-start gap-2 rounded-xl bg-ui-tint-primary p-3 text-sm text-ui-ink">
        <Info className="mt-0.5 h-4 w-4 flex-shrink-0 text-ui-primary-ink" aria-hidden="true" />
        <span>
          {NOT_LINKED}
          {data?.columns.includes("margin") && (
            <>
              {" "}A margin in another currency uses the month's exchange rate, entered by hand
              {readsRates ? <> in <Link to={FX_RATES_PATH} className="text-ui-primary-ink underline">Exchange rates</Link></> : null}.
            </>
          )}
        </span>
      </p>
      {error ? (
        <QueryError title="Could not load the revenue" error={error} retry={refetch} />
      ) : !data ? (
        <Spinner />
      ) : !data.clients.length ? (
        <EmptyState icon={Banknote} title="No revenue yet" description="Issued invoices and server costs of the last 12 closed months appear here." />
      ) : (
        <Dashboard data={data} />
      )}
    </div>
  );
}
