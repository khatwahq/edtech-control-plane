import { Banknote, CirclePlus, TriangleAlert, Undo2 } from "lucide-react";
import { type FormEvent, type ReactNode, Fragment, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { Day } from "@/components/ui/day";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { LabeledSelect } from "@/components/ui/select-field";
import { Spinner } from "@/components/ui/spinner";
import { PHONE_CELL } from "@/components/crm/stickyColumn";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { cairoToday, formatDay } from "@/lib/datetime";
import { useNarrow } from "@/lib/useNarrow";

import {
  DUPLICATE_REASON_TEXT, METHOD_TEXT, PAYMENT_KIND_TEXT, isDuplicateWarning, labelOf, paymentErrorText,
} from "./codes";
import {
  type DuplicateReason, type Payment, type PaymentKind, type PaymentMethod, useGetClientPaymentsQuery, useRecordPaymentMutation,
  useReversePaymentMutation,
} from "./financeApi";
import { CURRENCY_RE, formatMinor, parseAmount } from "./format";

import { PaymentInvoiceLink } from "./PaymentInvoiceLink";

const KIND_BADGE: Record<PaymentKind, "success" | "orange" | "secondary"> = { payment: "success", refund: "orange", reversal: "secondary" };

const rowId = (id: string) => `payment-${id}`;

function RowLink({ to, children }: { to: string; children: ReactNode }) {
  return <a href={`#${rowId(to)}`} className="text-primary hover:underline">{children}</a>;
}

/** What the API says about a row beyond its money: the confirmed duplicate and its reason, the reversal links. */
function Marks({ row, byId }: { row: Payment; byId: Map<string, Payment> }) {
  const reversal = row.reversed_by ? byId.get(row.reversed_by) : undefined;
  const original = row.reverses ? byId.get(row.reverses) : undefined;
  return (
    <div className="flex flex-col items-start gap-1 text-sm">
      {row.duplicate_confirmed && (
        <span className="flex flex-wrap items-center gap-2">
          <Badge variant="orange">Duplicate confirmed</Badge>
          <span>{labelOf(DUPLICATE_REASON_TEXT, row.duplicate_reason)}</span>
        </span>
      )}
      {row.reversed_by && (
        <span className="flex flex-wrap items-center gap-2">
          <Badge variant="secondary">Reversed</Badge>
          <RowLink to={row.reversed_by}>{reversal ? <>by the reversal of <Day value={reversal.received_on} /></> : "by a reversal"}</RowLink>
        </span>
      )}
      {row.reverses && (
        <RowLink to={row.reverses}>
          {original ? <>Reverses the {labelOf(PAYMENT_KIND_TEXT, original.kind).toLowerCase()} of <Day value={original.received_on} /></> : "Reverses an earlier row"}
        </RowLink>
      )}
      {row.kind === "reversal" && row.reason && <span className="break-words text-muted-foreground">{`Reason: ${row.reason}`}</span>}
      {row.note && <span className="line-clamp-2 break-words text-muted-foreground">{row.note}</span>}
    </div>
  );
}

const AMOUNT_HEAD = <TableHead className={`text-right ${PHONE_CELL}`}>Amount</TableHead>;

/**
 * The Payments tab of a client's finance page (the Deal CRM's lead tabs; the list as the CRM's reservation fees
 * table): every payment, refund and reversal as the API gives it, newest first. A payment can be linked to the
 * invoice it pays. Recording, reversing, linking and unlinking use a fresh code (step-up finance.payment).
 */
export function PaymentsTab({ clientId, canRecord, readsInvoices, currency }: { clientId: string; canRecord: boolean; readsInvoices: boolean; currency: string }) {
  const payments = useGetClientPaymentsQuery(clientId);
  // On a phone the Amount is the 2nd column (after the date), so it shows without scrolling; on a desktop it keeps its place.
  const narrow = useNarrow();
  const rows = payments.currentData?.results ?? [];
  const byId = new Map(rows.map((row) => [row.id, row]));
  const fallback = rows[0]?.currency ?? currency;

  let body: ReactNode;
  if (payments.error) body = <QueryError title="Could not load this client's payments" error={payments.error} retry={payments.refetch} />;
  else if (!payments.currentData) body = <Spinner />;
  else if (!rows.length) {
    body = <EmptyState icon={Banknote} title="No payment yet"
      description={canRecord ? "Record money received from the client with Record payment." : "Payments appear here once someone with finance.record_payment records them."} />;
  } else {
    body = (
      <div className="@container overflow-x-auto">
        <Table aria-label="Payments">
          <TableHeader>
            <TableRow>
              <TableHead className={PHONE_CELL}>Received on</TableHead>{narrow && AMOUNT_HEAD}<TableHead>Kind</TableHead><TableHead>Method</TableHead><TableHead>Reference</TableHead>
              {!narrow && AMOUNT_HEAD}<TableHead>Details</TableHead>
              {canRecord && <TableHead><span className="sr-only">Actions</span></TableHead>}
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((row) => {
              const link = row.kind === "payment" && (row.link || (!row.reversed_by && row.suggested_invoice))
                ? <PaymentInvoiceLink payment={row} canRecord={canRecord && readsInvoices} readsInvoices={readsInvoices} />
                : null;
              return (
                <Fragment key={row.id}>
                  <TableRow id={rowId(row.id)}>
                    <TableCell className={`whitespace-nowrap ${PHONE_CELL}`}><Day value={row.received_on} /></TableCell>
                    {narrow && <TableCell className={`whitespace-nowrap text-right tabular-nums ${PHONE_CELL}`}>{formatMinor(row.amount_minor, row.currency)}</TableCell>}
                    <TableCell><Badge variant={KIND_BADGE[row.kind] ?? "secondary"}>{labelOf(PAYMENT_KIND_TEXT, row.kind)}</Badge></TableCell>
                    <TableCell className="whitespace-nowrap">{labelOf(METHOD_TEXT, row.method)}</TableCell>
                    <TableCell className="break-all">{row.reference ?? "—"}</TableCell>
                    {!narrow && <TableCell className="whitespace-nowrap text-right tabular-nums">{formatMinor(row.amount_minor, row.currency)}</TableCell>}
                    <TableCell className="w-60 min-w-56 whitespace-normal">
                      <Marks row={row} byId={byId} />
                      {!narrow && link}
                    </TableCell>
                    {canRecord && (
                      <TableCell>{row.kind !== "reversal" && !row.reversed_by && <ReverseDialog payment={row} />}</TableCell>
                    )}
                  </TableRow>
                  {narrow && link && (
                    <TableRow>
                      <TableCell colSpan={canRecord ? 7 : 6} className={PHONE_CELL}>
                        <div className="sticky left-2 w-[calc(100cqw-1rem)]">{link}</div>
                      </TableCell>
                    </TableRow>
                  )}
                </Fragment>
              );
            })}
          </TableBody>
        </Table>
        {payments.currentData.more && <p className="mt-3 text-sm text-muted-foreground">The newest 200 rows are shown.</p>}
      </div>
    );
  }
  return (
    <div className="space-y-4">
      {canRecord && payments.currentData && <div className="flex justify-end"><RecordPaymentDialog clientId={clientId} currency={fallback} /></div>}
      {body}
    </div>
  );
}

interface Draft {
  kind: "" | "payment" | "refund";
  method: "" | PaymentMethod;
  amount: string;
  currency: string;
  received_on: string;
  reference: string;
  note: string;
}

/** The server's warning with its ISO day (the first match's, the only detail the 409 gives) written as the panel does. */
function warningText(error: unknown): string {
  const message = (error as Partial<ApiError> | null)?.message;
  if (!message) return paymentErrorText(error);
  return message.replace(/\b\d{4}-\d{2}-\d{2}\b/g, (day) => formatDay(day));
}

/**
 * Record a payment or a refund (finance.record_payment; design/finance.md §1.3, §9.3). The server checks for a
 * duplicate before it asks for a code: a 409 `duplicate_reference` or `possible_duplicate` is a warning, shown with what
 * the API gives (the first match's day and how many rows match), and the person records it anyway only by choosing a
 * reason (`separate_payment`, or `other` with a note). The confirmed request asks for its own fresh code: a code is
 * single use. Changing the money's details takes the warning away, so a confirmation never covers other values.
 */
function RecordPaymentDialog({ clientId, currency }: { clientId: string; currency: string }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button type="button" size="lg"><CirclePlus className="mr-2 h-4 w-4" aria-hidden="true" /><span>Record payment</span></Button>
      </DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[625px] max-h-[90vh] overflow-y-auto">
          <DialogHeader><DialogTitle>Record payment</DialogTitle></DialogHeader>
          <DialogDescription>
            Money received from the client, or returned to it. A recorded row is never edited: a mistake is reversed. Saving
            asks for a code from your authenticator.
          </DialogDescription>
          <RecordForm clientId={clientId} currency={currency} done={() => setOpen(false)} />
        </DialogContent>
      )}
    </Dialog>
  );
}

function RecordForm({ clientId, currency, done }: { clientId: string; currency: string; done: () => void }) {
  const [draft, setDraft] = useState<Draft>({ kind: "", method: "", amount: "", currency, received_on: "", reference: "", note: "" });
  const [shown, setShown] = useState<Record<string, string>>({});
  const [error, setError] = useState<unknown>(null);
  const [warning, setWarning] = useState<ApiError | null>(null);
  const [reason, setReason] = useState<DuplicateReason | "">("");
  const [record, recording] = useRecordPaymentMutation();
  const fields = fieldErrors(error);

  const set = (patch: Partial<Draft>) => {
    setDraft((current) => ({ ...current, ...patch }));
    if (Object.keys(patch).some((key) => key !== "note")) {
      setWarning(null);
      setReason("");
    }
  };

  function read() {
    const errors: Record<string, string> = {};
    if (!draft.kind) errors.kind = "Choose a payment or a refund.";
    if (!draft.method) errors.method = "Choose how the money came.";
    const code = draft.currency.trim();
    if (!CURRENCY_RE.test(code)) errors.currency = "Give a currency as its three-letter ISO code, in capitals.";
    const parsed = CURRENCY_RE.test(code) ? parseAmount(draft.amount, code) : { minor: null };
    if (parsed.error) errors.amount_minor = parsed.error;
    else if (!parsed.minor && CURRENCY_RE.test(code)) errors.amount_minor = "Give the amount above zero.";
    if (!draft.received_on) errors.received_on = "Choose the day the money was received.";
    else if (draft.received_on > cairoToday()) errors.received_on = "The day received cannot be in the future.";
    if (warning) {
      if (!reason) errors.duplicate_reason = "Choose why this is not a duplicate.";
      else if (reason === "other" && !draft.note.trim()) errors.note = "Explain the reason in the note.";
    }
    return { errors, minor: parsed.minor, code };
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (recording.isLoading) return; // a second click while the first is on its way sends nothing
    setError(null);
    const { errors, minor, code } = read();
    setShown(errors);
    if (Object.keys(errors).length || !minor || !draft.kind || !draft.method) return;
    const result = await record({
      clientId,
      kind: draft.kind,
      method: draft.method,
      amount_minor: minor,
      currency: code,
      received_on: draft.received_on,
      reference: draft.reference.trim() || null,
      note: draft.note.trim(),
      ...(warning && reason ? { confirm_duplicate: true as const, duplicate_reason: reason } : {}),
    });
    if (result.error) {
      if (isDuplicateWarning(result.error)) {
        setWarning(result.error as ApiError);
        setReason("");
        return;
      }
      setError(result.error);
      return;
    }
    toast.success(draft.kind === "refund" ? "Refund recorded." : "Payment recorded.");
    done();
  }

  const errorFor = (name: string) => <FormError message={shown[name] ?? fields[name]?.join(" ")} />;
  const matches = warning?.payments?.length ?? 0;
  return (
    <form onSubmit={submit} className="grid gap-4">
      <LabeledSelect label="Kind" value={draft.kind} onValueChange={(kind) => set({ kind: kind as Draft["kind"] })}
        options={[{ value: "", label: "Choose", disabled: true }, { value: "payment", label: "Payment received" }, { value: "refund", label: "Refund paid out" }]} />
      {errorFor("kind")}
      <LabeledSelect label="Method" value={draft.method} onValueChange={(method) => set({ method: method as PaymentMethod })}
        options={[{ value: "", label: "Choose", disabled: true }, ...Object.entries(METHOD_TEXT).map(([value, label]) => ({ value, label }))]} />
      {errorFor("method")}
      <Field label="Currency" hint="Its three-letter code, in capitals.">
        <Input maxLength={3} autoCapitalize="characters" value={draft.currency} onChange={(event) => set({ currency: event.target.value.toUpperCase() })} />
      </Field>
      {errorFor("currency")}
      <Field label="Amount">
        <Input inputMode="decimal" value={draft.amount} onChange={(event) => set({ amount: event.target.value })} />
      </Field>
      {errorFor("amount_minor")}
      <Field label="Received on">
        <DatePicker value={draft.received_on} onChange={(received_on) => set({ received_on })} />
      </Field>
      {errorFor("received_on")}
      <Field label="Reference" hint="The bank or transfer reference, if there is one.">
        <Input maxLength={100} value={draft.reference} onChange={(event) => set({ reference: event.target.value })} />
      </Field>
      {errorFor("reference")}
      <Field label="Note">
        <Textarea maxLength={500} value={draft.note} onChange={(event) => set({ note: event.target.value })} />
      </Field>
      {errorFor("note")}
      {warning && (
        <div role="alert" aria-label="Possible duplicate" className="rounded-lg border border-orange-300 bg-orange-50 p-4 space-y-3">
          <p className="flex items-start gap-2 text-sm font-medium">
            <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-orange-600" aria-hidden="true" />
            <span>{warningText(warning)}</span>
          </p>
          {matches > 0 && (
            <p className="text-sm text-muted-foreground">
              {matches === 1 ? "1 earlier row matches." : `${matches} earlier rows match.`} Nothing was recorded. Check the
              list; if this is a separate one, say why and record it anyway.
            </p>
          )}
          <LabeledSelect label="Why it is not a duplicate" value={reason} onValueChange={(value) => setReason(value as DuplicateReason)}
            options={[{ value: "", label: "Choose a reason", disabled: true }, ...Object.entries(DUPLICATE_REASON_TEXT).map(([value, label]) => ({ value, label }))]} />
          {errorFor("duplicate_reason")}
        </div>
      )}
      <FormError message={error && !Object.keys(fields).length ? paymentErrorText(error) : null} />
      <DialogFooter>
        <Button type="submit" disabled={recording.isLoading}>{warning ? "Record anyway" : "Record"}</Button>
      </DialogFooter>
    </form>
  );
}

/** Reverse a payment or a refund (finance.record_payment, a fresh code): a reversal row cancels it; nothing is deleted. */
function ReverseDialog({ payment }: { payment: Payment }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [shown, setShown] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [reverse, reversing] = useReversePaymentMutation();
  const what = labelOf(PAYMENT_KIND_TEXT, payment.kind).toLowerCase();

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (reversing.isLoading) return;
    setError(null);
    if (!reason.trim()) {
      setShown("Give the reason for the reversal.");
      return;
    }
    setShown("");
    const result = await reverse({ id: payment.id, reason: reason.trim() });
    if (result.error) {
      setError(result.error);
      return;
    }
    toast.success(payment.kind === "refund" ? "Refund reversed." : "Payment reversed.");
    setOpen(false);
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { setError(null); setShown(""); setOpen(next); }}>
      <DialogTrigger asChild>
        <Button type="button" size="sm" variant="outline" className="gap-2"><Undo2 className="h-4 w-4" aria-hidden="true" />Reverse</Button>
      </DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[560px]">
          <DialogHeader><DialogTitle>{`Reverse the ${what} of ${formatDay(payment.received_on)}?`}</DialogTitle></DialogHeader>
          <DialogDescription>
            {`A reversal row of the same amount, method and currency, dated today, cancels this ${what}. Nothing is deleted, and a reversal cannot itself be reversed: a mistake is recorded again. It asks for a code from your authenticator.`}
          </DialogDescription>
          <form onSubmit={submit} className="grid gap-4">
            <Field label="Reason">
              <Textarea maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
            </Field>
            <FormError message={shown || null} />
            <FormError message={error ? paymentErrorText(error) : null} />
            <DialogFooter>
              <Button type="submit" variant="destructive" disabled={reversing.isLoading}>Reverse</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      )}
    </Dialog>
  );
}
