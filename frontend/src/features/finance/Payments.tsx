import { Banknote, CirclePlus, Tag, TriangleAlert, Undo2 } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { Day } from "@/components/ui/day";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, FormError } from "@/components/ui/field";
import { FieldPair, SegmentField, SheetForm, SheetFrame } from "@/components/ui/form-sheet";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { LabeledSelect } from "@/components/ui/select-field";
import { Spinner } from "@/components/ui/spinner";
import { PHONE_CELL } from "@/components/crm/stickyColumn";
import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { financeReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { ASK_CURRENCY, useAmountCurrency } from "@/features/catalogs/amountCurrency";
import { useCurrencies } from "@/features/catalogs/currencies";
import { fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { useT } from "@/i18n";
import { cairoToday, formatDay } from "@/lib/datetime";
import { useNarrow } from "@/lib/useNarrow";

import {
  DUPLICATE_REASON_TEXT, METHOD_TEXT, PAYMENT_KIND_TEXT, PURPOSE_TEXT, SERVICE_TEXT, isDuplicateWarning, labelOf, paymentErrorText,
} from "./codes";
import { ClientPicker } from "./ContractDialogs";
import { ClientCurrenciesNote } from "./ClientCurrenciesNote";
import { useClientCurrencies } from "./clientCurrencies";
import { CurrencyField } from "./CurrencyField";
import {
  type DuplicateReason, type Invoice, type Payment, type PaymentKind, type PaymentMethod, type PaymentPurpose, type PaymentService, useGetClientPaymentsQuery, useGetFxRatesQuery, useAddPaymentReceiptMutation, useRecordPaymentMutation,
  useReversePaymentMutation, useTagPaymentPurposeMutation, useTagPaymentServiceMutation,
} from "./financeApi";
import { amountText, parseAmount } from "./format";
import { HOME, plainRate, rateProblem, rateString, worthInEgp } from "./fx";
import { useGetOpenInvoicesQuery } from "./page/financePageApi";
import { InvoiceOrPayment } from "./page/PlainWords";
import { ChosenReceipt, ReceiptDrop } from "./expenses/receipts";
import { useFinanceText } from "./text";

const KIND_BADGE: Record<PaymentKind, BadgeTone> = { payment: "ok", refund: "warn", reversal: "neutral" };

const rowId = (id: string) => `payment-${id}`;

/** Reverse stays in view when the table is wider than its box: the column is pinned to the end and the rest scrolls under it. */
const ACTION_CELL = "md:sticky md:end-0 md:bg-card md:shadow-[inset_1px_0_0_var(--color-line)] md:rtl:shadow-[inset_-1px_0_0_var(--color-line)]";

function RowLink({ to, children }: { to: string; children: ReactNode }) {
  return <a href={`#${rowId(to)}`} className="text-primary-text hover:underline">{children}</a>;
}

/** A sentence with a day in it, kept as a <time>. */
function WithDay({ text, day }: { text: string; day: string }) {
  const [before, after] = text.split("{day}");
  return <>{before}<Day value={day} />{after}</>;
}

/** What the API says about a row beyond its money: the confirmed duplicate and its reason, the reversal links. */
function Marks({ row, byId }: { row: Payment; byId: Map<string, Payment> }) {
  const { tx } = useFinanceText();
  const reversal = row.reversed_by ? byId.get(row.reversed_by) : undefined;
  const original = row.reverses ? byId.get(row.reverses) : undefined;
  return (
    <div className="flex flex-col items-start gap-1 text-sm">
      {row.duplicate_confirmed && (
        <span className="flex flex-wrap items-center gap-2">
          <StatusBadge tone="warn">{tx("Duplicate confirmed")}</StatusBadge>
          <span>{tx(labelOf(DUPLICATE_REASON_TEXT, row.duplicate_reason))}</span>
        </span>
      )}
      {row.reversed_by && (
        <span className="flex flex-wrap items-center gap-2">
          <StatusBadge tone="neutral">{tx("Reversed")}</StatusBadge>
          <RowLink to={row.reversed_by}>{reversal ? <WithDay text={tx("by the reversal of {day}")} day={reversal.received_on} /> : tx("by a reversal")}</RowLink>
        </span>
      )}
      {row.reverses && (
        <RowLink to={row.reverses}>
          {original ? <WithDay text={tx(original.kind === "refund" ? "Reverses the refund of {day}" : "Reverses the payment of {day}")} day={original.received_on} /> : tx("Reverses an earlier row")}
        </RowLink>
      )}
      {row.kind === "reversal" && row.reason && <span className="break-words text-t3">{tx("Reason: {reason}", { reason: row.reason })}</span>}
      {row.note && <span className="line-clamp-2 break-words text-t3">{row.note}</span>}
    </div>
  );
}

/** What the money is for and its service, as they count today, and the way to correct them. */
function PurposeCell({ row, canRecord }: { row: Payment; canRecord: boolean }) {
  const { tx } = useFinanceText();
  return (
    <div className="flex flex-col items-start gap-1">
      {row.purpose ? <span>{tx(labelOf(PURPOSE_TEXT, row.purpose))}</span> : <StatusBadge tone="warn">{tx("Not classified")}</StatusBadge>}
      {row.purpose && <span className="text-[12.5px] leading-[1.65] text-t3">{row.service ? labelOf(SERVICE_TEXT, row.service) : tx("No service")}</span>}
      {canRecord && row.kind !== "reversal" && !row.reversed_by && <ClassifyDialog payment={row} />}
    </div>
  );
}

/** One payment on a phone: everything the table's row says, and its Reverse button, without a sideways scroll. */
function PaymentCard({ row, byId, canRecord }: { row: Payment; byId: Map<string, Payment>; canRecord: boolean }) {
  const { tx, money } = useFinanceText();
  return (
    <li id={rowId(row.id)} className="space-y-3 rounded-lg border border-border p-4 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-base font-semibold tabular-nums">{money(row.amount_minor, row.currency)}</span>
        <StatusBadge dot tone={KIND_BADGE[row.kind] ?? "neutral"}>{tx(labelOf(PAYMENT_KIND_TEXT, row.kind))}</StatusBadge>
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 [&_dt]:text-t3">
        <dt>{tx("Received on")}</dt><dd><Day value={row.received_on} /></dd>
        <dt>{tx("Purpose")}</dt><dd><PurposeCell row={row} canRecord={canRecord} /></dd>
        <dt>{tx("Method")}</dt><dd>{tx(labelOf(METHOD_TEXT, row.method))}</dd>
        <dt>{tx("Reference")}</dt><dd className="break-all"><bdi dir="ltr">{row.reference ?? "—"}</bdi></dd>
      </dl>
      <Marks row={row} byId={byId} />
      {canRecord && row.kind !== "reversal" && !row.reversed_by && <ReverseDialog payment={row} />}
    </li>
  );
}

const SERVICE_OPTIONS = Object.entries(SERVICE_TEXT).map(([value, label]) => ({ value, label }));

/** A refund counts against a service only if it names it: the newest payment of the same kind of money suggests its own, if it has one. */
function suggestedFor(rows: Payment[], purpose: Draft["purpose"]): Payment | undefined {
  const newest = rows.find((row) => row.kind === "payment" && !row.reversed_by && row.purpose === purpose);
  return newest?.service ? newest : undefined;
}

/**
 * The Payments tab of a client's finance page (the Deal CRM's lead tabs; the list as the CRM's reservation fees
 * table): every payment, refund and reversal as the API gives it, newest first. A payment carries no invoice link
 * (F4): nothing here allocates one to an invoice. finance.record_payment records one and reverses one; each needs a
 * fresh code (step-up finance.payment).
 */
export function PaymentsTab({ clientId, canRecord, currency }: { clientId: string; canRecord: boolean; currency: string }) {
  const { tx, money } = useFinanceText();
  const payments = useGetClientPaymentsQuery(clientId);
  // the Amount is the 2nd column, after the date, so it shows without scrolling at every width
  const rows = payments.currentData?.results ?? [];
  const byId = new Map(rows.map((row) => [row.id, row]));
  const fallback = rows[0]?.currency ?? currency;
  const narrow = useNarrow();

  let body: ReactNode;
  if (payments.error) body = <QueryError title={tx("Could not load this client's payments")} error={payments.error} retry={payments.refetch} />;
  else if (!payments.currentData) body = <Spinner />;
  else if (!rows.length) {
    body = <EmptyState icon={Banknote} title={tx("No payment yet")}
      description={tx(canRecord ? "Record money received from the client with Record payment." : "Payments appear here once someone with finance.record_payment records them.")} />;
  } else if (narrow) {
    body = (
      <>
        <ul aria-label={tx("Payments · section")} className="space-y-3">
          {rows.map((row) => <PaymentCard key={row.id} row={row} byId={byId} canRecord={canRecord} />)}
        </ul>
        {payments.currentData.more && <p className="mt-3 text-[12.5px] leading-[1.65] text-t3">{tx("The newest 200 rows are shown.")}</p>}
      </>
    );
  } else {
    body = (
      <div className="overflow-x-auto">
        <Table aria-label={tx("Payments · section")} className="[&_td]:px-3 [&_th]:px-3">
          <TableHeader>
            <TableRow>
              <TableHead className={PHONE_CELL}>{tx("Received on")}</TableHead><TableHead className={PHONE_CELL}>{tx("Amount")}</TableHead><TableHead>{tx("Kind")}</TableHead><TableHead>{tx("Purpose")}</TableHead><TableHead>{tx("Method")}</TableHead><TableHead>{tx("Reference")}</TableHead>
              <TableHead>{tx("Details")}</TableHead>
              {canRecord && <TableHead className={ACTION_CELL}><span className="sr-only">{tx("Actions")}</span></TableHead>}
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((row) => (
              <TableRow key={row.id} id={rowId(row.id)}>
                <TableCell className={`whitespace-nowrap ${PHONE_CELL}`}><Day value={row.received_on} /></TableCell>
                <TableCell className={`whitespace-nowrap tabular-nums ${PHONE_CELL}`}>{money(row.amount_minor, row.currency)}</TableCell>
                <TableCell><StatusBadge dot tone={KIND_BADGE[row.kind] ?? "neutral"}>{tx(labelOf(PAYMENT_KIND_TEXT, row.kind))}</StatusBadge></TableCell>
                <TableCell className="whitespace-nowrap"><PurposeCell row={row} canRecord={canRecord} /></TableCell>
                <TableCell className="whitespace-nowrap">{tx(labelOf(METHOD_TEXT, row.method))}</TableCell>
                <TableCell className="break-all"><bdi dir="ltr">{row.reference ?? "—"}</bdi></TableCell>
                <TableCell className="min-w-44"><Marks row={row} byId={byId} /></TableCell>
                {canRecord && (
                  <TableCell className={ACTION_CELL}>
                    {row.kind !== "reversal" && !row.reversed_by && <ReverseDialog payment={row} />}
                  </TableCell>
                )}
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {payments.currentData.more && <p className="mt-3 text-[12.5px] leading-[1.65] text-t3">{tx("The newest 200 rows are shown.")}</p>}
      </div>
    );
  }
  return (
    <div className="space-y-4">
      {canRecord && payments.currentData && <div className="flex justify-end"><RecordPaymentDialog clientId={clientId} currency={fallback} rows={rows} /></div>}
      {body}
    </div>
  );
}

interface Draft {
  kind: "payment" | "refund";
  purpose: "" | PaymentPurpose;
  /** Asked for "other" money only; "none" is a person saying it is for no single service. */
  service: "" | "none" | PaymentService;
  method: "" | PaymentMethod;
  amount: string;
  currency: string;
  /** Typed; null: the rate entered for the month, if there is one. */
  fx_rate: string | null;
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
export function RecordPaymentDialog({ clientId, currency, rows, trigger }: { clientId: string; currency: string; rows: Payment[]; trigger?: ReactNode }) {
  const { tx } = useFinanceText();
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        {trigger ?? <Button type="button"><CirclePlus className="size-3.5" aria-hidden="true" /><span>{tx("Record payment")}</span></Button>}
      </DialogTrigger>
      {open && (
        <SheetFrame title={tx("Record payment")} description={tx("Money received from the client, or returned to it.")}>
          <RecordForm clientId={clientId} currency={currency} rows={rows} done={() => setOpen(false)} />
        </SheetFrame>
      )}
    </Dialog>
  );
}

/** The invoice "Mark paid" was pressed on. */
export type PaidInvoice = Pick<Invoice, "id" | "number" | "currency" | "open_minor">;

/**
 * The form itself. Without a `clientId` it asks for the client first. A payment can say which open invoice it pays: the
 * API's suggestions are offered and none is chosen for the person.
 */
export function RecordForm({ clientId: known, currency, rows: given, invoice, done }: { clientId?: string; currency: string; /** The client's payments; read here when the client is chosen in the form. */ rows?: Payment[]; invoice?: PaidInvoice; done: () => void }) {
  const [picked, setPicked] = useState("");
  const clientId = known ?? picked;
  const theirs = useGetClientPaymentsQuery(clientId, { skip: Boolean(given) || !clientId });
  const rows = given ?? theirs.currentData?.results ?? [];
  const me = useMe();
  const readsInvoices = hasPermission(me, "finance.view");
  const [pays, setPays] = useState(invoice?.id ?? "");
  const { tx, day, money } = useFinanceText();
  const { language } = useT();
  // money for a client, or back to it, can always be in a currency it already deals in, hidden or not
  const dealtIn = useClientCurrencies(clientId);
  const own = [invoice?.currency ?? "", currency, ...rows.map((row) => row.currency), ...dealtIn.codes];
  const list = useCurrencies(...own);
  const [typedDraft, setDraft] = useState<Omit<Draft, "currency" | "fx_rate">>({ kind: "payment", purpose: "", service: "", method: "", amount: invoice?.open_minor ? amountText(invoice.open_minor, invoice.currency) : "", received_on: "", reference: "", note: "" });
  const unread = dealtIn.loading || (theirs.isFetching && !theirs.currentData);
  const inCurrency = useAmountCurrency({ list, amount: typedDraft.amount, automatic: list.preselect, starts: invoice?.currency || currency, pending: unread });
  const draft: Draft = { ...typedDraft, currency: inCurrency.currency, fx_rate: inCurrency.rate };
  const [shown, setShown] = useState<Record<string, string>>({});
  const [error, setError] = useState<unknown>(null);
  const [warning, setWarning] = useState<ApiError | null>(null);
  const [reason, setReason] = useState<DuplicateReason | "">("");
  const [record, recording] = useRecordPaymentMutation();
  const [receipt, setReceipt] = useState<File | null>(null);
  const [receiptProblem, setReceiptProblem] = useState<string | null>(null);
  const [attach, attaching] = useAddPaymentReceiptMutation();
  const busy = recording.isLoading || attaching.isLoading;
  const fields = fieldErrors(error);
  const typed = parseAmount(draft.amount, draft.currency).minor ?? undefined;
  const open = useGetOpenInvoicesQuery({ clientId, currency: draft.currency, amount_minor: typed }, { skip: !clientId || !readsInvoices || Boolean(invoice) || draft.kind !== "payment" });
  const offered = draft.kind === "payment" ? open.data?.results.filter((row) => row.currency === draft.currency) ?? [] : [];
  const target = draft.kind !== "payment" ? undefined : invoice ?? offered.find((row) => row.id === pays);
  // more than the invoice has open: only what is open is linked to it, the rest of the payment stays free
  const extra = Boolean(target?.open_minor && typed && typed > target.open_minor);

  const set = (patch: Partial<Draft>) => {
    const { currency: code, fx_rate: typedRate, ...rest } = patch;
    if (code !== undefined) inCurrency.choose(code);
    if (typedRate != null) inCurrency.typeRate(typedRate);
    setDraft((current) => ({ ...current, ...rest }));
    // what was wrong with a field goes when it changes (the service also follows the kind and the purpose)
    setShown((current) => Object.fromEntries(Object.entries(current).filter(([key]) => !(key.replace("_minor", "") in patch) && !(key === "service" && ("kind" in patch || "purpose" in patch)))));
    if (Object.keys(patch).some((key) => key !== "note")) {
      setWarning(null);
      setReason("");
    }
  };

  // the service is asked for money that does not follow from its purpose; a refund starts from the payment it likely returns
  const asksService = draft.purpose === "other";
  const suggested = draft.kind === "refund" && asksService ? suggestedFor(rows, draft.purpose) : undefined;
  const service = draft.service || suggested?.service || "";

  // money in another currency says what it was worth that day: the month's entered rate to start from, or a typed one
  const foreign = draft.currency !== "" && draft.currency !== HOME;
  const rates = useGetFxRatesQuery(undefined, { skip: !foreign || !financeReaders.some((key) => hasPermission(me, key)) });
  const monthRate = rates.currentData?.results.find((row) => row.current && row.month.slice(0, 7) === draft.received_on.slice(0, 7) && row.from_currency === draft.currency && row.to_currency === HOME)?.rate;
  const automatic = draft.fx_rate === null && monthRate !== undefined;
  const rateText = draft.fx_rate ?? (monthRate ? plainRate(monthRate) : "");
  const rate = foreign ? rateString(rateText) : null;
  const typedMinor = parseAmount(draft.amount, draft.currency).minor;

  function read() {
    const errors: Record<string, string> = {};
    if (!clientId) errors.client = "Choose a client.";
    if (!draft.purpose) errors.purpose = "Choose what the money is for.";
    if (asksService && !service) errors.service = "Choose the service, or that it is for none.";
    if (!draft.method) errors.method = "Choose how the money came.";
    const code = draft.currency;
    const parsed = parseAmount(draft.amount, code);
    if (parsed.error) errors.amount_minor = parsed.error;
    else if (!parsed.minor) errors.amount_minor = "Give the amount above zero.";
    if (!code) errors.currency = "Choose a currency.";
    if (foreign && !rateText.trim()) errors.fx_rate = "Write what one unit of the currency was worth in EGP that day.";
    else if (foreign && !rate) errors.fx_rate = rateProblem(rateText);
    if (!draft.received_on) errors.received_on = "Choose the day the money was received.";
    else if (draft.received_on > cairoToday()) errors.received_on = "The day received cannot be in the future.";
    if (warning) {
      if (!reason) errors.duplicate_reason = "Choose why this is not a duplicate.";
      else if (reason === "other" && !draft.note.trim()) errors.note = "Explain the reason in the note.";
    }
    if (target && target.currency !== code) errors.currency = "The payment and the invoice are in two currencies, and nothing is converted.";
    return { errors, minor: parsed.minor, code };
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return; // a second click while the first is on its way sends nothing
    setError(null);
    const { errors, minor, code } = read();
    setShown(errors);
    if (Object.keys(errors).length || !minor || !draft.purpose || !draft.method) return;
    const result = await record({
      clientId,
      kind: draft.kind,
      purpose: draft.purpose,
      ...(asksService && service && service !== "none" ? { service } : {}),
      method: draft.method,
      amount_minor: minor,
      currency: code,
      ...(rate ? { fx_rate: rate } : {}),
      received_on: draft.received_on,
      reference: draft.reference.trim() || null,
      note: draft.note.trim(),
      ...(target ? { invoice: target.id, ...(extra ? { allocate_minor: target.open_minor! } : {}) } : {}),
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
    // the money is recorded now whatever happens to the file: saving again would record it twice
    const saved = tx(draft.kind === "refund" ? "Refund recorded." : "Payment recorded.");
    // said before the second code is asked for, so it does not look as if the first one failed
    if (receipt) toast.success(saved, { description: tx("One more code, for the receipt.") });
    const attached = receipt ? await attach({ id: result.data.id, file: receipt }) : null;
    if (attached?.error) {
      toast.warning(tx(draft.kind === "refund" ? "The refund is saved, but the receipt is not attached" : "The payment is saved, but the receipt is not attached"), {
        duration: 15_000,
        description: `${tx(paymentErrorText(attached.error))} ${tx("Open it from Finance, Payments, and attach it there. Do not record it again.")}`,
      });
    } else toast.success(receipt ? tx("Receipt attached") : saved);
    done();
  }

  const errorFor = (name: string) => (shown[name] ? tx(shown[name]) : fields[name]?.map((message) => tx(message)).join(" "));
  const matches = warning?.payments?.length ?? 0;
  return (
    <SheetForm onSubmit={submit} busy={busy} disabled={inCurrency.blocked} submit={tx(warning ? "Record anyway" : draft.kind === "refund" ? "Record refund" : "Record payment")}
      note={tx("After you save, this cannot be edited. If something is wrong, you reverse it and record it again. Saving asks for a code from your authenticator.")}
      error={error && !Object.keys(fields).length ? tx(paymentErrorText(error)) : null}>
      {!invoice && <InvoiceOrPayment />}
      {known === undefined && <ClientPicker value={picked} onChange={(next) => { setPicked(next); setPays(""); setWarning(null); setShown((errors) => ({ ...errors, client: "" })); }} error={errorFor("client")} />}
      {invoice && (
        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1 rounded-xl bg-soft px-3.5 py-3 text-[13px] text-t2">
          <span>{tx("Pays invoice {number}", { number: invoice.number ?? "" })}</span>
          {invoice.open_minor != null && <span className="ms-auto font-semibold text-t1">{tx("{amount} open", { amount: money(invoice.open_minor, invoice.currency) })}</span>}
        </div>
      )}
      {!invoice && <SegmentField required label={tx("Kind")} value={draft.kind} onValueChange={(kind) => set({ kind: kind as Draft["kind"] })} error={errorFor("kind")}
        options={[{ value: "payment", label: tx("Payment received") }, { value: "refund", label: tx("Refund paid out") }]} />}
      <FieldPair>
        <Field required label={tx("Received on")} error={errorFor("received_on")}>
          <DatePicker placeholder={tx("Pick a date")} value={draft.received_on} onChange={(received_on) => set({ received_on })} />
        </Field>
        <LabeledSelect required label={tx("What it is for")} value={draft.purpose} onValueChange={(purpose) => set({ purpose: purpose as PaymentPurpose })} hint={tx("Only upfront order money changes the client's balance.")}
          options={[{ value: "", label: tx("Choose"), disabled: true }, ...Object.entries(PURPOSE_TEXT).map(([value, label]) => ({ value, label: tx(label) }))]}
          error={errorFor("purpose")} />
      </FieldPair>
      {asksService && (
        <LabeledSelect required label={tx("Service")} value={service} onValueChange={(next) => set({ service: next as Draft["service"] })}
          hint={suggested && !draft.service ? tx("Taken from the payment of {day}. Change it if the refund is for something else.", { day: day(suggested.received_on) }) : undefined}
          options={[{ value: "", label: tx("Choose"), disabled: true }, ...SERVICE_OPTIONS, { value: "none", label: tx("No single service") }]}
          error={errorFor("service")} />
      )}
      <FieldPair>
        <Field required label={tx("Amount")} error={errorFor("amount_minor")}>
          <Input inputMode="decimal" dir="ltr" placeholder="0.00" className="font-mono tabular-nums" value={draft.amount} onChange={(event) => set({ amount: event.target.value })} />
        </Field>
        <div className="flex min-w-0 flex-col gap-1.5">
          <CurrencyField value={draft.currency} own={own} pending={unread} onChange={(next) => set({ currency: next })} error={inCurrency.asks ? tx(ASK_CURRENCY) : errorFor("currency")} />
          <ClientCurrenciesNote from={dealtIn} />
        </div>
      </FieldPair>
      {foreign && (
        <FieldPair>
          <Field required label={tx("Rate to EGP")} error={errorFor("fx_rate")}
            hint={automatic ? tx("The rate entered for this month. Change it if the bank used another one.") : tx("What 1 {currency} was worth in EGP that day, from the bank statement.", { currency: draft.currency })}>
            <Input inputMode="decimal" dir="ltr" placeholder="0.00" className="font-mono tabular-nums" value={rateText} onChange={(event) => set({ fx_rate: event.target.value })} />
          </Field>
          <div className="flex min-w-0 flex-col gap-1.5">
            <span className="text-meta font-medium text-t2">{tx("Worth in EGP")}</span>
            <output aria-label={tx("Worth in EGP")} className="flex min-h-8 items-center break-words text-[15px] font-semibold tabular-nums text-t1">{rate && typedMinor ? money(worthInEgp(typedMinor, draft.currency, rate), HOME) : "—"}</output>
          </div>
        </FieldPair>
      )}
      {extra && <p className="m-0 text-[12.5px] leading-[1.65] text-t3">{tx("This is more than the invoice has open. {amount} pays the invoice; the rest stays on the client's payment, linked to nothing.", { amount: money(target!.open_minor, target!.currency) })}</p>}
      {!invoice && offered.length > 0 && (
        <LabeledSelect label={tx("Which invoice it pays")} value={pays} onValueChange={setPays} error={errorFor("invoice")} hint={tx("Leave it if you do not know. You can link it later from the payment.")}
          options={[{ value: "", label: tx("No invoice yet · control") }, ...offered.map((row) => ({ value: row.id, label: [row.number, row.open_minor === null ? null : money(row.open_minor, row.currency), row.exact ? tx("same amount") : null].filter(Boolean).join(" · ") }))]} />
      )}
      <SegmentField required label={tx("Method")} value={draft.method} onValueChange={(method) => set({ method: method as PaymentMethod })} error={errorFor("method")}
        options={Object.entries(METHOD_TEXT).map(([value, label]) => ({ value, label: tx(label) }))} />
      <Field label={tx("Reference")} hint={tx("The bank or transfer reference, if there is one.")} error={errorFor("reference")}>
        <Input maxLength={100} value={draft.reference} onChange={(event) => set({ reference: event.target.value })} />
      </Field>
      <Field label={tx("Note")} error={errorFor("note")}>
        <Input maxLength={500} value={draft.note} onChange={(event) => set({ note: event.target.value })} />
      </Field>
      <div role="group" aria-label={tx("Receipt")} className="flex min-w-0 flex-col gap-1.5">
        <span className="text-meta font-medium text-t2">{tx("Receipt")}</span>
        {receipt ? <ChosenReceipt file={receipt} onRemove={() => setReceipt(null)} /> : <ReceiptDrop disabled={busy} onFile={setReceipt} onProblem={setReceiptProblem} />}
        {receipt && <p className="m-0 text-[12.5px] leading-[1.5] text-t3">{tx("You will confirm twice: once for the money, once for the receipt.")}</p>}
        {receiptProblem && <p role="alert" className="m-0 text-[12.5px] leading-[1.5] text-bad">{tx(receiptProblem)}</p>}
      </div>
      {warning && (
        <div role="alert" aria-label={tx("Possible duplicate")} className="rounded-lg bg-warn-tint px-3.5 py-3 text-[12.5px] leading-[1.65] text-warn-text space-y-3">
          <p className="m-0 flex items-start gap-2 font-medium">
            <TriangleAlert className="mt-[3px] size-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
            <span>{language === "ar" ? tx(paymentErrorText(warning)) : warningText(warning)}</span>
          </p>
          {matches > 0 && (
            <p className="m-0">
              {matches === 1 ? tx("1 earlier row matches.") : tx("{count} earlier rows match.", { count: matches })} {tx("Nothing was recorded. Check the list; if this is a separate one, say why and record it anyway.")}
            </p>
          )}
          <LabeledSelect label={tx("Why it is not a duplicate")} value={reason} onValueChange={(value) => setReason(value as DuplicateReason)}
            options={[{ value: "", label: tx("Choose a reason"), disabled: true }, ...Object.entries(DUPLICATE_REASON_TEXT).map(([value, label]) => ({ value, label: tx(label) }))]}
        error={errorFor("duplicate_reason")} />
        </div>
      )}
    </SheetForm>
  );
}

/**
 * Classify a payment or correct what it is for and its service (finance.record_payment). Each is its own append-only
 * record with its own version, so changing both asks for two codes: a code is single use.
 */
export function ClassifyDialog({ payment, close }: { payment: Payment; /** Already open, from a row's menu: how to close it. Without it, the dialog has its own button. */ close?: () => void }) {
  const { tx } = useFinanceText();
  const [own, setOwn] = useState(false);
  const open = close ? true : own;
  const setOpen = (next: boolean) => (close ? next || close() : setOwn(next));
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      {!close && (
        <DialogTrigger asChild>
          <Button type="button" size="sm" variant="ghost" className="-ms-2 h-7 gap-1.5 px-2 text-primary-text"><Tag className="h-3.5 w-3.5" aria-hidden="true" />{tx(payment.purpose ? "Change" : "Classify")}</Button>
        </DialogTrigger>
      )}
      {open && (
        <SheetFrame title={tx(payment.kind === "refund" ? "Classify the refund" : "Classify the payment")} description={tx("What it is for")}>
          <ClassifyForm payment={payment} done={() => setOpen(false)} />
        </SheetFrame>
      )}
    </Dialog>
  );
}

function ClassifyForm({ payment, done }: { payment: Payment; done: () => void }) {
  const { tx, money } = useFinanceText();
  const said = payment.service_from === "tag" && payment.service ? payment.service : "auto";
  // only what this person picked: an untouched field follows the saved row, also when someone else corrects it meanwhile
  const [picked, setPicked] = useState<{ purpose?: PaymentPurpose; service?: "auto" | PaymentService }>({});
  const purpose = picked.purpose ?? payment.purpose ?? "";
  // money newly said to be "other" has no service to follow from: it is asked for, never assumed
  const asks = purpose === "other" && payment.purpose !== "other" && said === "auto" && !picked.service;
  const service = picked.service ?? said;
  const [shown, setShown] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [tagPurpose, purposing] = useTagPaymentPurposeMutation();
  const [tagService, servicing] = useTagPaymentServiceMutation();
  const busy = purposing.isLoading || servicing.isLoading;

  /** Someone else's change: the choices are dropped, so saving again never puts back what they corrected. */
  function refuse(refusal: unknown) {
    if ((refusal as ApiError).code === "stale_version") setPicked({});
    setError(refusal);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setError(null);
    if (!purpose) return setShown("Choose what the money is for.");
    if (asks) return setShown("Choose the service, or that it is for none.");
    if (purpose === payment.purpose && service === said) return setShown("Nothing is changed.");
    setShown("");
    if (purpose !== payment.purpose) {
      const result = await tagPurpose({ id: payment.id, purpose, version: payment.purpose_version });
      if (result.error) return refuse(result.error);
    }
    if (service !== said) {
      const result = await tagService({ id: payment.id, service: service === "auto" ? null : service, version: payment.service_version });
      if (result.error) {
        if (purpose !== payment.purpose) setShown("What it is for was saved. The service was not:");
        return refuse(result.error);
      }
    }
    toast.success(tx("Classification saved."));
    done();
  }

  return (
    <SheetForm onSubmit={submit} busy={busy} submit={tx("Save")} error={error ? tx(paymentErrorText(error)) : null}
      note={tx("The amount and the day stay as they were recorded, and every change is kept in the audit log. Each changed field asks for its own code from your authenticator.")}>
      <dl className="m-0 grid grid-cols-2 gap-x-3.5 rounded-xl bg-soft px-3.5 py-3">
        <div className="flex flex-col gap-1"><dt className="text-[12.5px] font-medium text-t2">{tx("Amount")}</dt><dd className="m-0 text-[13.5px] font-semibold text-t1">{money(payment.amount_minor, payment.currency)}</dd></div>
        <div className="flex flex-col gap-1"><dt className="text-[12.5px] font-medium text-t2">{tx("Received on")}</dt><dd className="m-0 text-[13.5px] text-t1"><Day value={payment.received_on} /></dd></div>
      </dl>
      <LabeledSelect required label={tx("What it is for")} value={purpose} onValueChange={(next) => setPicked((current) => ({ ...current, purpose: next as PaymentPurpose }))} hint={tx("Only upfront order money changes the client's balance.")}
        options={[{ value: "", label: tx("Choose"), disabled: true }, ...Object.entries(PURPOSE_TEXT).map(([value, label]) => ({ value, label: tx(label) }))]} />
      <LabeledSelect required label={tx("Service")} value={asks ? "" : service} onValueChange={(next) => setPicked((current) => ({ ...current, service: next as "auto" | PaymentService }))}
        options={[...(asks ? [{ value: "", label: tx("Choose"), disabled: true }] : []), { value: "auto", label: purpose === "upfront" || purpose === "revenue_share" ? tx("LMS (from what it is for)") : tx("No single service") }, ...SERVICE_OPTIONS]}
        error={shown ? tx(shown) : null} />
      {(error as ApiError | null)?.code === "stale_version" && <p className="text-[12.5px] leading-[1.65] text-t3">{tx("The form now shows the payment as it is saved. Choose again if it still needs a change.")}</p>}
    </SheetForm>
  );
}

/** Reverse a payment or a refund (finance.record_payment, a fresh code): a reversal row cancels it; nothing is deleted. */
export function ReverseDialog({ payment, close }: { payment: Payment; /** Already open, from a row's menu: how to close it. Without it, the dialog has its own button. */ close?: () => void }) {
  const { tx, day } = useFinanceText();
  const [own, setOwn] = useState(false);
  const open = close ? true : own;
  const setOpen = (next: boolean) => (close ? next || close() : setOwn(next));
  const [reason, setReason] = useState("");
  const [shown, setShown] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [reverse, reversing] = useReversePaymentMutation();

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
    toast.success(tx(payment.kind === "refund" ? "Refund reversed." : "Payment reversed."));
    setOpen(false);
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { setError(null); setShown(""); setOpen(next); }}>
      {!close && (
        <DialogTrigger asChild>
          <Button type="button" size="sm" variant="outline" className="gap-2"><Undo2 className="h-4 w-4" aria-hidden="true" />{tx("Reverse")}</Button>
        </DialogTrigger>
      )}
      {open && (
        <DialogContent>
          <DialogHeader><DialogTitle>{tx(payment.kind === "refund" ? "Reverse the refund of {day}?" : "Reverse the payment of {day}?", { day: day(payment.received_on) })}</DialogTitle></DialogHeader>
          <DialogDescription>
            {tx(payment.kind === "refund" ? "A reversal row of the same amount, method and currency, dated today, cancels this refund." : "A reversal row of the same amount, method and currency, dated today, cancels this payment.")} {tx("Nothing is deleted, and a reversal cannot itself be reversed: a mistake is recorded again. It asks for a code from your authenticator.")}
          </DialogDescription>
          <form onSubmit={submit} className="grid gap-4">
            <Field required label={tx("Reason")} error={shown ? tx(shown) : null}>
              <Textarea maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
            </Field>
            <FormError message={error ? tx(paymentErrorText(error)) : null} />
            <DialogFooter>
              <DialogClose asChild><Button type="button" variant="secondary">{tx("Cancel")}</Button></DialogClose>
              <Button type="submit" variant="dangerConfirm" disabled={reversing.isLoading}>{tx("Reverse")}</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      )}
    </Dialog>
  );
}
