import { Landmark, MoreHorizontal, Plus, TriangleAlert } from "lucide-react";
import { Fragment, type ReactNode, useState } from "react";

import { financeReaders, paymentReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { QueryError } from "@/components/ui/query-error";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { versionOn } from "@/features/finance/contracts";
import {
  type Contract, type ContractVersion, type Invoice, type Payment, clientContractsPath, clientFinancePath, useGetClientPaymentsQuery,
  useGetContractsQuery, useGetInvoicesQuery,
} from "@/features/finance/financeApi";
import { MODEL_TEXT, formatAxis, formatMinor, modelUses, rateText } from "@/features/finance/format";
import { InvoiceDetail } from "@/features/finance/Invoices";
import { RecordPaymentDialog } from "@/features/finance/Payments";
import { balanceOf, netPaid, overdueOf, revenueShareOf } from "@/features/finance/moneyTotals";
import { cairoToday, formatDayIn, formatMonthIn } from "@/lib/datetime";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";
import { Money, Mono } from "@/pages/designV2/Board";
import { useBoardText } from "@/pages/designV2/useBoardText";

import type { ClientDetail } from "../fleetApi";
import { Card, NotAvailable, Row, Stat, TextLink } from "./parts";

const SHOWN_INVOICES = 8;
const SHOWN_PAYMENTS = 5;
const COLS = "grid grid-cols-[92px_minmax(0,1.6fr)_92px_112px_88px_32px] gap-x-3";
const BIG = { num: "font-sans", unit: "text-[15px] font-medium" };
const SMALL = { num: "font-mono text-[12.5px] font-medium text-t1", unit: "text-[12px] text-t2" };

/**
 * An amount in its own currency: the board's "EGP 30,000" (Arabic: the number, then ج.م), and the currency's code for any
 * other. No amount (a number the API does not give this reader, or no currency yet) is a dash, never a zero.
 */
function Amount({ minor, currency, num, unit }: { minor: number | null | undefined; currency: string | null | undefined; num: string; unit: string }) {
  const { language } = useT();
  if (minor === null || minor === undefined || !currency) return <span className="text-t3">—</span>;
  const digits = formatAxis(minor, currency).slice(currency.length + 1);
  if (currency === "EGP") return <Money amount={digits} num={num} unit={unit} />;
  if (language !== "ar") return <Mono className={num}>{`${currency} ${digits}`}</Mono>;
  return <span className="inline-flex items-baseline gap-[5px] whitespace-nowrap"><Mono className={num}>{digits}</Mono><span className={unit}>{currency}</span></span>;
}

const STATUS_TONE: Record<Invoice["status"], BadgeTone> = { draft: "neutral", issued: "warn", overdue: "bad", void: "neutral" };
const STATUS_WORD: Record<Invoice["status"], string> = { draft: "Draft", issued: "Open · state", overdue: "Overdue · state", void: "Void" };
const KIND_WORD: Record<string, string> = { base_fee: "Base fee", commission: "Revenue share", adjustment: "Adjustment" };
const METHOD_WORD: Record<string, string> = { bank_transfer: "Bank transfer", instapay: "InstaPay", wallet: "Mobile wallet", cash: "Cash", other: "Other" };

/** The Money tab: this client's upfront contract total and what was paid against it, its invoices, contract and payments. */
export function MoneyTab({ client }: { client: ClientDetail }) {
  const tx = useBoardText();
  const { language } = useT();
  const me = useMe();
  const readsFinance = financeReaders.some((key) => hasPermission(me, key)); // contract, plan and invoices
  const readsPayments = paymentReaders.some((key) => hasPermission(me, key));
  const canManage = hasPermission(me, "finance.manage");
  const canRecord = hasPermission(me, "finance.record_payment");
  const contracts = useGetContractsQuery({ client: client.id }, { skip: !readsFinance });
  const invoices = useGetInvoicesQuery({ client: client.id }, { skip: !readsFinance });
  const payments = useGetClientPaymentsQuery(client.id, { skip: !readsPayments });
  const [opened, setOpened] = useState<string | null>(null);

  const newest = [...(contracts.currentData?.results ?? [])].sort((a, b) => (b.versions[0]?.starts_on ?? "").localeCompare(a.versions[0]?.starts_on ?? ""))[0];
  const version = newest ? versionOn(newest, cairoToday()) : undefined;
  const invoiceRows = [...(invoices.currentData?.results ?? [])].sort((a, b) => b.period.localeCompare(a.period) || (b.number ?? "").localeCompare(a.number ?? ""));
  const paymentRows = payments.currentData?.results ?? [];
  // the currency of the contract in force, else of what was invoiced or paid (never a rate between two)
  const currency = version?.currency ?? paymentRows[0]?.currency ?? invoiceRows[0]?.currency ?? null;

  const numberOf = (invoice: Invoice) => invoice.number ?? tx("Draft");
  const days = (count: number) => {
    if (count === 1) return tx("1 day");
    if (count === 2) return tx("2 days");
    return tx(count >= 3 && count <= 10 ? "{n} days · rule" : "{n} days").replace("{n}", String(count));
  };
  const invoicesWord = (count: number) => (count === 1 ? tx("1 invoice") : count === 2 ? tx("2 invoices") : tx("{n} invoices").replace("{n}", String(count)));

  const loading = (readsFinance && (!contracts.currentData || !invoices.currentData) && !contracts.error && !invoices.error)
    || (readsPayments && !payments.currentData && !payments.error);
  const overdue = overdueOf(invoiceRows, currency ?? "");
  const overdueRows = invoiceRows.filter((invoice) => invoice.status === "overdue");
  const upfront = version?.base_fee_minor ?? null;
  const paid = currency && payments.currentData ? netPaid(paymentRows, currency, payments.currentData.more) : null;
  const balance = paid ? balanceOf(upfront, paid) : null;
  const share = revenueShareOf(invoiceRows);

  const stats: ReactNode[] = [];
  if (readsFinance) {
    stats.push(<Stat key="value" label={tx("Contract value")} value={<Amount minor={upfront} currency={currency} {...BIG} />}
      sub={version ? version.plan : tx("No contract yet")} />);
  }
  if (readsPayments) {
    stats.push(<Stat key="paid" label={tx("Paid")} value={<Amount minor={paid?.minor} currency={currency} {...BIG} />}
      tone={balance !== null && balance <= 0 ? "ok" : undefined}
      sub={balance !== null && balance <= 0 ? tx("Paid in full") : paid && !paid.complete ? tx("Newest 200 payments only") : tx("Payments minus refunds")} />);
  }
  if (readsFinance && readsPayments) {
    stats.push(<Stat key="balance" label={tx("Balance")} value={<Amount minor={balance} currency={currency} {...BIG} />}
      tone={balance !== null && balance <= 0 ? "ok" : undefined}
      sub={balance === null ? (upfront === null ? tx("No upfront amount set") : paid && paid.mixed ? tx("Other currencies left out") : tx("Older payments not loaded"))
        : balance === 0 ? tx("Nothing left to pay") : balance < 0 ? tx("Paid more than the upfront") : tx("Upfront minus payments")} />);
  }
  if (readsFinance) {
    stats.push(<Stat key="overdue" label={tx("Overdue")} value={<Amount minor={overdue.count === 0 ? 0 : overdue.mixed ? null : overdue.minor} currency={currency} {...BIG} />}
      tone={overdue.count ? "bad" : "ok"}
      sub={overdue.count ? `${invoicesWord(overdue.count)} · ${days(overdue.days)}` : tx("No overdue invoice")} />);
  }

  const banner = overdueRows.length === 0 ? null
    : overdueRows.length === 1 ? tx("{number} is {days} overdue.").replace("{number}", numberOf(overdueRows[0]!)).replace("{days}", days(overdueRows[0]!.days_overdue))
    : tx("{count} invoices are overdue. The oldest is {days} late.").replace("{count}", String(overdueRows.length)).replace("{days}", days(overdue.days));

  const kinds = (invoice: Invoice) => {
    const present = ["base_fee", "commission", "adjustment"].filter((kind) => invoice.lines.some((line) => line.kind === kind));
    return [present.map((kind) => tx(KIND_WORD[kind]!)).join(" + "), formatMonthIn(invoice.period, language)].filter(Boolean).join(" · ");
  };
  const head = (label: string) => <div>{label}</div>;
  const errors = [
    contracts.error && <QueryError key="c" title={tx("Could not load this client's contracts")} error={contracts.error} retry={contracts.refetch} />,
    invoices.error && <QueryError key="i" title={tx("Could not load this client's invoices")} error={invoices.error} retry={invoices.refetch} />,
    payments.error && <QueryError key="p" title={tx("Could not load this client's payments")} error={payments.error} retry={payments.refetch} />,
  ].filter(Boolean);

  const shownInvoices = invoiceRows.slice(0, SHOWN_INVOICES);
  const shownPayments = paymentRows.slice(0, SHOWN_PAYMENTS);
  return (
    <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
      <div className="flex min-w-0 flex-col gap-5">
        {errors}
        {loading ? <NotAvailable>{tx("Loading")}…</NotAvailable> : (
          <div className="flex gap-7 border-y border-line">
            {stats.map((stat, index) => <Fragment key={index}>{index > 0 && <span className="w-px bg-line" />}{stat}</Fragment>)}
          </div>
        )}
        {banner && (
          <div role="status" className="flex items-start gap-2.5 rounded-[10px] bg-warn-tint px-3.5 py-3 text-[12.5px] leading-[1.65] text-warn-text ar:text-[13px]">
            <TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 shrink-0" /><span>{banner}</span>
          </div>
        )}
        {readsFinance && (
          <Card title={tx("Invoices")} action={invoiceRows.length > SHOWN_INVOICES || invoices.currentData?.more
            ? <TextLink to={clientFinancePath(client.id, "invoices")}>{tx("See all")}</TextLink> : undefined}>
            {!invoices.currentData ? <NotAvailable>{invoices.error ? tx("Not available yet") : "…"}</NotAvailable>
              : shownInvoices.length === 0 ? <NotAvailable>{tx("No invoice yet")}</NotAvailable> : (
                <div className="rounded-xl border border-line px-1.5 pb-2 pt-1.5">
                  <div className={cn(COLS, "border-b border-line px-4 py-2.5 text-[12px] font-medium text-t3 ar:text-[12.5px]")}>
                    {head(tx("Invoice"))}{head(tx("For"))}{head(tx("Due"))}{head(tx("Amount"))}{head(tx("Status"))}<span />
                  </div>
                  <div className="flex flex-col gap-0.5 pt-1">
                    {shownInvoices.map((invoice) => (
                      <div key={invoice.id} className={cn(COLS, "min-h-[46px] items-center rounded-[10px] px-4", invoice.status === "overdue" && "bg-brand-soft")}>
                        <Mono className="truncate text-[12.5px] font-medium text-t1">{numberOf(invoice)}</Mono>
                        <span className="text-[13.5px] text-t2">{kinds(invoice)}</span>
                        <span className="font-mono text-[11.5px] text-t3">{invoice.due_on ? formatDayIn(invoice.due_on, language) : "—"}</span>
                        {invoice.total_minor === null
                          ? <span className="text-[12.5px] text-t3">{invoice.commission === "hidden" ? tx("Hidden for your role") : "—"}</span>
                          : <Amount minor={invoice.total_minor} currency={invoice.currency} {...SMALL} />}
                        <div><StatusBadge tone={STATUS_TONE[invoice.status]} dot>{tx(STATUS_WORD[invoice.status])}</StatusBadge></div>
                        <div className="flex justify-end">
                          <DropdownMenu>
                            <DropdownMenuTrigger asChild>
                              <Button variant="ghost" size="icon" aria-label={`${tx("Actions")} ${numberOf(invoice)}`} className="size-6">
                                <MoreHorizontal aria-hidden="true" strokeWidth={1.75} className="size-3.5" />
                              </Button>
                            </DropdownMenuTrigger>
                            <DropdownMenuContent align="end">
                              <DropdownMenuItem onSelect={() => setOpened(invoice.id)}>{tx("View invoice")}</DropdownMenuItem>
                            </DropdownMenuContent>
                          </DropdownMenu>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
          </Card>
        )}
      </div>
      <div className="flex min-w-0 flex-col gap-5">
        {readsFinance && (
          <section aria-label={tx("Revenue share")} className="rounded-xl border border-line px-[18px]">
            <Stat
              label={share ? `${tx("Revenue share")} · ${formatMonthIn(share.invoice.period, language)}` : tx("Revenue share")}
              value={<Amount minor={share?.minor} currency={share?.invoice.currency ?? currency} {...BIG} />}
              sub={share ? (share.minor === null ? tx("Hidden for your role") : `${numberOf(share.invoice)} · ${tx(STATUS_WORD[share.invoice.status])}`) : invoices.currentData ? tx("No revenue share line yet") : "…"} />
          </section>
        )}
        {readsFinance && (
          <Card title={tx("Contract")} action={<TextLink to={clientContractsPath(client.id)}>{tx("Contract details")}</TextLink>}>
            {!contracts.currentData ? <NotAvailable>{contracts.error ? tx("Not available yet") : "…"}</NotAvailable>
              : !newest || !version ? <NotAvailable>{tx("No contract yet")}</NotAvailable>
                : <ContractRows contract={newest} version={version} days={days} />}
          </Card>
        )}
        {readsPayments && (
          <Card title={tx("Payments")} action={canRecord && payments.currentData ? (
            <RecordPaymentDialog clientId={client.id} currency={paymentRows[0]?.currency ?? currency ?? ""}
              trigger={<Button variant="secondary" size="compact"><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Record payment · rule")}</Button>} />
          ) : undefined}>
            {!payments.currentData ? <NotAvailable>{payments.error ? tx("Not available yet") : "…"}</NotAvailable>
              : shownPayments.length === 0 ? <NotAvailable>{tx("No payment yet")}</NotAvailable> : (
                <div className="flex flex-col gap-3.5">
                  {shownPayments.map((row) => <PaymentRow key={row.id} row={row} />)}
                  {(paymentRows.length > SHOWN_PAYMENTS || payments.currentData.more) && (
                    <div><TextLink to={clientFinancePath(client.id, "payments")}>{tx("See all")}</TextLink></div>
                  )}
                </div>
              )}
          </Card>
        )}
      </div>
      {opened && <InvoiceDetail id={opened} canManage={canManage} close={() => setOpened(null)} />}
    </div>
  );
}

function PaymentRow({ row }: { row: Payment }) {
  const tx = useBoardText();
  const { language } = useT();
  const mark = row.reversed_by ? tx("Reversed") : row.kind === "refund" ? tx("Refund") : row.kind === "reversal" ? tx("Reversal") : null;
  return (
    <div className="flex items-center gap-3">
      <span className={cn("flex size-8 shrink-0 items-center justify-center rounded-[9px]", row.kind === "payment" && !row.reversed_by ? "bg-ok-tint" : "bg-soft")}>
        <Landmark aria-hidden="true" strokeWidth={1.75} className={cn("size-3.5", row.kind === "payment" && !row.reversed_by ? "text-ok-text" : "text-t2")} />
      </span>
      <div className="flex min-w-0 flex-col gap-0.5">
        <Amount minor={row.amount_minor} currency={row.currency} num="font-mono text-[12.5px] font-medium text-t1" unit="text-[12.5px] text-t2" />
        <span className="flex items-center gap-1.5 text-[12px] text-t3">{tx(METHOD_WORD[row.method] ?? "Other")}{mark && <StatusBadge>{mark}</StatusBadge>}</span>
      </div>
      <span className="ms-auto font-mono text-[11.5px] text-t3">{formatDayIn(row.received_on, language)}</span>
    </div>
  );
}

/** The contract's rows: its plan, the upfront amount, the revenue share it earns, its payment terms and the signing day. */
function ContractRows({ contract, version, days }: { contract: Contract; version: ContractVersion; days: (count: number) => string }) {
  const tx = useBoardText();
  const { language } = useT();
  const terms = version.commission_terms;
  const hidden = contract.commission === "hidden";
  const uses = terms ? modelUses(terms.model) : null;
  const model = terms ? tx(MODEL_TEXT[terms.model] ?? terms.model) : "";
  const figure = terms && !hidden && uses
    ? uses.minimum && terms.model === "flat" ? formatMinor(terms.minimum_minor ?? null, terms.currency)
      : uses.rate && terms.model !== "student_band" ? (terms.rate_bp == null ? "—" : `${rateText(terms.rate_bp)}%`) : null
    : null;
  return (
    <div className="flex flex-col">
      <Row first label={tx("Package")}><StatusBadge>{version.plan}</StatusBadge></Row>
      <Row label={tx("Upfront")}><Amount minor={version.base_fee_minor} currency={version.currency} {...{ num: "font-mono text-[12px] font-medium text-t1", unit: "text-[12px] text-t2" }} /></Row>
      <Row label={tx("Revenue share")}>
        {!terms ? <StatusBadge>{tx("No revenue share")}</StatusBadge> : (
          <span className="inline-flex flex-wrap items-center gap-2">
            {figure && figure !== "—" && <Mono className="text-[12px] font-medium text-t1 [direction:ltr] [unicode-bidi:isolate]">{figure}</Mono>}
            <StatusBadge>{model}</StatusBadge>
            {hidden && <span className="text-[12px] text-t3">{tx("Hidden for your role")}</span>}
            {!hidden && !terms.has_rate && <StatusBadge tone="warn">{tx("Rate not set")}</StatusBadge>}
          </span>
        )}
      </Row>
      {version.payment_terms_days !== null && <Row label={tx("Payment terms")}><span className="text-[12px] text-t3">{days(version.payment_terms_days)}</span></Row>}
      {version.signed_on && <Row label={tx("Signed")}><span className="font-mono text-[12px] text-t3">{formatDayIn(version.signed_on, language)}</span></Row>}
    </div>
  );
}
