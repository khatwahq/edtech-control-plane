import { Check, TrendingUp, TriangleAlert } from "lucide-react";
import { Link, useNavigate } from "react-router";

import { revenueReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { RequirePermission } from "@/features/auth/RequirePermission";
import { useMe } from "@/features/auth/useMe";
import { businessPath } from "@/features/business/businessApi";
import { useT } from "@/i18n";
import { formatMonthNameIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { niceMax } from "../expenses/helpers";
import { Bar, EmptyBlock, LoadingLine } from "../expenses/states";
import { useAutoRetry } from "../expenses/useExpenseData";
import { exponent, rateText } from "../format";
import { RevenuePage } from "../RevenuePage";
import { useFinanceText } from "../text";
import { type RevenueShare, type ShareRow, type ShareTotal, useGetRevenueShareQuery } from "./financePageApi";
import { useCount } from "./hooks";
import { CellAmount, ClientCell, FinanceError, FinanceFrame, Head, ListRow, ListTable } from "./parts";

const COLS = "min-[760px]:grid-cols-[minmax(0,1fr)_124px_110px_120px_70px] min-[1180px]:grid-cols-[minmax(0,1.4fr)_140px_124px_130px_160px_84px]";
const WIDE = "max-[1180px]:hidden";
const MID = "max-[760px]:hidden";
export const REVENUE_BY_MONTH_PATH = "/finance/revenue/by-month";

const RECONCILIATION: Record<ShareRow["reconciliation"], { tone: BadgeTone; word: string }> = {
  matched: { tone: "ok", word: "Reconciled · state" }, mismatch: { tone: "warn", word: "Mismatch" },
  pending: { tone: "neutral", word: "Not checked yet" }, no_report: { tone: "neutral", word: "No report" },
};

/** Why a client's share is not known (backend finance/commission.py), in a few words. */
const WHY: Record<string, string> = {
  report_missing: "No sales report yet", orders_not_reported: "No sales report yet", not_reconciled: "Sales not matched yet", no_contract: "No contract yet",
  rate_not_set: "Rate not set", no_terms: "No revenue share", negotiated_band_without_rate: "Rate not set", student_count_missing: "No student count",
};

type Shown = Extract<RevenueShare, { amounts: "shown" }>;

/** Twelve bars of one currency, drawn as the board: 170 px, three lines, the axis in thousands. A month nobody can work out has no bar. */
function ShareChart({ series }: { series: Shown["series"][number] }) {
  const { tx, unit, money } = useFinanceText();
  const { language } = useT();
  const { currency, points } = series;
  const one = 10 ** exponent(currency);
  const top = Math.max(0, ...points.map((point) => point.share_minor ?? 0)) / one;
  const thousands = top >= 1000;
  const raw = niceMax(thousands ? top / 1000 : top);
  const max = raw % 2 && raw > 1 ? raw + 1 : raw; // an even top, so the middle line is a whole number
  const scale = max * (thousands ? 1000 : 1) * one;
  const line = (value: number) => `${value}${thousands ? "k" : ""}`;
  const describe = (point: (typeof points)[number]) => [
    formatMonthNameIn(point.month, language), point.share_minor === null ? tx("not known") : money(point.share_minor, currency), point.source === "estimated" && tx("estimate")].filter(Boolean).join(" · ");
  return (
    <section className="flex min-w-0 flex-col gap-3.5 rounded-xl border border-line p-[18px]">
      <div className="flex items-center gap-2.5">
        <h2 className="m-0 text-[14px] font-semibold text-t1 ar:text-[14.5px]">{tx(thousands ? "Our share per month · {currency} thousands" : "Our share per month · {currency}", { currency: unit(currency) })}</h2>
        <span className="ms-auto whitespace-nowrap text-[12px] text-t3">{tx("Last 12 months")}</span>
      </div>
      <div className="@container flex gap-2.5">
        <div aria-hidden="true" className="relative h-[170px] w-[38px] flex-none">
          {[0, max / 2, max].map((value, index) => <span key={index} style={{ bottom: `${index * 50}%` }} className="absolute inset-x-0 flex h-0 items-center justify-end font-mono text-[11px] text-t3"><bdi dir="ltr">{line(value)}</bdi></span>)}
        </div>
        <div className="flex min-w-0 flex-1 flex-col gap-2">
          <ul aria-label={tx("Our share per month")} className="relative m-0 h-[170px] list-none p-0">
            {[0, 50, 100].map((at) => <li key={at} aria-hidden="true" style={{ bottom: `${at}%` }} className="absolute inset-x-0 h-px bg-line" />)}
            <li className="absolute inset-0"><ul className="m-0 flex h-full list-none items-end gap-[3px] p-0">
              {points.map((point) => (
                <li key={point.month} title={describe(point)} className="flex h-full flex-1 items-end">
                  <span className="sr-only">{describe(point)}</span>
                  {point.share_minor !== null && <span aria-hidden="true" style={{ height: `${Math.max(point.share_minor / scale * 100, 2)}%` }} className={cn("block w-full rounded-t-[3px] bg-primary", point.source === "estimated" && "opacity-60")} />}
                </li>
              ))}
            </ul></li>
          </ul>
          <div aria-hidden="true" className="flex gap-[3px]">
            {points.map((point) => <span key={point.month} className="min-w-0 flex-1 text-center text-[11px] text-t3">
              {/* Arabic's joined letters need more room than "Jan": on a narrow chart its months are numbers */}
              <span className={language === "ar" ? "hidden @min-[440px]:inline" : "max-[480px]:text-[9.5px]"}>{formatMonthNameIn(point.month, language).slice(0, 3)}</span>
              {language === "ar" && <span className="@min-[440px]:hidden">{Number(point.month.slice(5, 7))}</span>}
            </span>)}
          </div>
        </div>
      </div>
      {points.some((point) => point.source === "estimated" || point.share_minor === null) && <p className="m-0 text-[12px] leading-[1.6] text-t3">{tx("A faded bar is an estimate, until the month's invoice is issued. A month with no bar has no share, or it cannot be worked out.")}</p>}
    </section>
  );
}

function MonthRow({ label, first, children }: { label: string; first?: boolean; children: React.ReactNode }) {
  return <div className={cn("flex min-h-[38px] items-center gap-3 py-1", !first && "border-t border-line")}><span className="w-[120px] flex-none text-[12.5px] text-t3">{label}</span><span className="inline-flex min-w-0 flex-wrap items-center gap-x-2">{children}</span></div>;
}

function ThisMonth({ data }: { data: Shown }) {
  const { tx } = useFinanceText();
  const count = useCount();
  const { clients, totals } = data;
  const rows: ShareTotal[] = [...totals].sort((a, b) => Number(b.currency === "EGP") - Number(a.currency === "EGP"));
  const rate = rows.length === 1 ? rows[0]!.rate_bp : null;
  return (
    <section className="flex min-w-0 flex-col gap-3.5 rounded-xl border border-line p-[18px]">
      <h2 className="m-0 text-[14px] font-semibold text-t1 ar:text-[14.5px]">{tx("This month")}</h2>
      <div className="flex flex-col">
        <MonthRow first label={tx("Sales reported")}>{rows.length ? rows.map((row) => <CellAmount key={row.currency} minor={row.sales_paid_minor} currency={row.currency} />) : <span className="text-[12.5px] text-t3">—</span>}</MonthRow>
        <MonthRow label={rate !== null ? tx("Our share · {rate}", { rate: `${rateText(rate)}%` }) : tx("Our share")}>
          {rows.map((row) => row.share_minor === null ? <span key={row.currency} className="text-[12.5px] text-t3">{tx("not known")}</span> : <CellAmount key={row.currency} minor={row.share_minor} currency={row.currency} />)}
          {rows.length === 0 && <span className="text-[12.5px] text-t3">—</span>}
          {rows.some((row) => row.source === "estimated") && <StatusBadge>{tx("estimate")}</StatusBadge>}
        </MonthRow>
        <MonthRow label={tx("Reconciled · state")}><StatusBadge dot tone={clients.reconciled ? "ok" : "neutral"}>{clients.reconciled > 0 && <Check aria-hidden="true" strokeWidth={2} className="size-[11px]" />}{tx("{n} of {clients}", { n: clients.reconciled, clients: count(clients.total, "client") })}</StatusBadge></MonthRow>
        <MonthRow label={tx("Needs review")}>{clients.needs_review ? <StatusBadge dot tone="warn"><TriangleAlert aria-hidden="true" strokeWidth={2} className="size-[11px]" />{count(clients.needs_review, "mismatch")}</StatusBadge> : <span className="text-[12.5px] text-t3">{tx("Nothing")}</span>}</MonthRow>
      </div>
    </section>
  );
}

function ShareTable({ data }: { data: Shown }) {
  const { tx, money } = useFinanceText();
  const navigate = useNavigate();
  const mixed = data.results.some((row) => row.share.source === "billed"); // when every row is an estimate, the card above says it once
  return (
    <ListTable label={tx("Our share per client")} cols={COLS}
      head={<><Head>{tx("Client")}</Head><Head end>{tx("Sales reported")}</Head><Head end>{tx("Our share")}</Head><Head>{tx("Reconciliation")}</Head><Head className={WIDE} /><Head /></>}
      foot={tx("Sales are reported by each client. A mismatch means the sales reported by the client's platform and the sales we recorded do not agree.")}>
      {data.results.map((row) => {
        const wrong = row.reconciliation === "mismatch";
        const { tone, word } = RECONCILIATION[row.reconciliation];
        const badge = <StatusBadge dot tone={tone}>{row.reconciliation === "matched" && <Check aria-hidden="true" strokeWidth={2} className="size-[11px]" />}{wrong && <TriangleAlert aria-hidden="true" strokeWidth={2} className="size-[11px]" />}{tx(word)}</StatusBadge>;
        const gap = wrong && row.gap?.length ? row.gap.map((one) => tx("{amount} gap", { amount: money(Math.abs(one.amount_minor), one.currency).replace(/\.0+(?=\D*$)/, "") })).join(" · ") : "";
        const { share } = row;
        const why = share.amount_minor === null ? tx(WHY[share.reasons[0] ?? ""] ?? "not known") : "";
        const said = row.reconciliation === "no_report" && ["report_missing", "orders_not_reported"].includes(share.reasons[0] ?? ""); // the badge says it already
        return (
          <ListRow key={row.client.id} cols={COLS} tone={wrong ? "warn" : undefined}>
            <ClientCell name={row.client.name} sub={<><span className="min-[760px]:hidden">{badge}</span>{gap && <span className="text-[12px] text-warn-text min-[1180px]:hidden">{gap}</span>}{why && !said && <span className="text-[12px] text-t3 min-[760px]:hidden">{why}</span>}</>} />
            <div role="cell" className={cn("flex flex-col items-end pe-[18px]", MID)}>{row.sales.length ? row.sales.map((one) => <CellAmount key={one.currency} minor={one.paid_minor} currency={one.currency} />) : <span className="text-[12.5px] text-t3">—</span>}</div>
            <div role="cell" className={cn("flex flex-col items-end pe-[18px] max-[760px]:pe-0", why && MID)}>
              {share.amount_minor !== null ? <CellAmount minor={share.amount_minor} currency={share.currency} /> : <span className="text-end text-[12px] text-t3">{why}</span>}
              {mixed && share.amount_minor !== null && share.source === "estimated" && <span className="text-[11.5px] text-t3">{tx("estimate")}</span>}
            </div>
            <div role="cell" className={MID}>{badge}</div>
            <span role="cell" className={cn("text-end text-[12px] text-warn-text ar:text-[12.5px]", WIDE)}>{gap}</span>
            <div role="cell" className={cn("flex justify-end", wrong && "max-[760px]:col-start-2 max-[760px]:row-start-2 max-[760px]:mt-1.5")}>{wrong && <Button size="compact" variant="secondary" onClick={() => void navigate(businessPath(row.client.id))}>{tx("Review")}</Button>}</div>
          </ListRow>
        );
      })}
    </ListTable>
  );
}

/** Finance, Revenue (Screen 22): our share of what each client's platform sold, and whether its sales agree with ours. */
export function RevenueSharePage() {
  const { tx } = useFinanceText();
  const me = useMe();
  const query = useGetRevenueShareQuery();
  const data = query.currentData;
  useAutoRetry(query.isError, () => void query.refetch());
  const readsMonths = revenueReaders.every((key) => hasPermission(me, key));
  return (
    <FinanceFrame current="revenue">
      {query.isError && <FinanceError onRetry={() => void query.refetch()} />}
      {!data && !query.isError && <><LoadingLine>{tx("Loading finance…")}</LoadingLine><div aria-hidden="true" className="grid gap-4 min-[1000px]:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]"><Bar className="h-[264px] w-full rounded-xl" /><Bar className="h-[224px] w-full rounded-xl" /></div></>}
      {data?.amounts === "hidden" && <EmptyBlock icon={TrendingUp} title={tx("Hidden for your role")} text={tx("These numbers show what each client sells. An Owner can give your role access to them.")} />}
      {data?.amounts === "shown" && (data.results.length === 0 && data.series.length === 0 ? (
        <EmptyBlock icon={TrendingUp} title={tx("No sales reported yet")} text={tx("Each client's platform reports its sales by itself. They appear here after its first report.")} />
      ) : (
        <>
          <div className="grid items-start gap-4 min-[1000px]:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
            <div className="flex min-w-0 flex-col gap-4">{[...data.series].sort((a, b) => Number(b.currency === "EGP") - Number(a.currency === "EGP")).map((series) => <ShareChart key={series.currency} series={series} />)}</div>
            <ThisMonth data={data} />
          </div>
          <ShareTable data={data} />
        </>
      ))}
      {readsMonths && <Link to={REVENUE_BY_MONTH_PATH} className="self-start text-[12.5px] font-medium text-primary-text hover:underline">{tx("Revenue, server cost and margin per month")}</Link>}
    </FinanceFrame>
  );
}

/** `/finance/revenue`: our share for a reader of finance; someone with the revenue permission alone keeps the monthly page. */
export function RevenueRoute() {
  return hasPermission(useMe(), "finance.view") ? <RevenueSharePage /> : <RequirePermission allOf={revenueReaders}><RevenuePage /></RequirePermission>;
}
