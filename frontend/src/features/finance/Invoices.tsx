import {
  Ban, CalendarClock, CalendarDays, FileMinus2, FileText, Fingerprint, Hash, Mail, ReceiptText, RefreshCw, Send, SlidersHorizontal,
} from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { toast } from "sonner";

import { DetailItem } from "@/components/crm/DetailTabs";
import { ViewButton } from "@/components/crm/ViewButton";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Day } from "@/components/ui/day";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { LabeledSelect } from "@/components/ui/select-field";
import { Spinner } from "@/components/ui/spinner";
import { PHONE_CELL, PHONE_LABEL } from "@/components/crm/stickyColumn";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { fieldErrors } from "@/lib/api/errorMessages";
import { formatExact, formatMonth } from "@/lib/datetime";
import type { ApiError } from "@/lib/api/errors";
import { FINANCE_SETTINGS_PATH } from "@/components/layout/navigation";
import { useNarrow } from "@/lib/useNarrow";
import { useBoardText } from "@/pages/designV2/useBoardText";

import {
  INVOICE_STATUS_TEXT, LINE_KIND_TEXT, VOID_REASON_TEXT, errorCode, invoiceErrorText, labelOf, sendErrorText,
} from "./codes";
import {
  type Invoice, type InvoiceSend, type InvoiceStatus, type Recipient, type VoidReason, useAdjustInvoiceMutation, useCreditInvoiceMutation,
  useGetInvoiceQuery, useGetInvoiceRecipientsQuery, useGetInvoicesQuery, useIssueInvoiceMutation, useSendInvoiceMutation,
  useRebuildInvoiceMutation, useVoidInvoiceMutation,
} from "./financeApi";
import { formatMinor, parseAmount, short } from "./format";

const STATUS_BADGE: Record<InvoiceStatus, "secondary" | "silver" | "destructive" | "outline"> = {
  draft: "secondary", issued: "silver", overdue: "destructive", void: "outline",
};

export function InvoiceStatusBadge({ status }: { status: InvoiceStatus }) {
  return <Badge variant={STATUS_BADGE[status] ?? "outline"}>{labelOf(INVOICE_STATUS_TEXT, status)}</Badge>;
}

const HIDDEN = "Hidden: commission";

/** An amount as the API gave it: null is a value the reader may not see (the commission's), never computed here. */
function amount(minor: number | null, currency: string, hidden: boolean): string {
  if (minor === null) return hidden ? HIDDEN : "—";
  return formatMinor(minor, currency);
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
  // On a phone the Total is the 2nd column (after the number), so it shows without scrolling; on a desktop it keeps its place.
  const narrow = useNarrow();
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
  if (invoices.error) body = <QueryError title="Could not load this client's invoices" error={invoices.error} retry={invoices.refetch} />;
  else if (!invoices.currentData) body = <Spinner />;
  else if (!rows.length) {
    body = <EmptyState icon={ReceiptText} title="No invoice yet" description="A draft appears here once the month's invoice is built (on the 3rd)." />;
  } else {
    body = (
      <div className="overflow-x-auto">
        <Table aria-label="Invoices">
          <TableHeader>
            <TableRow>
              <TableHead className={PHONE_CELL}>Number</TableHead>{narrow && <TableHead className={PHONE_CELL}>Total</TableHead>}
              <TableHead>Month</TableHead><TableHead>Issued on</TableHead><TableHead>Due on</TableHead>
              <TableHead>Status</TableHead>{!narrow && <TableHead>Total</TableHead>}<TableHead>Days overdue</TableHead>
              <TableHead><span className="sr-only">Open</span></TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((invoice) => (
              <TableRow key={invoice.id}>
                <TableCell className={`whitespace-nowrap font-medium ${PHONE_CELL}`}><span className={PHONE_LABEL} title={numberText(invoice)}>{numberText(invoice)}</span></TableCell>
                {narrow && <TableCell className={`whitespace-nowrap tabular-nums ${PHONE_CELL}`}>{amount(invoice.total_minor, invoice.currency, invoice.commission === "hidden")}</TableCell>}
                <TableCell className="whitespace-nowrap">{formatMonth(invoice.period)}</TableCell>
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
        {invoices.currentData.more && <p className="mt-3 text-sm text-muted-foreground">The newest 200 invoices are shown.</p>}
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
  lines?: { kind?: string; description?: string; amount_minor?: number }[];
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
function IssuedDocument({ text, sha }: { text: string; sha: string | null }) {
  const doc = readSnapshot(text);
  if (!doc) return <FormError message="The issued content could not be read. Nothing has changed on the server." />;
  const currency = typeof doc.currency === "string" ? doc.currency : "";
  return (
    <section aria-labelledby="issued-doc" className="rounded-lg border border-gray-200 p-4 space-y-3">
      <div className="flex flex-wrap items-baseline gap-2">
        <h3 id="issued-doc" className="text-base font-medium">As issued</h3>
        {sha && <span className="text-xs text-muted-foreground">{`SHA-256 ${short(sha)}…, recorded in the audit log`}</span>}
      </div>
      <ul className="grid grid-cols-1 gap-2 md:grid-cols-2" aria-label="Issued details">
        <DetailItem icon={Hash} label="Number">{doc.number ?? "—"}</DetailItem>
        <DetailItem icon={FileText} label="Client">{doc.client?.name ?? "—"}</DetailItem>
        <DetailItem icon={CalendarDays} label="Issued on"><Day value={doc.issued_on ?? null} /></DetailItem>
        <DetailItem icon={CalendarClock} label="Due on"><Day value={doc.due_on ?? null} /></DetailItem>
        <DetailItem icon={CalendarDays} label="Month">{doc.period ? formatMonth(doc.period) : "—"}</DetailItem>
        <DetailItem icon={FileText} label="Contract version">{doc.contract?.version ? `v${doc.contract.version}` : "—"}</DetailItem>
      </ul>
      <Table aria-label="Issued lines">
        <TableHeader><TableRow><TableHead>Line</TableHead><TableHead>Description</TableHead><TableHead className="text-right">Amount</TableHead></TableRow></TableHeader>
        <TableBody>
          {(Array.isArray(doc.lines) ? doc.lines : []).map((line, index) => (
            <TableRow key={index}>
              <TableCell className="whitespace-nowrap">{labelOf(LINE_KIND_TEXT, line.kind)}</TableCell>
              <TableCell>{line.description ?? "—"}</TableCell>
              <TableCell className="whitespace-nowrap text-right tabular-nums">{formatMinor(whole(line.amount_minor), currency)}</TableCell>
            </TableRow>
          ))}
          <TableRow>
            <TableCell colSpan={2} className="font-medium">Total</TableCell>
            <TableCell className="whitespace-nowrap text-right font-medium tabular-nums">{formatMinor(whole(doc.total_minor), currency)}</TableCell>
          </TableRow>
        </TableBody>
      </Table>
    </section>
  );
}

/** The invoice's own lines (a draft's, or an issued one's read without the business numbers): commission hidden. */
function Lines({ invoice }: { invoice: Invoice }) {
  const hidden = invoice.commission === "hidden";
  return (
    <section aria-labelledby="invoice-lines" className="space-y-2">
      <h3 id="invoice-lines" className="text-base font-medium">{invoice.status === "draft" ? "Lines" : "Lines (frozen at issue)"}</h3>
      {invoice.lines.length ? (
        <Table aria-label="Lines">
          <TableHeader><TableRow><TableHead>Line</TableHead><TableHead>Description</TableHead><TableHead className="text-right">Amount</TableHead></TableRow></TableHeader>
          <TableBody>
            {invoice.lines.map((line) => (
              <TableRow key={line.position}>
                <TableCell className="whitespace-nowrap">{labelOf(LINE_KIND_TEXT, line.kind)}</TableCell>
                <TableCell>{line.description}</TableCell>
                <TableCell className="whitespace-nowrap text-right tabular-nums">
                  {line.amount_minor === null ? "Hidden" : formatMinor(line.amount_minor, invoice.currency)}
                </TableCell>
              </TableRow>
            ))}
            <TableRow>
              <TableCell colSpan={2} className="font-medium">Total</TableCell>
              <TableCell className="whitespace-nowrap text-right font-medium tabular-nums">{amount(invoice.total_minor, invoice.currency, hidden)}</TableCell>
            </TableRow>
          </TableBody>
        </Table>
      ) : <p className="text-sm text-muted-foreground">No line.</p>}
      {hidden && (
        <p className="text-sm text-muted-foreground">
          Commission: hidden. The commission line and the total show the client's sales, which need clients.business_metrics.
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
function InvoiceDetail({ id, canManage, close }: { id: string; canManage: boolean; close: () => void }) {
  const query = useGetInvoiceQuery(id);
  const invoice = query.currentData;
  const hidden = invoice?.commission === "hidden";
  const live = invoice?.status === "issued" || invoice?.status === "overdue";
  // the Send dialog's choices, read only by a sender: finance.manage, and the client's contact permission (else 403)
  const recipients = useGetInvoiceRecipientsQuery(id, { skip: !canManage || !live || hidden });
  return (
    <Dialog open onOpenChange={(next) => { if (!next) close(); }}>
      <DialogContent className="sm:max-w-[860px] max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{invoice ? `Invoice ${numberText(invoice)}, ${formatMonth(invoice.period)}` : "Invoice"}</DialogTitle>
          <DialogDescription>
            {invoice?.status === "draft"
              ? "A draft can change until it is issued. Issuing gives it its number and freezes it."
              : "An issued invoice never changes: a mistake is voided, or reduced with a credit note."}
          </DialogDescription>
        </DialogHeader>
        {query.error ? (
          <QueryError title="Could not load this invoice" error={query.error} retry={query.refetch} />
        ) : !invoice ? <Spinner /> : (
          <div className="min-w-0 space-y-5">
            <div className="flex flex-wrap items-center gap-2">
              <InvoiceStatusBadge status={invoice.status} />
              {invoice.newer_data && <Badge variant="orange">Newer data available</Badge>}
              {canManage && (
                <div role="toolbar" aria-label="Invoice actions" className="ms-auto flex flex-wrap gap-2">
                  {invoice.status === "draft" && <AdjustDialog invoice={invoice} />}
                  {invoice.status === "draft" && (invoice.newer_data || !hidden) && <IssueDialog invoice={invoice} />}
                  {live && !hidden && <CreditDialog invoice={invoice} />}
                  {live && !hidden && <SendDialog invoice={invoice} recipients={recipients} />}
                  {live && !invoice.credit_notes.length && <VoidDialog invoice={invoice} />}
                </div>
              )}
            </div>
            {canManage && live && !hidden && recipients.currentData?.results.length === 0 && (
              <p className="text-sm text-muted-foreground">{NO_RECIPIENT}</p>
            )}
            <ul aria-label="Invoice details" className="grid grid-cols-1 gap-2 md:grid-cols-2">
              <DetailItem icon={CalendarDays} label="Days billed"><Day value={invoice.period_start} /> – <Day value={invoice.period_end} /></DetailItem>
              <DetailItem icon={CalendarDays} label="Issued on"><Day value={invoice.issued_on} /></DetailItem>
              <DetailItem icon={CalendarClock} label="Due on"><Day value={invoice.due_on} /></DetailItem>
              <DetailItem icon={CalendarClock} label="Payment terms">{invoice.payment_terms_days === null ? "—" : `${invoice.payment_terms_days} days`}</DetailItem>
              {invoice.status === "overdue" && <DetailItem icon={CalendarClock} label="Days overdue">{invoice.days_overdue}</DetailItem>}
              {invoice.snapshot_sha256 && <DetailItem icon={Fingerprint} label="Snapshot SHA-256">{`${short(invoice.snapshot_sha256)}…`}</DetailItem>}
              {invoice.status === "void" && (
                <DetailItem icon={Ban} label="Void">
                  {labelOf(VOID_REASON_TEXT, invoice.void_reason_code)}{invoice.void_reason ? `: ${invoice.void_reason}` : ""}
                </DetailItem>
              )}
            </ul>
            {invoice.commission_notes.length > 0 && (
              <ul aria-label="Commission notes" className="list-disc ps-5 text-sm text-muted-foreground">
                {invoice.commission_notes.map((note) => <li key={note.code}>{note.text}</li>)}
              </ul>
            )}
            {invoice.snapshot ? <IssuedDocument text={invoice.snapshot} sha={invoice.snapshot_sha256} /> : <Lines invoice={invoice} />}
            {invoice.status !== "draft" && !invoice.snapshot && !hidden && (
              <p className="text-sm text-muted-foreground">The issued document itself shows with clients.business_metrics.</p>
            )}
            <OrderCredits invoice={invoice} />
            <CreditNotes invoice={invoice} />
            <Sends invoice={invoice} recipients={recipients.currentData?.results ?? []} />
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

const OPEN_CREDIT = "{open} more comes off the client's next invoice by itself.";

/** An invoice that billed orders one by one: what was reversed since, what later invoices gave back, what is still owed. */
function OrderCredits({ invoice }: { invoice: Invoice }) {
  const tx = useBoardText();
  const credits = invoice.order_credits;
  if (!credits?.reversed_count) return null;
  const text = `${tx("{n} of the {all} orders billed here were reversed later. Credited on later invoices: {given}.")}${credits.credit_notes_minor ? ` ${tx("Credited by credit notes: {notes}.")}` : ""}${credits.open_minor > 0 ? ` ${tx(OPEN_CREDIT)}` : ""}`;
  return (
    <p className="text-sm text-muted-foreground">
      {text.replace("{n}", String(credits.reversed_count)).replace("{all}", String(credits.billed_count))
        .replace("{given}", formatMinor(credits.credited_minor, invoice.currency)).replace("{notes}", formatMinor(credits.credit_notes_minor ?? 0, invoice.currency)).replace("{open}", formatMinor(credits.open_minor, invoice.currency))}
    </p>
  );
}

function CreditNotes({ invoice }: { invoice: Invoice }) {
  if (!invoice.credit_notes.length) return null;
  const hidden = invoice.commission === "hidden";
  return (
    <section aria-labelledby="credit-notes" className="space-y-2">
      <h3 id="credit-notes" className="text-base font-medium">Credit notes</h3>
      <Table aria-label="Credit notes">
        <TableHeader><TableRow><TableHead>Number</TableHead><TableHead>Issued on</TableHead><TableHead>Amount</TableHead><TableHead>Reason</TableHead></TableRow></TableHeader>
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
 * One action's dialog (the Deal CRM's modal: title, what will happen, the form, the action button). The write names the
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
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [shown, setShown] = useState<Record<string, string>>({});
  const [error, setError] = useState<unknown>(null);
  const fields = fieldErrors(error);
  const tx = useBoardText();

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
        <Button type="button" size="sm" variant={danger ? "destructive" : "outline"} className="gap-2">{icon}{trigger}</Button>
      </DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[560px]">
          <DialogHeader><DialogTitle>{title}</DialogTitle></DialogHeader>
          <DialogDescription asChild><div className="space-y-2">{description}</div></DialogDescription>
          <form onSubmit={run} className="grid gap-4">
            {children?.(shown, fields)}
            <FormError message={error && !Object.keys(fields).length ? tx(invoiceErrorText(error)) : null} />
            {errorCode(error) === "stale_version" && <p className="text-sm text-muted-foreground">The invoice behind this dialog shows it as it is now.</p>}
            <DialogFooter>
              <Button type="submit" disabled={busy} variant={danger ? "destructive" : "default"}>{label}</Button>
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
  const tx = useBoardText();
  const [issue] = useIssueInvoiceMutation();
  const [rebuild] = useRebuildInvoiceMutation();
  const [refused, setRefused] = useState<ApiError | null>(null);
  // the reasons that were confirmed: a new reason asks again
  const [confirmed, setConfirmed] = useState("");
  const month = formatMonth(invoice.period);

  if (invoice.newer_data || refused?.code === "stale_draft") {
    return (
      <ActionDialog trigger={tx("Rebuild")} icon={<RefreshCw className="h-4 w-4" aria-hidden="true" />} title={tx("Rebuild the {month} draft?").replace("{month}", month)}
        label={tx("Rebuild draft")}
        description={<>
          <p>{tx("Something this draft is built from has changed: a report, an order that was reversed, a charge, an adjustment or the contract. It cannot be issued as it is.")}</p>
          <p>{tx("Rebuilding works its lines out again from today's data and keeps its adjustments. Look at the new lines, then issue it.")} {tx(ASKS_CODE)}</p>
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
    <ActionDialog trigger={tx("Issue")} icon={<Send className="h-4 w-4" aria-hidden="true" />} title={tx("Issue the {month} invoice?").replace("{month}", month)}
      label={tx("Issue invoice")}
      description={<>
        <p>{tx("It gets the next invoice number and its due date, and its content is frozen as issued: it never changes after this.")}</p>
        <p>{tx("A mistake later is voided, or reduced with a credit note.")} {tx(ASKS_CODE)}</p>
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
        <div role="group" aria-label={tx("Revenue share missing")} className="space-y-3 rounded-lg border border-orange-300 bg-orange-50 p-4 text-sm">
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
  const [voidInvoice] = useVoidInvoiceMutation();
  const [code, setCode] = useState<VoidReason | "">("");
  const [reason, setReason] = useState("");
  return (
    <ActionDialog trigger="Void" danger icon={<Ban className="h-4 w-4" aria-hidden="true" />} title={`Void invoice ${numberText(invoice)}?`}
      label="Void invoice"
      description={<>
        <p>It keeps its number, shown as void, and the number is never used again. Its overdue alerts close.</p>
        <p>{`Check the client's payments first: a paid invoice is credited and refunded instead. ${ASKS_CODE}`}</p>
      </>}
      submit={() => {
        const errors: Record<string, string> = {};
        if (!code) errors.reason_code = "Choose why the invoice is void.";
        if (!reason.trim()) errors.reason = "Give the reason.";
        if (Object.keys(errors).length || !code) return { errors };
        return voidInvoice({ id: invoice.id, version: invoice.version, reason_code: code, reason: reason.trim() }).then((result) => {
          if (!result.error) toast.success("Invoice voided.");
          return result;
        });
      }}>
      {(shown, fields) => <>
        <LabeledSelect label="Why" value={code} onValueChange={(value) => setCode(value as VoidReason)}
          options={[{ value: "", label: "Choose a reason", disabled: true }, ...Object.entries(VOID_REASON_TEXT).map(([value, label]) => ({ value, label }))]} />
        <FormError message={shown.reason_code ?? fields.reason_code?.join(" ")} />
        <Field label="Reason, in words" hint="Kept on the invoice; not written to the audit log.">
          <Textarea maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
        </Field>
        <FormError message={shown.reason ?? fields.reason?.join(" ")} />
      </>}
    </ActionDialog>
  );
}

function CreditDialog({ invoice }: { invoice: Invoice }) {
  const tx = useBoardText();
  // the refusal says it too, when an order was reversed after this page was read
  const [refusedOpen, setRefusedOpen] = useState(0);
  const open = invoice.order_credits?.open_minor || refusedOpen;
  const [forOrders, setForOrders] = useState<"" | "yes" | "no">("");
  const [credit] = useCreditInvoiceMutation();
  const [text, setText] = useState("");
  const [reason, setReason] = useState("");
  return (
    <ActionDialog trigger={tx("Credit note")} icon={<FileMinus2 className="h-4 w-4" aria-hidden="true" />} title={tx("Credit note on invoice {number}").replace("{number}", numberText(invoice))}
      label={tx("Issue credit note")}
      description={<>
        <p>{tx("A credit note reduces an issued invoice. It gets its own number, and the credit notes never add up to more than the invoice's total ({total}).").replace("{total}", amount(invoice.total_minor, invoice.currency, false))}</p>
        <p>{tx(ASKS_CODE)}</p>
      </>}
      submit={() => {
        const errors: Record<string, string> = {};
        const parsed = parseAmount(text, invoice.currency);
        if (parsed.error) errors.amount_minor = tx(parsed.error);
        else if (!parsed.minor) errors.amount_minor = tx("Give an amount above zero.");
        if (open > 0 && !forOrders) errors.for_reversed_orders = tx("Choose what this credit note is for.");
        if (open > 0 && forOrders === "yes" && parsed.minor && parsed.minor > open) {
          errors.amount_minor = tx("For the reversed orders, give at most {open}.").replace("{open}", formatMinor(open, invoice.currency));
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
          <div className="space-y-3 rounded-lg border border-orange-300 bg-orange-50 p-4 text-sm">
            <p>{tx("Orders of this invoice were reversed, and {open} comes off the client's next invoice by itself.").replace("{open}", formatMinor(open, invoice.currency))}</p>
            <LabeledSelect label={tx("This credit note is for")} value={forOrders} onValueChange={(value) => setForOrders(value as "yes" | "no")}
              options={[
                { value: "", label: tx("Choose"), disabled: true },
                { value: "yes", label: tx("The reversed orders: it is taken off that automatic credit") },
                { value: "no", label: tx("Something else: that automatic credit stays") },
              ]} />
            <FormError message={shown.for_reversed_orders ?? fields.for_reversed_orders?.join(" ")} />
          </div>
        )}
        <Field label={`${tx("Amount")} (${invoice.currency})`}>
          <Input inputMode="decimal" value={text} onChange={(event) => setText(event.target.value)} />
        </Field>
        <FormError message={shown.amount_minor ?? fields.amount_minor?.join(" ")} />
        <Field label={tx("Reason")} hint={tx("The client will see this reason.")}>
          <Textarea maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
        </Field>
        <FormError message={shown.reason ?? fields.reason?.join(" ")} />
      </>}
    </ActionDialog>
  );
}

function AdjustDialog({ invoice }: { invoice: Invoice }) {
  const [adjust] = useAdjustInvoiceMutation();
  const [direction, setDirection] = useState<"" | "add" | "deduct">("");
  const [text, setText] = useState("");
  const [reason, setReason] = useState("");
  return (
    <ActionDialog trigger="Adjustment" icon={<SlidersHorizontal className="h-4 w-4" aria-hidden="true" />}
      title={`Adjust the ${formatMonth(invoice.period)} draft`} label="Add adjustment"
      description={<>
        <p>An amount added to or taken off this draft, with its reason: for example a report corrected after an earlier invoice.</p>
        <p>{`The draft then counts as edited, so the monthly job no longer rebuilds it. ${ASKS_CODE}`}</p>
      </>}
      submit={() => {
        const errors: Record<string, string> = {};
        if (!direction) errors.direction = "Choose whether it adds to or takes off the invoice.";
        const parsed = parseAmount(text, invoice.currency);
        if (parsed.error) errors.amount_minor = parsed.error;
        else if (!parsed.minor) errors.amount_minor = "Give an amount above zero.";
        if (!reason.trim()) errors.reason = "Give the reason.";
        if (Object.keys(errors).length || !parsed.minor) return { errors };
        const signed = direction === "deduct" ? -parsed.minor : parsed.minor;
        return adjust({ id: invoice.id, version: invoice.version, amount_minor: signed, reason: reason.trim() }).then((result) => {
          if (!result.error) toast.success("Adjustment added.");
          return result;
        });
      }}>
      {(shown, fields) => <>
        <LabeledSelect label="Direction" value={direction} onValueChange={(value) => setDirection(value as "add" | "deduct")}
          options={[
            { value: "", label: "Choose", disabled: true },
            { value: "add", label: "Adds to the invoice" },
            { value: "deduct", label: "Takes off the invoice" },
          ]} />
        <FormError message={shown.direction} />
        <Field label={`Amount (${invoice.currency})`}>
          <Input inputMode="decimal" value={text} onChange={(event) => setText(event.target.value)} />
        </Field>
        <FormError message={shown.amount_minor ?? fields.amount_minor?.join(" ")} />
        <Field label="Reason">
          <Textarea maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
        </Field>
        <FormError message={shown.reason ?? fields.reason?.join(" ")} />
      </>}
    </ActionDialog>
  );
}

// --- the email (PR F9; design/finance.md §4.4): the body is the invoice as issued, sent to one contact -----------------

const NO_RECIPIENT = "Add a contact with an email to this client first.";
const OUTCOME_BADGE = { sent: "success", failed: "destructive", sending: "outline" } as const;
const OUTCOME_TEXT: Record<string, string> = { sent: "Sent", failed: "Not sent", sending: "Sending…" };

/** A `sending` record is written before the email goes out; with a message, it was cut short: the result is unknown. */
function outcomeText(send: InvoiceSend): string {
  return send.outcome === "sending" && send.message ? "Not confirmed" : labelOf(OUTCOME_TEXT, send.outcome);
}

function recipientLabel(contact: Recipient): string {
  return `${contact.name}${contact.role_label ? ` (${contact.role_label})` : ""}, ${contact.email}`;
}

/** The document an email carried: the invoice, or one of its credit notes. */
function documentName(invoice: Invoice, creditNote: string | null): string {
  if (!creditNote) return `Invoice ${numberText(invoice)}`;
  const note = invoice.credit_notes.find((row) => row.id === creditNote);
  return note ? `Credit note ${note.number}` : "A credit note";
}

/**
 * Each email of this invoice or of its credit notes (newest first), a record that never changes. The contact is named
 * from the sender's own list of the client's contacts; the address is never shown (only masked, in the dialog).
 */
function Sends({ invoice, recipients }: { invoice: Invoice; recipients: Recipient[] }) {
  const sends = invoice.sends ?? [];
  if (!sends.length) return null;
  const names = new Map(recipients.map((contact) => [contact.id, contact.name]));
  const failed = sends.find((send) => send.outcome === "failed" && send.message);
  const unknown = sends.find((send) => send.outcome === "sending" && send.message);
  return (
    <section aria-labelledby="invoice-sends" className="space-y-2">
      <h3 id="invoice-sends" className="text-base font-medium">Emails</h3>
      <Table aria-label="Emails">
          <TableHeader>
            <TableRow><TableHead>Sent at</TableHead><TableHead>Document</TableHead><TableHead>To</TableHead><TableHead>By</TableHead><TableHead>Result</TableHead></TableRow>
          </TableHeader>
          <TableBody>
            {sends.map((send) => (
              <TableRow key={send.id}>
                <TableCell className="whitespace-nowrap">{formatExact(send.sent_at)}</TableCell>
                <TableCell className="whitespace-nowrap">{documentName(invoice, send.credit_note)}</TableCell>
                <TableCell>{names.get(send.contact) ?? "A client contact"}</TableCell>
                <TableCell>{send.sent_by ?? "—"}</TableCell>
                <TableCell>
                  <Badge variant={OUTCOME_BADGE[send.outcome] ?? "outline"}>{outcomeText(send)}</Badge>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      {failed && <p className="text-sm text-muted-foreground">{`Not sent: ${failed.message}`}</p>}
      {unknown && <p className="text-sm text-muted-foreground">{unknown.message}</p>}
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
  const what = documentName(invoice, creditNote);

  async function run(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setError(null);
    setFailed(null);
    if (!chosen) {
      setShown("Choose who receives it.");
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
      setFailed(result.data.message ?? "The email was not sent.");
      return;
    }
    toast.success("Email sent.");
    setOpen(false);
  }

  return (
    <Dialog open={open} onOpenChange={(next) => {
      // each opening starts fresh: the invoice itself, and no contact chosen
      setError(null); setShown(null); setFailed(null); setNoteId(""); setContact(""); setOpen(next);
    }}>
      <DialogTrigger asChild>
        <Button type="button" size="sm" variant="outline" className="gap-2" disabled={list?.length === 0}>
          <Mail className="h-4 w-4" aria-hidden="true" />Send
        </Button>
      </DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[560px]">
          <DialogHeader><DialogTitle>{`Email invoice ${numberText(invoice)}`}</DialogTitle></DialogHeader>
          <DialogDescription asChild>
            <div className="space-y-2">
              <p>The email's body is the document as issued, with no attachment and no link. Sending again is allowed: each email is recorded.</p>
              <p>{ASKS_CODE}</p>
            </div>
          </DialogDescription>
          <form onSubmit={run} className="grid gap-4">
            {recipients.error ? (
              <FormError message={sendErrorText(recipients.error)} />
            ) : !list ? <Spinner /> : !list.length ? <p className="text-sm text-muted-foreground">{NO_RECIPIENT}</p> : <>
              {invoice.credit_notes.length > 0 && (
                <LabeledSelect label="Document" value={noteId} onValueChange={setNoteId}
                  options={[
                    { value: "", label: `Invoice ${numberText(invoice)}` },
                    ...invoice.credit_notes.map((note) => ({ value: note.id, label: `Credit note ${note.number}` })),
                  ]} />
              )}
              <LabeledSelect label="To" value={contact} onValueChange={setContact}
                hint="The client's contacts that have an email address."
                options={[{ value: "", label: "Choose a contact", disabled: true }, ...list.map((row) => ({ value: row.id, label: recipientLabel(row) }))]} />
              <FormError message={shown} />
              {chosen && <p className="text-sm">{`${what} goes to ${chosen.name}, ${chosen.email}.`}</p>}
            </>}
            <FormError message={error ? sendErrorText(error) : failed} />
            <DialogFooter>
              <Button type="submit" disabled={busy || !list?.length} className="gap-2">
                <Send className="h-4 w-4" aria-hidden="true" />{failed ? "Try again" : "Send email"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      )}
    </Dialog>
  );
}
