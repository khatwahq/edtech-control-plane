import { MoreHorizontal, Landmark, Plus, TriangleAlert } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { financeReaders, paymentReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { QueryError } from "@/components/ui/query-error";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { versionOn } from "@/features/finance/contracts";
import {
  type Contract, type ContractVersion, type Invoice, type Payment, useGetClientPaymentsQuery, useGetContractsQuery, useGetHubMoneyQuery, useGetInvoicesQuery,
} from "@/features/finance/financeApi";
import { MODEL_TEXT, formatAxis, modelUses, rateText } from "@/features/finance/format";
import { InvoiceDetail } from "@/features/finance/Invoices";
import { NewContractDialog, NewVersionDialog } from "@/features/finance/ContractDialogs";
import { ClassifyDialog, RecordPaymentDialog, ReverseDialog } from "@/features/finance/Payments";
import { netPaid, overdueOf, upfrontOf } from "@/features/finance/moneyTotals";
import { cairoToday, formatDayIn, formatDayShortIn, formatMonthNameIn } from "@/lib/datetime";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";
import { Money, Mono } from "@/pages/designV2/Board";
import { useBoardText } from "@/pages/designV2/useBoardText";

import type { ClientDetail } from "../fleetApi";
import { Card, Cut, NotAvailable, PackageBadge, Row, Stat, StatStrip } from "./parts";

const SHOWN_INVOICES = 10;
const SHOWN_PAYMENTS = 8;
const COLS = "grid grid-cols-[124px_minmax(0,1.4fr)_84px_136px_110px_24px] gap-x-4";
/** The board draws the Arabic unit nearly as big as the number: 24 px, no letter-spacing. */
const BIG = { num: "font-sans", unit: "text-[24px] leading-[1.22] tracking-normal" };
const SMALL = { num: "font-mono text-[12.5px] font-medium text-t1", unit: "text-[11px] font-medium text-t1" };
const plus = <Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />;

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

/** What the board draws but nothing backs yet: in its place, disabled, with a short "Soon" tooltip. */
function Soon({ children }: { children: ReactNode }) {
  const tx = useBoardText();
  return (
    <TooltipProvider delayDuration={150}>
      <Tooltip content={tx("Soon")}><span tabIndex={0} className="inline-flex">{children}</span></Tooltip>
    </TooltipProvider>
  );
}

const STATUS_WORD: Record<Invoice["status"], string> = { draft: "Draft", issued: "Open · state", overdue: "Overdue · state", void: "Void" };
const KIND_WORD: Record<string, string> = { base_fee: "Base fee", commission: "Support share", adjustment: "Adjustment" };
const METHOD_WORD: Record<string, string> = { bank_transfer: "Bank transfer", instapay: "InstaPay", wallet: "Mobile wallet", cash: "Cash", other: "Other" };
const SHARE_REASON: Record<string, string> = {
  report_missing: "No sales report yet", not_reconciled: "Sales not matched yet", no_contract: "No contract yet",
  rate_not_set: "Rate not set", no_terms: "Rate not set", negotiated_band_without_rate: "Rate not set",
};

/** The Money tab's data: only what this person's permissions let them read is asked for. */
function useMoneyData(clientId: string) {
  const me = useMe();
  const readsFinance = financeReaders.some((key) => hasPermission(me, key)); // contract, plan and invoices
  const readsPayments = paymentReaders.some((key) => hasPermission(me, key));
  const readsHub = hasPermission(me, "finance.view"); // the revenue share (the API also wants sales.view and business metrics)
  const contracts = useGetContractsQuery({ client: clientId }, { skip: !readsFinance });
  const invoices = useGetInvoicesQuery({ client: clientId }, { skip: !readsFinance });
  const payments = useGetClientPaymentsQuery(clientId, { skip: !readsPayments });
  const hub = useGetHubMoneyQuery(clientId, { skip: !readsHub });
  const contractRows = contracts.currentData?.results ?? [];
  const newest = [...contractRows].sort((a, b) => (b.versions[0]?.starts_on ?? "").localeCompare(a.versions[0]?.starts_on ?? ""))[0];
  const version = newest ? versionOn(newest, cairoToday()) : undefined;
  const invoiceRows = [...(invoices.currentData?.results ?? [])].sort((a, b) => b.period.localeCompare(a.period) || (b.number ?? "").localeCompare(a.number ?? ""));
  const paymentRows = payments.currentData?.results ?? [];
  // the currency of the contract in force, else of what was paid or invoiced (never a rate between two)
  const currency = newest?.versions.at(-1)?.currency ?? paymentRows[0]?.currency ?? invoiceRows[0]?.currency ?? null;
  return { me, readsFinance, readsPayments, readsHub, contracts, invoices, payments, hub, contractRows, newest, version, invoiceRows, paymentRows, currency };
}

/** The header's two buttons on this tab, as the board draws them: New invoice (nothing backs it yet) and Record payment. */
export function MoneyActions({ client }: { client: ClientDetail }) {
  const tx = useBoardText();
  const data = useMoneyData(client.id);
  const canRecord = hasPermission(data.me, "finance.record_payment");
  const record = <Button disabled={!canRecord}>{tx("Record payment · rule")}</Button>;
  return (
    <>
      <Soon><Button variant="secondary" disabled>{plus}{tx("New invoice")}</Button></Soon>
      {canRecord
        ? <RecordPaymentDialog clientId={client.id} currency={data.paymentRows[0]?.currency ?? data.currency ?? ""} rows={data.paymentRows} trigger={<Button>{tx("Record payment · rule")}</Button>} />
        : <TooltipProvider delayDuration={150}><Tooltip content={tx("Not allowed for your role")}><span tabIndex={0} className="inline-flex">{record}</span></Tooltip></TooltipProvider>}
    </>
  );
}

/** The Money tab, laid out as the approved board: KPI row, overdue note, invoices; the contract and payments beside. */
export function MoneyTab({ client }: { client: ClientDetail }) {
  const tx = useBoardText();
  const { language } = useT();
  const { me, readsFinance, readsPayments, readsHub, contracts, invoices, payments, hub, contractRows, newest, version, invoiceRows, paymentRows, currency } = useMoneyData(client.id);
  const canManage = hasPermission(me, "finance.manage");
  const canRecord = hasPermission(me, "finance.record_payment");
  // the open invoice is in the address, so a link from Today or an old bookmark opens it
  const [params, setParams] = useSearchParams();
  const opened = readsFinance ? params.get("invoice") : null;
  const setOpened = (id: string | null) => setParams((current) => {
    const next = new URLSearchParams(current);
    if (id) next.set("invoice", id); else next.delete("invoice");
    return next;
  }, { replace: true });
  const hidden = <NotAvailable>{tx("Hidden for your role")}</NotAvailable>;

  const numberOf = (invoice: Invoice) => invoice.number ?? tx("Draft");
  // a day without its year while it is this year, as the board writes them
  const dayText = (day: string) => (day.slice(0, 4) === cairoToday().slice(0, 4) ? formatDayShortIn(day, language) : formatDayIn(day, language));
  const days = (count: number) => {
    if (count === 1) return tx("1 day");
    if (count === 2) return tx("2 days");
    return tx(count >= 3 && count <= 10 ? "{n} days · rule" : "{n} days").replace("{n}", String(count));
  };
  const invoicesWord = (count: number) => (count === 1 ? tx("1 invoice") : count === 2 ? tx("2 invoices") : tx("{n} invoices").replace("{n}", String(count)));
  const moneyText = (minor: number, code: string) => {
    const digits = formatAxis(minor, code).slice(code.length + 1);
    return language === "ar" ? `${digits} ${code === "EGP" ? "ج.م" : code}` : `${code} ${digits}`;
  };

  const upfront = currency ? upfrontOf(contractRows, currency) : null;
  const paid = currency && payments.currentData ? netPaid(paymentRows, currency, payments.currentData.more) : null;
  // the balance is the server's: only upfront payments reduce it, which the payment rows alone must not decide here
  const owed = hub.currentData?.balance.currencies;
  const owedRow = owed?.length === 1 && owed[0]!.currency === currency ? owed[0]! : undefined;
  const balance = owedRow?.balance_minor ?? null;
  const unclassified = owedRow?.unclassified_count
    ? ` · ${tx("{n} not classified ({amount})").replace("{n}", String(owedRow.unclassified_count)).replace("{amount}", moneyText(owedRow.unclassified_net_minor ?? 0, owedRow.currency).replaceAll(" ", "\u00a0"))}` : "";
  const over = owedRow && owedRow.paid_minor < 0 ? ` · ${tx("more was refunded than paid")}` : "";
  const overdue = overdueOf(invoiceRows, currency ?? "");
  const overdueRows = invoiceRows.filter((invoice) => invoice.status === "overdue");
  const share = hub.currentData?.revenue_share;
  const shareShown = share && share.amounts === "shown" ? share : null;
  const settled = balance !== null && balance <= 0;

  const loaded = (ok: boolean, node: ReactNode) => (ok ? node : <span className="text-t3">…</span>);
  const contractsLoaded = Boolean(contracts.currentData) || Boolean(contracts.error);
  const invoicesLoaded = Boolean(invoices.currentData) || Boolean(invoices.error);
  const paymentsLoaded = Boolean(payments.currentData) || Boolean(payments.error);

  const stats: ReactNode[] = [
    // 1. what the contract's upfront value is (never the monthly base fee)
    readsFinance
      ? <Stat key="value" label={tx("Contract value")} value={loaded(contractsLoaded, <Amount minor={contracts.error ? null : upfront} currency={currency} {...BIG} />)}
        sub={!contractsLoaded ? "…" : contracts.error ? tx("Could not load") : !version ? tx("No contract yet") : upfront === null ? tx("Upfront not recorded") : tx(version.plan)} />
      : <Stat key="value" label={tx("Contract value")} value="—" sub={tx("Hidden for your role")} />,
    // 2. what was paid, and what is left of the upfront value
    readsPayments
      ? <Stat key="paid" label={tx("Paid")} value={loaded(paymentsLoaded, <Amount minor={paid?.minor} currency={currency} {...BIG} />)} tone={settled ? "ok" : undefined}
        sub={!paymentsLoaded ? "…" : payments.error ? tx("Could not load") : !paid ? tx("No payment yet") : `${settled ? tx("Upfront · paid in full")
          : balance !== null && currency ? `${tx("Balance")} ${moneyText(balance, currency)}`
            : paid.mixed ? tx("Other currencies left out") : !paid.complete ? tx("Newest 200 payments only") : tx("Payments minus refunds")}${unclassified}${over}`} />
      : <Stat key="paid" label={tx("Paid")} value="—" sub={tx("Hidden for your role")} />,
    // 3. what is overdue
    readsFinance
      ? <Stat key="overdue" label={tx("Overdue")} value={loaded(invoicesLoaded, <Amount minor={invoices.error ? null : overdue.count === 0 ? 0 : overdue.mixed ? null : overdue.minor} currency={currency} {...BIG} />)}
        tone={overdue.count ? "bad" : invoices.error ? undefined : "ok"} sub={!invoicesLoaded ? "…" : invoices.error ? tx("Could not load") : overdue.count ? `${invoicesWord(overdue.count)} · ${days(overdue.days)}` : tx("No overdue invoice")} />
      : <Stat key="overdue" label={tx("Overdue")} value="—" sub={tx("Hidden for your role")} />,
    // 4. the board's "Support share" card: this month's revenue share (owner-approved, never part of the balance)
    <Stat key="share" label={shareShown ? `${tx("Support share")} · ${formatMonthNameIn(shareShown.period, language)}` : tx("Support share")}
      value={!readsHub ? "—" : loaded(Boolean(hub.currentData) || Boolean(hub.error), <Amount minor={shareShown?.due_minor} currency={shareShown?.currency} {...BIG} />)}
      sub={!readsHub || (hub.currentData && !shareShown) ? tx("Hidden for your role") : hub.error ? tx("Could not load") : !shareShown ? "…"
        : shareShown.due_minor !== null ? (shareShown.order_count == null ? tx("On paid sales") : tx("Paid orders: {n}").replace("{n}", String(shareShown.order_count))) : tx(SHARE_REASON[shareShown.reasons[0] ?? ""] ?? "Not available yet")} />,
  ];

  const banner = overdueRows.length === 0 ? null : `${overdueRows.length === 1
    ? tx("{number} is {days} overdue.").replace("{number}", numberOf(overdueRows[0]!)).replace("{days}", days(overdueRows[0]!.days_overdue))
    : tx("{count} invoices are overdue. The oldest is {days} late.").replace("{count}", String(overdueRows.length)).replace("{days}", days(overdue.days))} ${tx("A reminder can go out on WhatsApp from here. Nothing is sent until you press the button.")}`;

  const kinds = (invoice: Invoice) => {
    const present = ["base_fee", "commission", "adjustment"].filter((kind) => invoice.lines.some((line) => line.kind === kind));
    return [present.map((kind) => tx(KIND_WORD[kind]!)).join(" + "), formatMonthNameIn(invoice.period, language)].filter(Boolean).join(" · ");
  };
  /** Payments are not linked to invoices (a purpose field is to come): an issued invoice of a contract paid in full is not shown as waiting. */
  const chip = (invoice: Invoice): [BadgeTone, string] =>
    invoice.status === "issued" ? (settled ? ["neutral", tx("Issued")] : ["warn", tx("Open · state")]) : [invoice.status === "overdue" ? "bad" : "neutral", tx(STATUS_WORD[invoice.status])];
  const head = (label: string) => <div>{label}</div>;
  const errors = [
    contracts.error && <QueryError key="c" title={tx("Could not load this client's contracts")} error={contracts.error} retry={contracts.refetch} />,
    invoices.error && <QueryError key="i" title={tx("Could not load this client's invoices")} error={invoices.error} retry={invoices.refetch} />,
    payments.error && <QueryError key="p" title={tx("Could not load this client's payments")} error={payments.error} retry={payments.refetch} />,
  ].filter(Boolean);

  const shownInvoices = invoiceRows.slice(0, SHOWN_INVOICES);
  const shownPayments = paymentRows.slice(0, SHOWN_PAYMENTS);
  return (
    <div className="grid grid-cols-1 items-start gap-6 min-[1360px]:grid-cols-[minmax(0,1fr)_340px]">
      <div className="flex min-w-0 flex-col gap-5">
        {errors}
        <StatStrip>{stats}</StatStrip>
        {banner && (
          <div role="status" className="flex items-start gap-2.5 rounded-lg bg-warn-tint px-3.5 py-3 text-meta leading-[1.65] text-warn-text">
            <TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 shrink-0" /><span>{banner}</span>
          </div>
        )}
        <Card title={tx("Invoices")} action={<Soon><Button variant="secondary" size="compact" disabled>{plus}{tx("New invoice")}</Button></Soon>}>
          {!readsFinance ? hidden : !invoices.currentData ? <NotAvailable>{invoices.error ? tx("Could not load") : "…"}</NotAvailable> : (
            <div className="overflow-x-auto rounded-xl border border-line px-1.5 pb-2 pt-1.5"><div className="min-w-[720px]">
              <div className={cn(COLS, "border-b border-line px-4 py-2.5 text-[12px] font-medium text-t3")}>
                {head(tx("Invoice"))}{head(tx("For"))}{head(tx("Due"))}{head(tx("Amount"))}{head(tx("Status"))}<span />
              </div>
              <div className="flex flex-col gap-0.5 pt-1">
                {shownInvoices.length === 0 && <div className="px-4 py-3"><NotAvailable>{tx("No invoice yet")}</NotAvailable></div>}
                {shownInvoices.map((invoice) => {
                  const [tone, word] = chip(invoice);
                  return (
                    <div key={invoice.id} className={cn(COLS, "min-h-[46px] items-center rounded-lg px-4", invoice.status === "overdue" && "bg-brand-soft")}>
                      <Cut className="text-[12.5px] font-medium text-t1">{numberOf(invoice)}</Cut>
                      <span className="text-[13.5px] text-t2">{kinds(invoice)}</span>
                      <span className="font-mono text-[11.5px] text-t3">{invoice.due_on ? dayText(invoice.due_on) : "—"}</span>
                      {invoice.total_minor === null
                        ? <span className="text-[12.5px] text-t3">{invoice.commission === "hidden" ? tx("Hidden for your role") : "—"}</span>
                        : <Amount minor={invoice.total_minor} currency={invoice.currency} {...SMALL} />}
                      <div><StatusBadge className="h-[22px]" tone={tone} dot>{word}</StatusBadge></div>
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
                  );
                })}
              </div>
            </div></div>
          )}
        </Card>
      </div>
      <div className="grid min-w-0 grid-cols-1 items-start gap-5 min-[900px]:grid-cols-2 min-[1360px]:grid-cols-1">
        <Card title={tx("Contract")} action={!canManage || !contracts.currentData ? undefined : newest
          ? <NewVersionDialog contract={newest} trigger={<Button variant="secondary" size="compact">{tx("New version")}</Button>} />
          : <NewContractDialog clientId={client.id} clientName={client.name} trigger={<Button variant="secondary" size="compact">{plus}{tx("New contract")}</Button>} />}>
          {!readsFinance ? hidden : !contracts.currentData ? <NotAvailable>{contracts.error ? tx("Could not load") : "…"}</NotAvailable>
            : !version ? <NotAvailable>{tx("No contract yet")}</NotAvailable>
              : <ContractRows version={version} upfront={upfront} contract={contractRows.find((row) => row.versions.some((entry) => entry.id === version.id))!} />}
          {readsFinance && newest && <Link to={`/finance/contracts/${encodeURIComponent(client.id)}?tab=contract`} className="text-[12.5px] font-medium text-primary-text hover:underline">{tx("All terms and versions")}</Link>}
        </Card>
        <Card title={tx("Payments")} action={canRecord && payments.currentData ? (
          <RecordPaymentDialog clientId={client.id} currency={paymentRows[0]?.currency ?? currency ?? ""}
            rows={paymentRows} trigger={<Button variant="secondary" size="compact">{plus}{tx("Record payment · rule")}</Button>} />
        ) : (
          <TooltipProvider delayDuration={150}><Tooltip content={tx("Not allowed for your role")}>
            <span tabIndex={0} className="inline-flex"><Button variant="secondary" size="compact" disabled>{plus}{tx("Record payment · rule")}</Button></span>
          </Tooltip></TooltipProvider>
        )}>
          {!readsPayments ? hidden : !payments.currentData ? <NotAvailable>{payments.error ? tx("Could not load") : "…"}</NotAvailable>
            : shownPayments.length === 0 ? <NotAvailable>{tx("No payment yet")}</NotAvailable> : (
              <div className="flex flex-col gap-3.5">
                {shownPayments.map((row) => <PaymentRow key={row.id} row={row} dayText={dayText} canRecord={canRecord} />)}
              </div>
            )}
        </Card>
      </div>
      {opened && <InvoiceDetail id={opened} canManage={canManage} close={() => setOpened(null)} />}
    </div>
  );
}

const PURPOSE_WORD: Record<string, string> = { upfront: "Upfront", revenue_share: "Support share", other: "Other" };

function PaymentRow({ row, dayText, canRecord }: { row: Payment; dayText: (day: string) => string; canRecord: boolean }) {
  const tx = useBoardText();
  const [action, setAction] = useState<"classify" | "reverse" | null>(null);
  const live = row.kind !== "reversal" && !row.reversed_by;
  const mark = row.reversed_by ? tx("Reversed") : row.kind === "refund" ? tx("Refund") : row.kind === "reversal" ? tx("Reversal") : null;
  const plain = row.kind === "payment" && !row.reversed_by;
  return (
    <div className="flex min-h-[44px] items-center gap-3">
      <span className={cn("flex size-8 shrink-0 items-center justify-center rounded-[9px]", plain ? "bg-ok-tint" : "bg-soft")}>
        <Landmark aria-hidden="true" strokeWidth={1.75} className={cn("size-3.5", plain ? "text-ok-text" : "text-t2")} />
      </span>
      <div className="flex min-w-0 flex-col gap-0.5">
        <Amount minor={row.amount_minor} currency={row.currency} num="font-mono text-[13px] font-medium text-t1" unit="text-[11px] font-medium text-t1" />
        {row.converted && row.converted.currency !== row.currency && <Amount minor={row.converted.amount_minor} currency={row.converted.currency} num="font-mono text-[11.5px] text-t3" unit="text-[11px] text-t3" />}
        <span className="flex items-center gap-1.5 text-[12px] text-t3">{[tx(METHOD_WORD[row.method] ?? "Other"), row.purpose && live ? tx(PURPOSE_WORD[row.purpose] ?? "Other") : null].filter(Boolean).join(" · ")}{live && !row.purpose && <StatusBadge className="h-[22px]" tone="warn">{tx("Not classified")}</StatusBadge>}{mark && <StatusBadge className="h-[22px]">{mark}</StatusBadge>}</span>
      </div>
      <span className="ms-auto whitespace-nowrap font-mono text-[11.5px] text-t3">{dayText(row.received_on)}</span>
      {canRecord && live && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon" aria-label={`${tx("Actions")} ${dayText(row.received_on)}`} className="-me-1.5 size-6 shrink-0">
              <MoreHorizontal aria-hidden="true" strokeWidth={1.75} className="size-3.5" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onSelect={() => setAction("classify")}>{tx(row.purpose ? "Change what it is for" : "Classify")}</DropdownMenuItem>
            <DropdownMenuItem className="text-bad" onSelect={() => setAction("reverse")}>{tx("Reverse")}</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      )}
      {action === "classify" && <ClassifyDialog payment={row} close={() => setAction(null)} />}
      {action === "reverse" && <ReverseDialog payment={row} close={() => setAction(null)} />}
    </div>
  );
}

/** The board's contract rows: package, upfront, the share it earns, the next statement (nothing backs it yet) and the signing day. */
function ContractRows({ contract, version, upfront }: { contract: Contract; version: ContractVersion; upfront: number | null }) {
  const tx = useBoardText();
  const { language } = useT();
  const terms = version.commission_terms;
  const hidden = contract.commission === "hidden";
  const uses = terms ? modelUses(terms.model) : null;
  const model = terms ? tx(MODEL_TEXT[terms.model] ?? terms.model) : "";
  const figure = terms && !hidden && uses && uses.rate && terms.model !== "student_band" && terms.rate_bp != null ? `${rateText(terms.rate_bp)}%` : null;
  const perOrder = uses?.perOrder && !hidden ? terms!.per_order_minor : null;
  return (
    <div className="flex flex-col">
      <Row first label={tx("Package")}><PackageBadge>{tx(version.plan)}</PackageBadge></Row>
      <Row label={tx("Upfront")}><Amount minor={upfront} currency={version.currency} num="font-mono text-[12.5px] font-medium text-t1" unit="text-[11px] font-medium text-t1" /></Row>
      <Row label={tx("Support share")}>
        {!terms ? <StatusBadge className="h-[22px]">{tx("No revenue share")}</StatusBadge> : (
          <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-1 py-2">
            {figure && <Mono className="text-[12.5px] font-medium text-t1 [direction:ltr] [unicode-bidi:isolate]">{figure}</Mono>}
            {perOrder != null && <Amount minor={perOrder} currency={terms.currency} num="font-mono text-[12.5px] font-medium text-t1" unit="text-[11px] font-medium text-t1" />}
            <StatusBadge className="h-[22px]">{model}</StatusBadge>
            {hidden && <span className="text-[12px] text-t3">{tx("Hidden for your role")}</span>}
            {!hidden && !terms.has_rate && <StatusBadge className="h-[22px]" tone="warn">{tx(uses?.perOrder ? "Amount not set" : "Rate not set")}</StatusBadge>}
          </span>
        )}
      </Row>
      <Row label={tx("Next statement")}><Soon><span className="font-mono text-[12px] text-t3">—</span></Soon></Row>
      <Row label={tx("Signed")}><span className="font-mono text-[12px] text-t3">{version.signed_on ? formatDayIn(version.signed_on, language) : "—"}</span></Row>
    </div>
  );
}
