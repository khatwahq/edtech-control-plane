import {
  Ban, FileMinus2, Lock, Mail, ReceiptText, RefreshCw, Send, SlidersHorizontal,
} from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { toast } from "sonner";

import { ViewButton } from "@/components/crm/ViewButton";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Day } from "@/components/ui/day";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, FormError } from "@/components/ui/field";
import { SegmentField, SheetBody, SheetFooter, SheetForm, SheetFrame } from "@/components/ui/form-sheet";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { LabeledSelect } from "@/components/ui/select-field";
import { Spinner } from "@/components/ui/spinner";
import { PHONE_CELL, PHONE_LABEL } from "@/components/crm/stickyColumn";
import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { fieldErrors } from "@/lib/api/errorMessages";
import { useT } from "@/i18n";
import { formatExactIn } from "@/lib/datetime";
import type { ApiError } from "@/lib/api/errors";
import { FINANCE_SETTINGS_PATH } from "@/components/layout/navigation";
import { useNarrow } from "@/lib/useNarrow";

import {
  INVOICE_STATUS_TEXT, LINE_KIND_TEXT, VOID_REASON_TEXT, errorCode, invoiceErrorText, labelOf, sendErrorText,
} from "./codes";
import {
  type Invoice, type InvoiceSend, type InvoiceStatus, type Recipient, type VoidReason, useAdjustInvoiceMutation, useCreditInvoiceMutation,
  useGetInvoiceQuery, useGetInvoiceRecipientsQuery, useGetInvoicesQuery, useIssueInvoiceMutation, useSendInvoiceMutation,
  useRebuildInvoiceMutation, useVoidInvoiceMutation,
} from "./financeApi";
import { parseAmount, short } from "./format";
import { type FinanceText, useFinanceText } from "./text";

const STATUS_BADGE: Record<InvoiceStatus, BadgeTone> = {
  draft: "neutral", issued: "warn", overdue: "bad", void: "neutral",
};

export function InvoiceStatusBadge({ status }: { status: InvoiceStatus }) {
  const { tx } = useFinanceText();
  return <StatusBadge dot tone={STATUS_BADGE[status] ?? "neutral"}>{tx(labelOf(INVOICE_STATUS_TEXT, status))}</StatusBadge>;
}

/** One fact of an invoice: its label (12 px), the value under it. */
function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <li className="flex min-w-0 flex-col gap-0.5">
      <span className="text-[12px] text-t3">{label}</span>
      <span className="text-[13px] font-medium text-t1">{children}</span>
    </li>
  );
}

const HIDDEN = "Hidden: commission";

/** An invoice's small tables on a phone: less padding and words that wrap, so the Amount shows without a sideways scroll. */
const PHONE_TABLE = "[&_th]:h-8 [&_th]:px-2.5 [&_th]:py-0 [&_th]:text-[12px] [&_th]:text-t3 [&_td]:px-2.5 [&_td]:py-2.5 [&_td]:text-[13px] max-[480px]:[&_td]:px-1.5 max-[480px]:[&_th]:px-1.5 w-full! max-[480px]:[&_td:not(.tabular-nums)]:whitespace-normal [&_td]:whitespace-normal [&_td]:px-2 [&_td:last-child]:whitespace-nowrap [&_th]:px-2";

/** An amount as the API gave it: null is a value the reader may not see (the commission's), never computed here. */
function useAmount() {
  const { tx, money } = useFinanceText();
  return (minor: number | null, currency: string, hidden: boolean) => (minor === null && hidden ? tx(HIDDEN) : money(minor, currency));
}

function numberText(invoice: Pick<Invoice, "number">): string {
  return invoice.number ?? "Draft";
}

/**
 * The Invoices tab of a client's finance page (the Deal CRM's lead tabs; its list as the CRM's installments table):
 * each invoice with its number (or Draft), month, dates, status, total and days overdue. The total of an invoice with a
 * commission line is hidden without clients.business_metrics, as the API sends it. View opens the invoice, whose id
 * is kept in the address (`?tab=invoices&invoice=<id>`).
 */
export function InvoicesTab({ clientId, canManage }: { clientId: string; canManage: boolean }) {
  const { tx, month } = useFinanceText();
  // On a phone the Total is the 2nd column (after the number), so it shows without scrolling; on a desktop it keeps its place.
  const narrow = useNarrow();
  const amount = useAmount();
  const invoices = useGetInvoicesQuery({ client: clientId });
  const [params, setParams] = useSearchParams();
  const open = params.get("invoice");
  const rows = invoices.currentData?.results ?? [];

  const show = (id: string | null) =>
    setParams((current) => {
      const next = new URLSearchParams(current);
      if (id) next.set("invoice", id);
      else next.delete("invoice");
      return next;
    });

  let body: ReactNode;
  if (invoices.error) body = <QueryError title={tx("Could not load this client's invoices")} error={invoices.error} retry={invoices.refetch} />;
  else if (!invoices.currentData) body = <Spinner />;
  else if (!rows.length) {
    body = <EmptyState icon={ReceiptText} title={tx("No invoice yet")} description={tx("A draft appears here once the month's invoice is built (on the 3rd).")} />;
  } else {
    body = (
      <div className="overflow-x-auto">
        <Table aria-label={tx("Invoices")}>
          <TableHeader>
            <TableRow>
              <TableHead className={PHONE_CELL}>{tx("Number")}</TableHead>{narrow && <TableHead className={PHONE_CELL}>{tx("Total")}</TableHead>}
              <TableHead>{tx("Month")}</TableHead><TableHead>{tx("Issued on")}</TableHead><TableHead>{tx("Due on")}</TableHead>
              <TableHead>{tx("Status")}</TableHead>{!narrow && <TableHead>{tx("Total")}</TableHead>}<TableHead>{tx("Days overdue")}</TableHead>
              <TableHead><span className="sr-only">{tx("Open")}</span></TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((invoice) => (
              <TableRow key={invoice.id}>
                <TableCell className={`whitespace-nowrap font-medium ${PHONE_CELL}`}><span className={PHONE_LABEL} title={tx(numberText(invoice))}>{tx(numberText(invoice))}</span></TableCell>
                {narrow && <TableCell className={`whitespace-nowrap tabular-nums ${PHONE_CELL}`}>{amount(invoice.total_minor, invoice.currency, invoice.commission === "hidden")}</TableCell>}
                <TableCell className="whitespace-nowrap">{month(invoice.period)}</TableCell>
                <TableCell className="whitespace-nowrap"><Day value={invoice.issued_on} /></TableCell>
                <TableCell className="whitespace-nowrap"><Day value={invoice.due_on} /></TableCell>
                <TableCell><InvoiceStatusBadge status={invoice.status} /></TableCell>
                {!narrow && <TableCell className="whitespace-nowrap tabular-nums">{amount(invoice.total_minor, invoice.currency, invoice.commission === "hidden")}</TableCell>}
                <TableCell className="tabular-nums">{invoice.status === "overdue" ? invoice.days_overdue : "—"}</TableCell>
                <TableCell><ViewButton onClick={() => show(invoice.id)} /></TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {invoices.currentData.more && <p className="mt-3 text-[12.5px] leading-[1.65] text-t3">{tx("The newest 200 invoices are shown.")}</p>}
      </div>
    );
  }
  return (
    <>
      {body}
      {open && <InvoiceDetail id={open} canManage={canManage} close={() => show(null)} />}
    </>
  );
}

/** The issued content (design/finance.md §4.3), as the snapshot text holds it; only what the page shows is read. */
interface Snapshot {
  number?: string;
  issued_on?: string;
  due_on?: string;
  payment_terms_days?: number;
  client?: { name?: string };
  contract?: { version?: number };
  period?: string;
  currency?: string;
  lines?: { kind?: string; description?: string; amount_minor?: number; basis?: Record<string, unknown> | null }[];
  subtotal_minor?: number;
  total_minor?: number;
}

function readSnapshot(text: string): Snapshot | null {
  try {
    const value: unknown = JSON.parse(text);
    return typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Snapshot) : null;
  } catch {
    return null;
  }
}

function whole(value: unknown): number | null {
  return typeof value === "number" && Number.isSafeInteger(value) ? value : null;
}

/** The invoice as issued: the snapshot, never the live rows, so a later change to the client does not change it. */
function IssuedDocument({ content, sha }: { content: string; sha: string | null }) {
  const { tx, money, month } = useFinanceText();
  const doc = readSnapshot(content);
  if (!doc) return <FormError message={tx("The issued content could not be read. Nothing has changed on the server.")} />;
  const currency = typeof doc.currency === "string" ? doc.currency : "";
  return (
    <section aria-labelledby="issued-doc" className="rounded-lg border border-line p-4 space-y-3">
      <div className="flex flex-wrap items-baseline gap-2">
        <h3 id="issued-doc" className="m-0 text-[13px] font-semibold text-t1">{tx("As issued")}</h3>
        {sha && <span className="text-xs text-t3">{tx("SHA-256 {hash}…, recorded in the audit log", { hash: short(sha) })}</span>}
      </div>
      <ul className="m-0 grid list-none grid-cols-2 gap-x-6 gap-y-3.5 p-0 sm:grid-cols-3" aria-label={tx("Issued details")}>
        <Fact label={tx("Number")}>{doc.number ?? "—"}</Fact>
        <Fact label={tx("Client")}>{doc.client?.name ?? "—"}</Fact>
        <Fact label={tx("Issued on")}><Day value={doc.issued_on ?? null} /></Fact>
        <Fact label={tx("Due on")}><Day value={doc.due_on ?? null} /></Fact>
        <Fact label={tx("Month")}>{doc.period ? month(doc.period) : "—"}</Fact>
        <Fact label={tx("Contract version")}>{doc.contract?.version ? `v${doc.contract.version}` : "—"}</Fact>
      </ul>
      <Table aria-label={tx("Issued lines")} className={PHONE_TABLE}>
        <TableHeader><TableRow><TableHead>{tx("Line")}</TableHead><TableHead>{tx("Description")}</TableHead><TableHead className="text-end">{tx("Amount")}</TableHead></TableRow></TableHeader>
        <TableBody>
          {(Array.isArray(doc.lines) ? doc.lines : []).map((line, index) => (
            <TableRow key={index}>
              <TableCell className="whitespace-nowrap">{tx(labelOf(LINE_KIND_TEXT, line.kind))}</TableCell>
              <TableCell><span dir="auto">{line.description ?? "—"}</span><PerOrder basis={line.basis} amount={line.amount_minor} currency={currency} /></TableCell>
              <TableCell className="whitespace-nowrap text-end tabular-nums">{money(whole(line.amount_minor), currency)}</TableCell>
            </TableRow>
          ))}
          <TableRow>
            <TableCell colSpan={2} className="font-medium">{tx("Total")}</TableCell>
            <TableCell className="whitespace-nowrap text-end font-medium tabular-nums">{money(whole(doc.total_minor), currency)}</TableCell>
          </TableRow>
        </TableBody>
      </Table>
    </section>
  );
}

/** How a fixed amount per order made a commission line: the orders counted, times the amount; and when a limit changed it. */
function PerOrder({ basis, amount, currency }: { basis?: Record<string, unknown> | null; amount?: number | null; currency: string }) {
  const { tx, money } = useFinanceText();
  if (basis?.model !== "per_order") return null;
  const { order_count: count, per_order_minor: each } = basis;
  if (!Number.isSafeInteger(count) || !Number.isSafeInteger(each)) return null;
  const sum = tx(count === 1 ? "1 paid order × {amount}" : "{n} paid orders × {amount}", { n: count as number, amount: money(each as number, currency) });
  const limited = amount != null && amount !== (count as number) * (each as number);
  return <span className="block text-[12px] text-t3">{limited ? `${sum} · ${tx("changed by the month's minimum or cap")}` : sum}</span>;
}

/** The invoice's own lines (a draft's, or an issued one's read without the business numbers): commission hidden. */
function Lines({ invoice }: { invoice: Invoice }) {
  const { tx, money } = useFinanceText();
  const hidden = invoice.commission === "hidden";
  const amount = useAmount();
  return (
    <section aria-labelledby="invoice-lines" className="space-y-2">
      <h3 id="invoice-lines" className="m-0 text-[13px] font-semibold text-t1">{tx(invoice.status === "draft" ? "Lines" : "Lines (frozen at issue)")}</h3>
      {invoice.lines.length ? (
        <Table aria-label={tx("Lines")} className={PHONE_TABLE}>
          <TableHeader><TableRow><TableHead>{tx("Line")}</TableHead><TableHead>{tx("Description")}</TableHead><TableHead className="text-end">{tx("Amount")}</TableHead></TableRow></TableHeader>
          <TableBody>
            {invoice.lines.map((line) => (
              <TableRow key={line.position}>
                <TableCell className="whitespace-nowrap">{tx(labelOf(LINE_KIND_TEXT, line.kind))}</TableCell>
                <TableCell><span dir="auto">{line.description}</span><PerOrder basis={line.basis} amount={line.amount_minor} currency={invoice.currency} /></TableCell>
                <TableCell className="whitespace-nowrap text-end tabular-nums">
                  {line.amount_minor === null ? tx("Hidden") : money(line.amount_minor, invoice.currency)}
                </TableCell>
              </TableRow>
            ))}
            <TableRow>
              <TableCell colSpan={2} className="font-medium">{tx("Total")}</TableCell>
              <TableCell className="whitespace-nowrap text-end font-medium tabular-nums">{amount(invoice.total_minor, invoice.currency, hidden)}</TableCell>
            </TableRow>
          </TableBody>
        </Table>
      ) : <p className="text-[12.5px] leading-[1.65] text-t3">{tx("No line.")}</p>}
      {hidden && (
        <p className="text-[12.5px] leading-[1.65] text-t3">
          {tx("Commission: hidden. The commission line and the total show the client's sales, which need clients.business_metrics.")}
        </p>
      )}
    </section>
  );
}

/**
 * One invoice (the Deal CRM's installment details dialog): its dates and state, the issued content (the snapshot) or a
 * draft's lines, its credit notes, and, for finance.manage, the actions its state allows. Issue and Credit note are not
 * offered on an invoice whose commission is hidden from the reader: the server refuses them without
 * clients.business_metrics (it would compare against the hidden total).
 */
export function InvoiceDetail({ id, canManage, close }: { id: string; canManage: boolean; close: () => void }) {
  const { tx, month } = useFinanceText();
  const query = useGetInvoiceQuery(id);
  const invoice = query.currentData;
  const hidden = invoice?.commission === "hidden";
  const live = invoice?.status === "issued" || invoice?.status === "overdue";
  // the Send dialog's choices, read only by a sender: finance.manage, and the client's contact permission (else 403)
  const recipients = useGetInvoiceRecipientsQuery(id, { skip: !canManage || !live || hidden });
  return (
    <Dialog open onOpenChange={(next) => { if (!next) close(); }}>
      <SheetFrame title={invoice ? tx("Invoice {number}, {month}", { number: tx(numberText(invoice)), month: month(invoice.period) }) : tx("Invoice")} description={tx("Invoice details")}>
        <SheetBody>
        {query.error ? (
          <QueryError title={tx("Could not load this invoice")} error={query.error} retry={query.refetch} />
        ) : !invoice ? <Spinner /> : (
          <div className="min-w-0 space-y-5">
            <div className="flex flex-wrap items-center gap-2">
              <InvoiceStatusBadge status={invoice.status} />
              {invoice.newer_data && <StatusBadge tone="warn">{tx("Newer data available")}</StatusBadge>}
            </div>
            {canManage && live && !hidden && recipients.currentData?.results.length === 0 && (
              <p className="text-[12.5px] leading-[1.65] text-t3">{tx(NO_RECIPIENT)}</p>
            )}
            <ul aria-label={tx("Invoice details")} className="m-0 grid list-none grid-cols-2 gap-x-6 gap-y-3.5 p-0 sm:grid-cols-3">
              <Fact label={tx("Days billed")}><Day value={invoice.period_start} /> – <Day value={invoice.period_end} /></Fact>
              <Fact label={tx("Issued on")}><Day value={invoice.issued_on} /></Fact>
              <Fact label={tx("Due on")}><Day value={invoice.due_on} /></Fact>
              <Fact label={tx("Payment terms")}>{invoice.payment_terms_days === null ? "—" : tx("{n} days", { n: invoice.payment_terms_days })}</Fact>
              {invoice.status === "overdue" && <Fact label={tx("Days overdue")}>{invoice.days_overdue}</Fact>}
              {invoice.snapshot_sha256 && <Fact label={tx("Snapshot SHA-256")}><bdi dir="ltr">{`${short(invoice.snapshot_sha256)}…`}</bdi></Fact>}
              {invoice.status === "void" && (
                <Fact label={tx("Void")}>
                  {tx(labelOf(VOID_REASON_TEXT, invoice.void_reason_code))}{invoice.void_reason ? `: ${invoice.void_reason}` : ""}
                </Fact>
              )}
            </ul>
            {invoice.commission_notes.length > 0 && (
              <ul aria-label={tx("Commission notes")} className="list-disc ps-5 text-[12.5px] leading-[1.65] text-t3">
                {invoice.commission_notes.map((note) => <li key={note.code}>{Object.hasOwn(MISSING, note.code) && tx(MISSING[note.code]!.why) !== MISSING[note.code]!.why ? tx(MISSING[note.code]!.why) : note.text}</li>)}
              </ul>
            )}
            {invoice.snapshot ? <IssuedDocument content={invoice.snapshot} sha={invoice.snapshot_sha256} /> : <Lines invoice={invoice} />}
            {invoice.status !== "draft" && !invoice.snapshot && !hidden && (
              <p className="text-[12.5px] leading-[1.65] text-t3">{tx("The issued document itself shows with clients.business_metrics.")}</p>
            )}
            <OrderCredits invoice={invoice} />
            <CreditNotes invoice={invoice} />
            <Sends invoice={invoice} recipients={recipients.currentData?.results ?? []} />
          </div>
        )}
        </SheetBody>
        {invoice && (
          <SheetFooter>
            <p className="m-0 flex items-start gap-2.5 text-meta leading-[1.6] text-t2">
              <Lock aria-hidden="true" strokeWidth={1.75} className="mt-1 size-3 flex-none text-t3" />
              <span>{invoice.status === "draft"
                ? tx("A draft can change until it is issued. Issuing gives it its number and freezes it.")
                : tx("An issued invoice never changes: a mistake is voided, or reduced with a credit note.")}</span>
            </p>
            {canManage && (
              <div role="toolbar" aria-label={tx("Invoice actions")} className="flex flex-wrap justify-end gap-2 empty:hidden">
                {invoice.status === "draft" && <AdjustDialog invoice={invoice} />}
                {invoice.status === "draft" && (invoice.newer_data || !hidden) && <IssueDialog invoice={invoice} />}
                {live && !hidden && <CreditDialog invoice={invoice} />}
                {live && !hidden && <SendDialog invoice={invoice} recipients={recipients} />}
                {live && !invoice.credit_notes.length && <VoidDialog invoice={invoice} />}
              </div>
            )}
          </SheetFooter>
        )}
      </SheetFrame>
    </Dialog>
  );
}

const OPEN_CREDIT = "{open} more comes off the client's next invoice by itself.";

/** An invoice that billed orders one by one: what was reversed since, what later invoices gave back, what is still owed. */
function OrderCredits({ invoice }: { invoice: Invoice }) {
  const { tx, money } = useFinanceText();
  const credits = invoice.order_credits;
  if (!credits?.reversed_count) return null;
  const values = {
    n: credits.reversed_count, all: credits.billed_count, given: money(credits.credited_minor, invoice.currency),
    notes: money(credits.credit_notes_minor ?? 0, invoice.currency), open: money(credits.open_minor, invoice.currency),
  };
  const sentence = `${tx("{n} of the {all} orders billed here were reversed later. Credited on later invoices: {given}.", values)}${credits.credit_notes_minor ? ` ${tx("Credited by credit notes: {notes}.", values)}` : ""}${credits.open_minor > 0 ? ` ${tx(OPEN_CREDIT, values)}` : ""}`;
  return (
    <p className="text-[12.5px] leading-[1.65] text-t3">
      {sentence}
    </p>
  );
}

function CreditNotes({ invoice }: { invoice: Invoice }) {
  const { tx } = useFinanceText();
  const amount = useAmount();
  if (!invoice.credit_notes.length) return null;
  const hidden = invoice.commission === "hidden";
  return (
    <section aria-labelledby="credit-notes" className="space-y-2">
      <h3 id="credit-notes" className="m-0 text-[13px] font-semibold text-t1">{tx("Credit notes")}</h3>
      <Table aria-label={tx("Credit notes")} className={PHONE_TABLE}>
        <TableHeader><TableRow><TableHead>{tx("Number")}</TableHead><TableHead>{tx("Issued on")}</TableHead><TableHead>{tx("Amount")}</TableHead><TableHead>{tx("Reason")}</TableHead></TableRow></TableHeader>
        <TableBody>
          {invoice.credit_notes.map((note) => (
            <TableRow key={note.id}>
              <TableCell className="whitespace-nowrap font-medium">{note.number}</TableCell>
              <TableCell className="whitespace-nowrap"><Day value={note.issued_on} /></TableCell>
              <TableCell className="whitespace-nowrap tabular-nums">{amount(note.amount_minor, note.currency, hidden)}</TableCell>
              <TableCell className="break-words">{note.reason}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </section>
  );
}

// --- the actions (finance.manage; each a fresh code from the authenticator, step-up finance.invoice) ---------------

/**
 * One action: a side sheet (what will happen, the form, the action button), or a confirmation when it cannot be undone. The write names the
 * invoice's version (409 stale_version reloads it: the next try names the new one); the button is off while it runs,
 * so a double click sends one request, and the server's single-use code refuses a second anyway.
 */
function ActionDialog({ trigger, icon, title, description, label, danger, children, submit }: {
  trigger: string;
  icon: ReactNode;
  title: string;
  description: ReactNode;
  label: string;
  danger?: boolean;
  children?: (shown: Record<string, string>, fields: Record<string, string[]>) => ReactNode;
  /** Reads the form: a field's message stops it there; otherwise the request's result. */
  submit: () => { errors: Record<string, string> } | Promise<{ error?: unknown }>;
}) {
  const { tx } = useFinanceText();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [shown, setShown] = useState<Record<string, string>>({});
  const [error, setError] = useState<unknown>(null);
  const fields = fieldErrors(error);

  async function run(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setError(null);
    const outcome = submit();
    if ("errors" in outcome) {
      setShown(outcome.errors);
      return;
    }
    setShown({});
    setBusy(true);
    const result = await outcome;
    setBusy(false);
    if (result.error) {
      setError(result.error);
      return;
    }
    setOpen(false);
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { setError(null); setShown({}); setOpen(next); }}>
      <DialogTrigger asChild>
        <Button type="button" size="sm" variant={danger ? "danger" : "secondary"} className="gap-2">{icon}{trigger}</Button>
      </DialogTrigger>
      {open && !danger && (
        <SheetFrame title={title} description={label}>
          <SheetForm onSubmit={run} busy={busy} submit={label} note={tx(ASKS_CODE)} error={error && !Object.keys(fields).length ? tx(invoiceErrorText(error)) : null}>
            <div className="space-y-2 text-[13px] leading-[1.65] text-t2 ar:text-[13.5px] [&_p]:m-0">{description}</div>
            {children?.(shown, fields)}
            {errorCode(error) === "stale_version" && <p className="m-0 text-[12.5px] leading-[1.65] text-t3">{tx("The invoice behind this dialog shows it as it is now.")}</p>}
          </SheetForm>
        </SheetFrame>
      )}
      {open && danger && (
        <DialogContent>
          <DialogHeader><DialogTitle>{title}</DialogTitle></DialogHeader>
          <DialogDescription asChild><div className="space-y-2">{description}<p>{tx(ASKS_CODE)}</p></div></DialogDescription>
          <form onSubmit={run} className="grid gap-4">
            {children?.(shown, fields)}
            <FormError message={error && !Object.keys(fields).length ? tx(invoiceErrorText(error)) : null} />
            {errorCode(error) === "stale_version" && <p className="text-[12.5px] leading-[1.65] text-t3">{tx("The invoice behind this dialog shows it as it is now.")}</p>}
            <DialogFooter>
              <DialogClose asChild><Button type="button" variant="secondary">{tx("Cancel")}</Button></DialogClose>
              <Button type="submit" disabled={busy} variant="dangerConfirm">{label}</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      )}
    </Dialog>
  );
}

const ASKS_CODE = "It asks for a code from your authenticator.";

type Fix = "contract" | "settings";
/** Why revenue share is not on a draft, as "...because" endings, and where it can be put right (none: nothing to type here). */
const MISSING: Record<string, { why: string; fix?: Fix }> = {
  report_missing: { why: "The month's report has not come from the platform yet." },
  student_count_missing: { why: "The month has no student count." },
  student_count_source_not_chosen: { why: "The finance settings do not say which student count to use.", fix: "settings" },
  negotiated_band_without_rate: { why: "The client's band is negotiated and has no rate in the contract.", fix: "contract" },
  rate_not_set: { why: "The contract has no revenue share rate or amount yet.", fix: "contract" },
  model_retired: { why: "The contract still has the old tiered terms.", fix: "contract" },
  currency_differs: { why: "Part of the month is in another currency than the contract." },
  orders_not_reported: { why: "The platform's signed sales totals of the month have not come." },
  not_reconciled: { why: "The sales events do not match the platform's signed totals." },
};
const isMissing = (code: string | undefined): code is string => Boolean(code) && Object.hasOwn(MISSING, code!);

/** Every reason to confirm: the draft's own notes, and the ones a refusal named that the page did not know of yet. */
function missingReasons(invoice: Invoice, refused: ApiError | null): string[] {
  const named = refused?.missing_commission ?? (isMissing(refused?.code) ? [refused.code] : []);
  return [...new Set([...invoice.commission_notes.map((note) => note.code).filter(isMissing), ...named])];
}

/**
 * Issue a draft, or, once it is out of date (`newer_data`, or a 409 `stale_draft`), rebuild it: the dialog stays open and
 * says why, and after the rebuild it closes so that the person looks at the new lines before issuing. A draft whose
 * revenue share per order could not be counted is issued without it only after that is confirmed in words.
 */
function IssueDialog({ invoice }: { invoice: Invoice }) {
  const { tx, month } = useFinanceText();
  const [issue] = useIssueInvoiceMutation();
  const [rebuild] = useRebuildInvoiceMutation();
  const [refused, setRefused] = useState<ApiError | null>(null);
  // the reasons that were confirmed: a new reason asks again
  const [confirmed, setConfirmed] = useState("");
  const period = month(invoice.period);

  if (invoice.newer_data || refused?.code === "stale_draft") {
    return (
      <ActionDialog trigger={tx("Rebuild")} icon={<RefreshCw className="size-3.5" strokeWidth={1.75} aria-hidden="true" />} title={tx("Rebuild the {month} draft?", { month: period })}
        label={tx("Rebuild draft")}
        description={<>
          <p>{tx("Something this draft is built from has changed: a report, an order that was reversed, a charge, an adjustment or the contract. It cannot be issued as it is.")}</p>
          <p>{tx("Rebuilding works its lines out again from today's data and keeps its adjustments. Look at the new lines, then issue it.")}</p>
        </>}
        submit={async () => {
          const result = await rebuild({ id: invoice.id, version: invoice.version });
          if (!result.error) {
            setRefused(null);
            setConfirmed("");
            toast.success(tx("Draft rebuilt. Look at it again before you issue it."));
          }
          return result;
        }} />
    );
  }

  const missing = missingReasons(invoice, refused);
  const asked = missing.join(" ");
  const fixes = [...new Set(missing.map((code) => MISSING[code]?.fix))].filter((fix) => fix !== undefined);
  return (
    <ActionDialog trigger={tx("Issue")} icon={<Send className="size-3.5" strokeWidth={1.75} aria-hidden="true" />} title={tx("Issue the {month} invoice?", { month: period })}
      label={tx("Issue invoice")}
      description={<>
        <p>{tx("It gets the next invoice number and its due date, and its content is frozen as issued: it never changes after this.")}</p>
        <p>{tx("A mistake later is voided, or reduced with a credit note.")}</p>
      </>}
      submit={() => {
        if (asked && confirmed !== asked) return { errors: { missing: tx("Confirm it, or wait until the revenue share can be counted.") } };
        return issue({ id: invoice.id, version: invoice.version, ...(asked ? { confirm_missing_commission: missing } : {}) }).then((result) => {
          setRefused((result.error as ApiError | undefined) ?? null);
          if (!result.error) toast.success(tx("Invoice issued."));
          return result;
        });
      }}>
      {(shown) => asked && (
        <div role="group" aria-label={tx("Revenue share missing")} className="space-y-3 rounded-lg bg-warn-tint px-3.5 py-3 text-[12.5px] leading-[1.65] text-warn-text">
          <p className="font-medium">{tx("This invoice will go out without the revenue share, or without part of it, because:")}</p>
          <ul className="list-disc space-y-1 ps-5">
            {missing.map((code) => <li key={code}>{tx(MISSING[code]?.why ?? invoiceErrorText({ code }))}</li>)}
          </ul>
          {fixes.length > 0 && (
            <p>
              {tx("You can put this right first, then rebuild the draft:")}{" "}
              {fixes.map((fix) => (
                <Link key={fix} className="me-3 whitespace-nowrap font-medium text-primary-text underline" to={fix === "settings" ? FINANCE_SETTINGS_PATH : `/finance/contracts/${encodeURIComponent(invoice.client.id)}?tab=contract`}>
                  {tx(fix === "settings" ? "Open finance settings" : "Open the contract")}
                </Link>
              ))}
            </p>
          )}
          <label className="flex items-start gap-2">
            <Checkbox className="mt-0.5" checked={confirmed === asked} onCheckedChange={(next) => setConfirmed(next === true ? asked : "")} />
            <span>{tx("Issue it anyway. I understand that what is missing will not be billed on this invoice.")}</span>
          </label>
          <FormError message={shown.missing} />
        </div>
      )}
    </ActionDialog>
  );
}

function VoidDialog({ invoice }: { invoice: Invoice }) {
  const { tx } = useFinanceText();
  const [voidInvoice] = useVoidInvoiceMutation();
  const [code, setCode] = useState<VoidReason | "">("");
  const [reason, setReason] = useState("");
  return (
    <ActionDialog trigger={tx("Void · control")} danger icon={<Ban className="size-3.5" strokeWidth={1.75} aria-hidden="true" />} title={tx("Void invoice {number}?", { number: tx(numberText(invoice)) })}
      label={tx("Void invoice")}
      description={<>
        <p>{tx("It keeps its number, shown as void, and the number is never used again. Its overdue alerts close.")}</p>
        <p>{tx("Check the client's payments first: a paid invoice is credited and refunded instead.")}</p>
      </>}
      submit={() => {
        const errors: Record<string, string> = {};
        if (!code) errors.reason_code = tx("Choose why the invoice is void.");
        if (!reason.trim()) errors.reason = tx("Give the reason.");
        if (Object.keys(errors).length || !code) return { errors };
        return voidInvoice({ id: invoice.id, version: invoice.version, reason_code: code, reason: reason.trim() }).then((result) => {
          if (!result.error) toast.success(tx("Invoice voided."));
          return result;
        });
      }}>
      {(shown, fields) => <>
        <LabeledSelect required label={tx("Why")} value={code} onValueChange={(value) => setCode(value as VoidReason)}
          options={[{ value: "", label: tx("Choose a reason"), disabled: true }, ...Object.entries(VOID_REASON_TEXT).map(([value, label]) => ({ value, label: tx(label) }))]}
        error={shown.reason_code ?? fields.reason_code?.join(" ")} />
        <Field required label={tx("Reason, in words")} hint={tx("Kept on the invoice; not written to the audit log.")} error={shown.reason ?? fields.reason?.join(" ")}>
          <Textarea maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
        </Field>
      </>}
    </ActionDialog>
  );
}

function CreditDialog({ invoice }: { invoice: Invoice }) {
  const { tx, money, unit } = useFinanceText();
  const amount = useAmount();
  // the refusal says it too, when an order was reversed after this page was read
  const [refusedOpen, setRefusedOpen] = useState(0);
  const open = invoice.order_credits?.open_minor || refusedOpen;
  const [forOrders, setForOrders] = useState<"" | "yes" | "no">("");
  const [credit] = useCreditInvoiceMutation();
  const [text, setText] = useState("");
  const [reason, setReason] = useState("");
  return (
    <ActionDialog trigger={tx("Credit note")} icon={<FileMinus2 className="size-3.5" strokeWidth={1.75} aria-hidden="true" />} title={tx("Credit note on invoice {number}", { number: tx(numberText(invoice)) })}
      label={tx("Issue credit note")}
      description={<>
        <p>{tx("A credit note reduces an issued invoice. It gets its own number, and the credit notes never add up to more than the invoice's total ({total}).", { total: amount(invoice.total_minor, invoice.currency, false) })}</p>
      </>}
      submit={() => {
        const errors: Record<string, string> = {};
        const parsed = parseAmount(text, invoice.currency);
        if (parsed.error) errors.amount_minor = tx(parsed.error);
        else if (!parsed.minor) errors.amount_minor = tx("Give an amount above zero.");
        if (open > 0 && !forOrders) errors.for_reversed_orders = tx("Choose what this credit note is for.");
        if (open > 0 && forOrders === "yes" && parsed.minor && parsed.minor > open) {
          errors.amount_minor = tx("For the reversed orders, give at most {open}.", { open: money(open, invoice.currency) });
        }
        if (!reason.trim()) errors.reason = tx("Give the reason.");
        if (Object.keys(errors).length || !parsed.minor) return { errors };
        return credit({
          id: invoice.id, version: invoice.version, amount_minor: parsed.minor, reason: reason.trim(), ...(open > 0 ? { for_reversed_orders: forOrders === "yes" } : {}),
        }).then((result) => {
          // only an answer about this credit changes the question: an unrelated refusal leaves it, and what was chosen, as it is
          const refusal = result.error as ApiError | undefined;
          if (refusal?.open_minor !== undefined) setRefusedOpen(refusal.open_minor);
          else if (refusal?.code === "no_order_credit") setRefusedOpen(0);
          if (!result.error) toast.success(tx("Credit note issued."));
          return result;
        });
      }}>
      {(shown, fields) => <>
        {open > 0 && (
          <div className="space-y-3 rounded-lg bg-warn-tint px-3.5 py-3 text-[12.5px] leading-[1.65] text-warn-text">
            <p>{tx("Orders of this invoice were reversed, and {open} comes off the client's next invoice by itself.", { open: money(open, invoice.currency) })}</p>
            <div role="radiogroup" aria-label={tx("This credit note is for")} className="flex flex-col gap-2">
              <span className="font-medium">{tx("This credit note is for")}</span>
              {([["yes", "The reversed orders: it is taken off that automatic credit"], ["no", "Something else: that automatic credit stays"]] as const).map(([value, text]) => (
                <label key={value} className="flex items-start gap-2 text-t1">
                  <input type="radio" name="for-reversed-orders" value={value} checked={forOrders === value} onChange={() => setForOrders(value)} className="mt-[3px] size-3.5 flex-none accent-primary" />
                  <span>{tx(text)}</span>
                </label>
              ))}
              <FormError message={shown.for_reversed_orders ?? fields.for_reversed_orders?.join(" ")} />
            </div>
          </div>
        )}
        <Field required label={`${tx("Amount")} (${unit(invoice.currency)})`} error={shown.amount_minor ?? fields.amount_minor?.join(" ")}>
          <Input inputMode="decimal" dir="ltr" placeholder="0.00" className="font-mono tabular-nums" value={text} onChange={(event) => setText(event.target.value)} />
        </Field>
        <Field required label={tx("Reason")} hint={tx("The client will see this reason.")} error={shown.reason ?? fields.reason?.join(" ")}>
          <Textarea maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
        </Field>
      </>}
    </ActionDialog>
  );
}

function AdjustDialog({ invoice }: { invoice: Invoice }) {
  const { tx, month, unit } = useFinanceText();
  const [adjust] = useAdjustInvoiceMutation();
  const [direction, setDirection] = useState<"" | "add" | "deduct">("");
  const [text, setText] = useState("");
  const [reason, setReason] = useState("");
  return (
    <ActionDialog trigger={tx("Adjustment")} icon={<SlidersHorizontal className="size-3.5" strokeWidth={1.75} aria-hidden="true" />}
      title={tx("Adjust the {month} draft", { month: month(invoice.period) })} label={tx("Add adjustment")}
      description={<>
        <p>{tx("An amount added to or taken off this draft, with its reason: for example a report corrected after an earlier invoice.")}</p>
        <p>{tx("The draft then counts as edited, so the monthly job no longer rebuilds it.")}</p>
      </>}
      submit={() => {
        const errors: Record<string, string> = {};
        if (!direction) errors.direction = tx("Choose whether it adds to or takes off the invoice.");
        const parsed = parseAmount(text, invoice.currency);
        if (parsed.error) errors.amount_minor = tx(parsed.error);
        else if (!parsed.minor) errors.amount_minor = tx("Give an amount above zero.");
        if (!reason.trim()) errors.reason = tx("Give the reason.");
        if (Object.keys(errors).length || !parsed.minor) return { errors };
        const signed = direction === "deduct" ? -parsed.minor : parsed.minor;
        return adjust({ id: invoice.id, version: invoice.version, amount_minor: signed, reason: reason.trim() }).then((result) => {
          if (!result.error) toast.success(tx("Adjustment added."));
          return result;
        });
      }}>
      {(shown, fields) => <>
        <SegmentField required label={tx("Direction")} value={direction} onValueChange={(value) => setDirection(value as "add" | "deduct")} error={shown.direction}
          options={[{ value: "add", label: tx("Adds to the invoice") }, { value: "deduct", label: tx("Takes off the invoice") }]} />
        <Field required label={`${tx("Amount")} (${unit(invoice.currency)})`} error={shown.amount_minor ?? fields.amount_minor?.join(" ")}>
          <Input inputMode="decimal" dir="ltr" placeholder="0.00" className="font-mono tabular-nums" value={text} onChange={(event) => setText(event.target.value)} />
        </Field>
        <Field required label={tx("Reason")} error={shown.reason ?? fields.reason?.join(" ")}>
          <Textarea maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
        </Field>
      </>}
    </ActionDialog>
  );
}

// --- the email (PR F9; design/finance.md §4.4): the body is the invoice as issued, sent to one contact -----------------

const NO_RECIPIENT = "Add a contact with an email to this client first.";
const OUTCOME_BADGE = { sent: "ok", failed: "bad", sending: "neutral" } as const;
const OUTCOME_TEXT: Record<string, string> = { sent: "Sent", failed: "Not sent", sending: "Sending…" };

/** A `sending` record is written before the email goes out; with a message, it was cut short: the result is unknown. */
function outcomeText(send: InvoiceSend): string {
  return send.outcome === "sending" && send.message ? "Not confirmed" : labelOf(OUTCOME_TEXT, send.outcome);
}

function recipientLabel(contact: Recipient): string {
  return `${contact.name}${contact.role_label ? ` (${contact.role_label})` : ""}, ${contact.email}`;
}

/** The document an email carried: the invoice, or one of its credit notes. */
function documentName(invoice: Invoice, creditNote: string | null, tx: FinanceText["tx"]): string {
  if (!creditNote) return tx("Invoice {number}", { number: tx(numberText(invoice)) });
  const note = invoice.credit_notes.find((row) => row.id === creditNote);
  return note ? tx("Credit note {number}", { number: note.number }) : tx("A credit note");
}

/**
 * Each email of this invoice or of its credit notes (newest first), a record that never changes. The contact is named
 * from the sender's own list of the client's contacts; the address is never shown (only masked, in the dialog).
 */
function Sends({ invoice, recipients }: { invoice: Invoice; recipients: Recipient[] }) {
  const { tx } = useFinanceText();
  const { language } = useT();
  const sends = invoice.sends ?? [];
  if (!sends.length) return null;
  const names = new Map(recipients.map((contact) => [contact.id, contact.name]));
  const failed = sends.find((send) => send.outcome === "failed" && send.message);
  const unknown = sends.find((send) => send.outcome === "sending" && send.message);
  return (
    <section aria-labelledby="invoice-sends" className="space-y-2">
      <h3 id="invoice-sends" className="m-0 text-[13px] font-semibold text-t1">{tx("Emails")}</h3>
      <Table aria-label={tx("Emails")} className={PHONE_TABLE}>
          <TableHeader>
            <TableRow><TableHead>{tx("Sent at")}</TableHead><TableHead>{tx("Document")}</TableHead><TableHead>{tx("To")}</TableHead><TableHead>{tx("By")}</TableHead><TableHead>{tx("Result")}</TableHead></TableRow>
          </TableHeader>
          <TableBody>
            {sends.map((send) => (
              <TableRow key={send.id}>
                <TableCell className="whitespace-nowrap">{formatExactIn(send.sent_at, language)}</TableCell>
                <TableCell className="whitespace-nowrap">{documentName(invoice, send.credit_note, tx)}</TableCell>
                <TableCell>{names.get(send.contact) ?? tx("A client contact")}</TableCell>
                <TableCell>{send.sent_by ?? "—"}</TableCell>
                <TableCell>
                  <StatusBadge dot tone={OUTCOME_BADGE[send.outcome] ?? "neutral"}>{tx(outcomeText(send))}</StatusBadge>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      {failed && <p className="text-[12.5px] leading-[1.65] text-t3">{tx("Not sent: {reason}", { reason: tx(failed.message!) })}</p>}
      {unknown && <p className="text-[12.5px] leading-[1.65] text-t3">{tx(unknown.message!)}</p>}
    </section>
  );
}

/**
 * Email the issued invoice, or one of its credit notes, to one of the client's contacts that has an email address
 * (finance.manage, the client's contact permission, a fresh code: step-up finance.send). The body is the invoice as
 * issued, with no attachment and no link. Sending again is allowed: each send is recorded. A mail server that refused it
 * or could not be reached still gives a record, "Not sent", and the dialog stays open saying so.
 */
function SendDialog({ invoice, recipients }: { invoice: Invoice; recipients: { currentData?: { results: Recipient[] }; error?: unknown } }) {
  const { tx } = useFinanceText();
  const [send] = useSendInvoiceMutation();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [noteId, setNoteId] = useState("");
  const [contact, setContact] = useState("");
  const [shown, setShown] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const list = recipients.currentData?.results;
  const chosen = list?.find((row) => row.id === contact);
  const creditNote = noteId || null;
  const what = documentName(invoice, creditNote, tx);

  async function run(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setError(null);
    setFailed(null);
    if (!chosen) {
      setShown(tx("Choose who receives it."));
      return;
    }
    setShown(null);
    setBusy(true);
    const result = await send({ id: invoice.id, contact: chosen.id, credit_note: creditNote });
    setBusy(false);
    if (result.error) {
      setError(result.error);
      return;
    }
    if (result.data.outcome === "failed") {
      setFailed(tx(result.data.message ?? "The email was not sent."));
      return;
    }
    toast.success(tx("Email sent."));
    setOpen(false);
  }

  return (
    <Dialog open={open} onOpenChange={(next) => {
      // each opening starts fresh: the invoice itself, and no contact chosen
      setError(null); setShown(null); setFailed(null); setNoteId(""); setContact(""); setOpen(next);
    }}>
      <DialogTrigger asChild>
        <Button type="button" size="sm" variant="secondary" className="gap-2" disabled={list?.length === 0}>
          <Mail className="size-3.5" strokeWidth={1.75} aria-hidden="true" />{tx("Send")}
        </Button>
      </DialogTrigger>
      {open && (
        <SheetFrame title={tx("Email invoice {number}", { number: tx(numberText(invoice)) })} description={tx("Send email")}>
          <SheetForm onSubmit={run} busy={busy || !list?.length} submit={tx(failed ? "Try again" : "Send email")} error={error ? tx(sendErrorText(error)) : failed}
            note={<>{tx("The email's body is the document as issued, with no attachment and no link. Sending again is allowed: each email is recorded.")} {tx(ASKS_CODE)}</>}>
            {recipients.error ? (
              <FormError message={tx(sendErrorText(recipients.error))} />
            ) : !list ? <Spinner /> : !list.length ? <p className="text-[12.5px] leading-[1.65] text-t3">{tx(NO_RECIPIENT)}</p> : <>
              {invoice.credit_notes.length > 0 && (
                <LabeledSelect label={tx("Document")} value={noteId} onValueChange={setNoteId}
                  options={[
                    { value: "", label: tx("Invoice {number}", { number: tx(numberText(invoice)) }) },
                    ...invoice.credit_notes.map((note) => ({ value: note.id, label: tx("Credit note {number}", { number: note.number }) })),
                  ]} />
              )}
              <LabeledSelect required label={tx("To")} value={contact} onValueChange={setContact}
                hint={tx("The client's contacts that have an email address.")}
                options={[{ value: "", label: tx("Choose a contact"), disabled: true }, ...list.map((row) => ({ value: row.id, label: recipientLabel(row) }))]}
        error={shown} />
              {chosen && <p className="m-0 text-[13px] leading-[1.6] text-t2">{tx("{document} goes to {name}, {email}.", { document: what, name: chosen.name, email: chosen.email })}</p>}
            </>}
          </SheetForm>
        </SheetFrame>
      )}
    </Dialog>
  );
}
