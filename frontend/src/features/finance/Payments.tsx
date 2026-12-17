import { Banknote, CirclePlus, CornerDownRight, TriangleAlert, Undo2 } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { toast } from "sonner";

import { Dot } from "@/components/ds/Dot";
import { Tag } from "@/components/ds/Tag";
import { PHONE_CELL } from "@/components/crm/stickyColumn";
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
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { useT } from "@/i18n";
import { fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { cairoToday, formatDay } from "@/lib/datetime";
import { useNarrow } from "@/lib/useNarrow";

import { errorCode, isDuplicateWarning, paymentErrorText } from "./codes";
import {
  type ApplyResult, type DuplicateReason, type Invoice, type Payment, type PaymentAnswer, type PaymentKind, type PaymentMethod,
  useApplyPaymentMutation, useGetClientPaymentsQuery, useGetInvoicesQuery, useRecordPaymentMutation, useReversePaymentMutation,
  useUndoPaymentMutation,
} from "./financeApi";
import { CURRENCY_RE, amountText, formatMinor, parseAmount } from "./format";
import { PaymentResultLine } from "./PaymentResult";

type T = ReturnType<typeof useT>["t"];

const METHODS: PaymentMethod[] = ["bank_transfer", "instapay", "wallet", "cash", "other"];
const DUPLICATE_REASONS: DuplicateReason[] = ["separate_payment", "other"];
const kindText = (t: T, kind: PaymentKind) => t(`payments.kind.${kind}`);
const methodText = (t: T, method: PaymentMethod) => t(`payments.method.${method}`);
/** A kind inside a sentence ("Reverses the payment of …"): lower case in English, the same word in Arabic. */
const kindInText = (t: T, kind: PaymentKind) => kindText(t, kind).toLowerCase();

const rowId = (id: string) => `payment-${id}`;

function RowLink({ to, children }: { to: string; children: ReactNode }) {
  return <a href={`#${rowId(to)}`} className="text-primary hover:underline">{children}</a>;
}

/** What the API says about a row beyond its money: the confirmed duplicate and its reason, the reversal links. */
function Marks({ row, byId }: { row: Payment; byId: Map<string, Payment> }) {
  const { t } = useT();
  const reversal = row.reversed_by ? byId.get(row.reversed_by) : undefined;
  const original = row.reverses ? byId.get(row.reverses) : undefined;
  return (
    <div className="flex flex-col items-start gap-1 text-sm">
      {row.duplicate_confirmed && row.duplicate_reason && (
        <span className="flex flex-wrap items-center gap-2">
          <Tag>{t("payments.mark.duplicate")}</Tag>
          <span>{t(`payments.dupReason.${row.duplicate_reason}`)}</span>
        </span>
      )}
      {row.reversed_by && (
        <span className="flex flex-wrap items-center gap-2">
          <Dot status="neutral" /><span>{t("payments.mark.reversed")}</span>
          <RowLink to={row.reversed_by}>
            {reversal ? t("payments.mark.reversedOn", { date: formatDay(reversal.received_on) }) : t("payments.mark.reversedSomewhere")}
          </RowLink>
        </span>
      )}
      {row.reverses && (
        <RowLink to={row.reverses}>
          {original
            ? t("payments.mark.reverses", { kind: kindInText(t, original.kind), date: formatDay(original.received_on) })
            : t("payments.mark.reversesSomething")}
        </RowLink>
      )}
      {row.kind === "reversal" && row.reason && <span className="break-words text-muted-foreground">{t("payments.mark.reason", { reason: row.reason })}</span>}
      {row.note && <span className="line-clamp-2 break-words text-muted-foreground">{row.note}</span>}
    </div>
  );
}

/**
 * "Applied to INV-0012 (full), INV-0013 (EGP 2,000.00)" and the credit left, as the API gives them, with Undo or Apply
 * right under the words they act on.
 */
function Applied({ row, actions }: { row: Payment; actions?: ReactNode }) {
  const { t } = useT();
  if (row.kind !== "payment" || row.reversed_by) return null;
  const list = (row.applied_to ?? []).map((item) => {
    const number = item.invoice_number;
    if (item.amount_minor === null) return number;
    return item.left_minor === 0
      ? t("payments.applied.full", { number })
      : t("payments.applied.part", { number, amount: formatMinor(item.amount_minor, row.currency) });
  });
  const credit = row.credit_minor ?? 0;
  if (!list.length && credit <= 0 && !actions) return null;
  return (
    <div className="flex flex-col items-start gap-1 text-sm">
      {list.length > 0 && (
        <span className="flex items-start gap-1.5 text-t1">
          <CornerDownRight className="mt-0.5 h-3.5 w-3.5 shrink-0 text-t3 rtl:-scale-x-100" aria-hidden="true" />
          <span>{t("payments.applied.to", { list: list.join(t("payments.list.separator")) })}</span>
        </span>
      )}
      {credit > 0 && <span className="text-t3">{t("payments.credit", { amount: formatMinor(credit, row.currency) })}</span>}
      {actions}
    </div>
  );
}

/** The open invoices the person reads (issued or overdue, something owed), oldest first: what a payment will pay. */
function openInvoices(invoices: Invoice[] | undefined): Invoice[] {
  return (invoices ?? [])
    .filter((row) => (row.status === "issued" || row.status === "overdue") && (row.outstanding_minor ?? 0) > 0)
    .sort((a, b) => (a.due_on ?? "").localeCompare(b.due_on ?? "") || (a.number ?? "").localeCompare(b.number ?? ""));
}

export interface Defaults {
  currency: string;
  method: PaymentMethod | "";
  owed: number | null;
}

/**
 * What a new payment starts with: received today, a payment received, the method last used for this client, the
 * currency of its oldest open invoice (else the contract's), and everything still owed in that currency as the amount.
 * Every value can be changed.
 */
function defaultsOf(rows: Payment[], invoices: Invoice[] | undefined, contractCurrency: string): Defaults {
  const open = openInvoices(invoices);
  const currency = open[0]?.currency ?? (contractCurrency || rows[0]?.currency || "");
  const owing = open.filter((row) => row.currency === currency);
  const owed = owing.length ? owing.reduce((sum, row) => sum + (row.outstanding_minor ?? 0), 0) : null;
  const method = rows.find((row) => row.kind === "payment")?.method ?? "";
  return { currency, method, owed };
}

/**
 * The Payments tab of a client's finance page: every payment, refund and reversal, newest first. A payment received
 * is applied to the oldest open invoices when it is saved; the line above the list says what happened, with Undo.
 * Recording, undoing, applying and reversing use a fresh code (the payment's step-up).
 */
export function PaymentsTab({ clientId, canRecord, readsInvoices, currency }: { clientId: string; canRecord: boolean; readsInvoices: boolean; currency: string }) {
  const { t } = useT();
  const payments = useGetClientPaymentsQuery(clientId);
  const invoices = useGetInvoicesQuery({ client: clientId }, { skip: !readsInvoices });
  // On a phone the Amount is the 2nd column (after the date), so it shows without scrolling; on a desktop it keeps its place.
  const narrow = useNarrow();
  const rows = payments.currentData?.results ?? [];
  const byId = new Map(rows.map((row) => [row.id, row]));
  const [last, setLast] = useState<{ paymentId: string; result: ApplyResult } | null>(null);
  const [lineError, setLineError] = useState<string | null>(null);
  const [undo, undoing] = useUndoPaymentMutation();

  // the toast never carries an amount (the result line does, on the page)
  const show = (answer: PaymentAnswer, toastKey: "payments.toast.recorded" | "payments.toast.applied" = "payments.toast.recorded") => {
    setLineError(null);
    if (answer.result) {
      setLast({ paymentId: answer.id, result: answer.result });
      toast.success(t(toastKey));
    } else {
      setLast(null);
      toast.success(t("payments.result.refund"));
    }
  };

  async function undoLast() {
    if (!last || undoing.isLoading) return;
    setLineError(null);
    const response = await undo(last.paymentId);
    if (response.error) setLineError(paymentErrorText(response.error, t));
    else {
      if (response.data.result) setLast({ paymentId: response.data.id, result: response.data.result });
      toast.success(t("payments.toast.undone"));
    }
  }

  const lastRow = last ? byId.get(last.paymentId) : undefined;
  const canUndoLast = canRecord && readsInvoices && last?.result.outcome === "applied" && (lastRow ? lastRow.can_undo : true);

  let body: ReactNode;
  if (payments.error) body = <QueryError title={t("payments.loadError")} error={payments.error} retry={payments.refetch} />;
  else if (!payments.currentData) body = <Spinner />;
  else if (!rows.length) {
    body = <EmptyState icon={Banknote} title={t("payments.empty.title")} description={canRecord ? t("payments.empty.canRecord") : t("payments.empty.readOnly")} />;
  } else {
    const amountHead = <TableHead className={`text-end ${PHONE_CELL}`}>{t("payments.col.amount")}</TableHead>;
    body = (
      <div className="@container overflow-x-auto">
        <Table aria-label={t("payments.table")}>
          <TableHeader>
            <TableRow>
              <TableHead className={PHONE_CELL}>{t("payments.col.received")}</TableHead>{narrow && amountHead}<TableHead>{t("payments.col.kind")}</TableHead>
              <TableHead>{t("payments.col.method")}</TableHead><TableHead>{t("payments.col.reference")}</TableHead>
              {!narrow && amountHead}<TableHead>{t("payments.col.details")}</TableHead>
              {canRecord && <TableHead><span className="sr-only">{t("payments.col.actions")}</span></TableHead>}
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((row) => {
              const amount = <TableCell className={`whitespace-nowrap text-end tabular-nums ${PHONE_CELL}`}>{formatMinor(row.amount_minor, row.currency)}</TableCell>;
              return (
                <TableRow key={row.id} id={rowId(row.id)}>
                  <TableCell className={`whitespace-nowrap ${PHONE_CELL}`}><Day value={row.received_on} /></TableCell>
                  {narrow && amount}
                  <TableCell><Tag>{kindText(t, row.kind)}</Tag></TableCell>
                  <TableCell className="whitespace-nowrap">{methodText(t, row.method)}</TableCell>
                  <TableCell className="max-w-40 whitespace-normal break-all">{row.reference ?? "—"}</TableCell>
                  {!narrow && amount}
                  <TableCell className="w-64 min-w-56 space-y-1.5 whitespace-normal">
                    {readsInvoices && <Applied row={row} actions={canRecord && (row.can_undo || row.can_apply) ? (
                      <div className="flex flex-wrap gap-1.5">
                        {row.can_undo && <UndoButton payment={row} shown={(answer) => setLast(answer.result ? { paymentId: answer.id, result: answer.result } : null)} />}
                        {row.can_apply && <ApplyButton payment={row} shown={(answer) => show(answer, "payments.toast.applied")} />}
                      </div>
                    ) : undefined} />}
                    <Marks row={row} byId={byId} />
                  </TableCell>
                  {canRecord && (
                    <TableCell>
                      <div className="flex flex-wrap justify-end gap-1.5">
                        {row.kind !== "reversal" && !row.reversed_by && <ReverseDialog payment={row} />}
                      </div>
                    </TableCell>
                  )}
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
        {payments.currentData.more && <p className="mt-3 text-sm text-muted-foreground">{t("payments.more")}</p>}
      </div>
    );
  }
  const defaults = defaultsOf(rows, invoices.currentData?.results, currency);
  return (
    <div className="space-y-4">
      {canRecord && payments.currentData && (
        <div className="flex justify-end"><RecordPaymentDialog clientId={clientId} defaults={defaults} done={show} /></div>
      )}
      {last && (
        <PaymentResultLine t={t} result={last.result} undo={canUndoLast ? () => void undoLast() : null} undoing={undoing.isLoading}
          error={lineError} hide={() => { setLast(null); setLineError(null); }} />
      )}
      {body}
    </div>
  );
}

function UndoButton({ payment, shown }: { payment: Payment; shown: (answer: PaymentAnswer) => void }) {
  const { t } = useT();
  const [undo, undoing] = useUndoPaymentMutation();
  const [error, setError] = useState<string | null>(null);
  async function run() {
    if (undoing.isLoading) return;
    setError(null);
    const response = await undo(payment.id);
    if (response.error) setError(paymentErrorText(response.error, t));
    else {
      shown(response.data);
      toast.success(t("payments.toast.undone"));
    }
  }
  return (
    <>
      <Button type="button" size="sm" variant="secondary" className="gap-1.5" disabled={undoing.isLoading} onClick={() => void run()}>
        <Undo2 className="h-3.5 w-3.5" aria-hidden="true" />{t("payments.undo")}
      </Button>
      {error && <p role="alert" className="basis-full text-sm text-red-600">{error}</p>}
    </>
  );
}

function ApplyButton({ payment, shown }: { payment: Payment; shown: (answer: PaymentAnswer) => void }) {
  const { t } = useT();
  const [apply, applying] = useApplyPaymentMutation();
  const [error, setError] = useState<string | null>(null);
  async function run() {
    if (applying.isLoading) return;
    setError(null);
    const response = await apply(payment.id);
    if (response.error) setError(paymentErrorText(response.error, t));
    else shown(response.data);
  }
  return (
    <>
      <Button type="button" size="sm" variant="secondary" disabled={applying.isLoading} onClick={() => void run()}>{t("payments.apply")}</Button>
      {error && <p role="alert" className="basis-full text-sm text-red-600">{error}</p>}
    </>
  );
}

interface Draft {
  kind: "payment" | "refund";
  method: "" | PaymentMethod;
  amount: string;
  currency: string;
  received_on: string;
  reference: string;
  note: string;
}

/**
 * A duplicate warning. In English, the server's own sentence, with its ISO day (the first match's, the only detail the
 * 409 gives) written as the panel writes days; in Arabic, the panel's sentence for the code.
 */
function warningText(error: ApiError, t: T, language: string): string {
  if (language !== "en" || !error.message) return paymentErrorText(error, t);
  return error.message.replace(/\b\d{4}-\d{2}-\d{2}\b/g, (day) => formatDay(day));
}

/** The question the server asks before it records a payment received (nothing is recorded, no code is spent). */
interface Question {
  code: "apply_choice" | "currency_not_open";
  currencies: string[];
}

function questionOf(error: unknown): Question | null {
  const code = errorCode(error);
  if (code !== "apply_choice" && code !== "currency_not_open") return null;
  return { code, currencies: (error as ApiError).currencies ?? [] };
}

/**
 * Record a payment or a refund. It starts filled in (`defaultsOf`). The server asks first, before any code is spent,
 * when it cannot tell: a duplicate warning (confirmed with a reason), or where the money goes (the client owes in
 * several currencies, or in none that matches). The confirmed request asks for its own fresh code.
 */
function RecordPaymentDialog({ clientId, defaults, done }: { clientId: string; defaults: Defaults; done: (answer: PaymentAnswer) => void }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button type="button" size="lg"><CirclePlus className="me-2 h-4 w-4" aria-hidden="true" /><span>{t("payments.record")}</span></Button>
      </DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[625px] max-h-[90vh] overflow-y-auto">
          <DialogHeader><DialogTitle>{t("payments.record")}</DialogTitle></DialogHeader>
          <DialogDescription>{t("payments.form.description")}</DialogDescription>
          <RecordForm clientId={clientId} defaults={defaults} done={(answer) => { setOpen(false); done(answer); }} />
        </DialogContent>
      )}
    </Dialog>
  );
}

function RecordForm({ clientId, defaults, done }: { clientId: string; defaults: Defaults; done: (answer: PaymentAnswer) => void }) {
  const { t, tc, language } = useT();
  const [draft, setDraft] = useState<Draft>({
    kind: "payment",
    method: defaults.method,
    amount: defaults.owed ? amountText(defaults.owed, defaults.currency) : "",
    currency: defaults.currency,
    received_on: cairoToday(),
    reference: "",
    note: "",
  });
  const [shown, setShown] = useState<Record<string, string>>({});
  const [error, setError] = useState<unknown>(null);
  const [warning, setWarning] = useState<ApiError | null>(null);
  const [question, setQuestion] = useState<Question | null>(null);
  const [reason, setReason] = useState<DuplicateReason | "">("");
  const [record, recording] = useRecordPaymentMutation();
  const fields = fieldErrors(error);

  const set = (patch: Partial<Draft>) => {
    setDraft((current) => ({ ...current, ...patch }));
    if (Object.keys(patch).some((key) => key !== "note")) {
      setWarning(null);
      setReason("");
      setQuestion(null);
    }
  };

  function read() {
    const errors: Record<string, string> = {};
    if (!draft.method) errors.method = t("payments.form.error.method");
    const code = draft.currency.trim();
    if (!CURRENCY_RE.test(code)) errors.currency = t("payments.form.error.currency");
    const parsed = CURRENCY_RE.test(code) ? parseAmount(draft.amount, code) : { minor: null };
    if (parsed.error) errors.amount_minor = t("payments.form.error.amountFormat");
    else if (!parsed.minor && CURRENCY_RE.test(code)) errors.amount_minor = t("payments.form.error.amount");
    if (!draft.received_on) errors.received_on = t("payments.form.error.received");
    else if (draft.received_on > cairoToday()) errors.received_on = t("payments.form.error.future");
    if (warning) {
      if (!reason) errors.duplicate_reason = t("payments.form.error.dupReason");
      else if (reason === "other" && !draft.note.trim()) errors.note = t("payments.form.error.note");
    }
    return { errors, minor: parsed.minor, code };
  }

  async function submit(apply?: boolean) {
    if (recording.isLoading) return; // a second click while the first is on its way sends nothing
    setError(null);
    const { errors, minor, code } = read();
    setShown(errors);
    if (Object.keys(errors).length || !minor || !draft.method) return;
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
      ...(apply === undefined ? {} : { apply }),
    });
    if (result.error) {
      if (isDuplicateWarning(result.error)) {
        setWarning(result.error as ApiError);
        setReason("");
        return;
      }
      const asked = questionOf(result.error);
      if (asked) {
        setQuestion(asked);
        return;
      }
      setError(result.error);
      return;
    }
    done(result.data);
  }

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    void submit();
  };
  const errorFor = (name: string) => <FormError message={shown[name] ?? fields[name]?.join(" ")} />;
  const matches = warning?.payments?.length ?? 0;
  const currency = draft.currency.trim();
  const owedHint = defaults.owed && currency === defaults.currency && draft.kind === "payment"
    ? t("payments.form.amountHint", { amount: formatMinor(defaults.owed, defaults.currency) })
    : undefined;
  return (
    <form onSubmit={onSubmit} className="grid gap-4">
      <LabeledSelect label={t("payments.form.kind")} value={draft.kind} onValueChange={(kind) => set(kind === "refund" ? { kind, amount: "" } : { kind: "payment" })}
        options={[{ value: "payment", label: t("payments.form.kindPayment") }, { value: "refund", label: t("payments.form.kindRefund") }]} />
      <LabeledSelect label={t("payments.form.method")} value={draft.method} onValueChange={(method) => set({ method: method as PaymentMethod })}
        options={[{ value: "", label: t("payments.form.choose"), disabled: true }, ...METHODS.map((value) => ({ value, label: methodText(t, value) }))]} />
      {errorFor("method")}
      <div className="grid gap-4 sm:grid-cols-[8rem_1fr]">
        <Field label={t("payments.form.currency")} hint={t("payments.form.currencyHint")}>
          <Input maxLength={3} autoCapitalize="characters" dir="ltr" value={draft.currency} onChange={(event) => set({ currency: event.target.value.toUpperCase() })} />
        </Field>
        <Field label={t("payments.form.amount")} hint={owedHint}>
          <Input inputMode="decimal" dir="ltr" value={draft.amount} onChange={(event) => set({ amount: event.target.value })} />
        </Field>
      </div>
      {errorFor("currency")}
      {errorFor("amount_minor")}
      <Field label={t("payments.form.received")}>
        <DatePicker value={draft.received_on} onChange={(received_on) => set({ received_on })} />
      </Field>
      {errorFor("received_on")}
      <Field label={t("payments.form.reference")} hint={t("payments.form.referenceHint")}>
        <Input maxLength={100} dir="ltr" value={draft.reference} onChange={(event) => set({ reference: event.target.value })} />
      </Field>
      {errorFor("reference")}
      <Field label={t("payments.form.note")}>
        <Textarea maxLength={500} value={draft.note} onChange={(event) => set({ note: event.target.value })} />
      </Field>
      {errorFor("note")}
      {warning && (
        <div role="alert" aria-label={t("payments.dup.label")} className="space-y-3 border-s-2 border-warning ps-4">
          <p className="flex items-start gap-2 text-sm font-medium">
            <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-orange-600" aria-hidden="true" />
            <span>{warningText(warning, t, language)}</span>
          </p>
          {matches > 0 && <p className="text-sm text-muted-foreground">{`${tc("payments.dup.matches", matches)} ${t("payments.dup.help")}`}</p>}
          <LabeledSelect label={t("payments.dup.why")} value={reason} onValueChange={(value) => setReason(value as DuplicateReason)}
            options={[{ value: "", label: t("payments.dup.choose"), disabled: true }, ...DUPLICATE_REASONS.map((value) => ({ value, label: t(`payments.dupReason.${value}`) }))]} />
          {errorFor("duplicate_reason")}
        </div>
      )}
      {question && (
        <div role="alert" aria-label={t("payments.ask.label")} className="space-y-3 border-s-2 border-line ps-4">
          <p className="text-sm font-medium text-t1">
            {question.code === "apply_choice"
              ? t("payments.ask.choice", { currencies: question.currencies.join(", "), currency })
              : t("payments.ask.notOpen", { currency, currencies: question.currencies.join(", ") })}
          </p>
          <div className="flex flex-wrap gap-2">
            {question.code === "apply_choice" && (
              <Button type="button" disabled={recording.isLoading} onClick={() => void submit(true)}>{t("payments.ask.apply", { currency })}</Button>
            )}
            <Button type="button" variant="secondary" disabled={recording.isLoading} onClick={() => void submit(false)}>{t("payments.ask.keep")}</Button>
          </div>
        </div>
      )}
      <FormError message={error && !Object.keys(fields).length ? paymentErrorText(error, t) : null} />
      {!question && (
        <DialogFooter>
          <Button type="submit" disabled={recording.isLoading}>{warning ? t("payments.form.submitAnyway") : t("payments.form.submit")}</Button>
        </DialogFooter>
      )}
    </form>
  );
}

/** Reverse a payment or a refund (a fresh code): a reversal row cancels it; nothing is deleted. */
function ReverseDialog({ payment }: { payment: Payment }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [shown, setShown] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [reverse, reversing] = useReversePaymentMutation();
  const what = kindInText(t, payment.kind);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (reversing.isLoading) return;
    setError(null);
    if (!reason.trim()) {
      setShown(t("payments.reverse.reasonRequired"));
      return;
    }
    setShown("");
    const result = await reverse({ id: payment.id, reason: reason.trim() });
    if (result.error) {
      setError(result.error);
      return;
    }
    toast.success(payment.kind === "refund" ? t("payments.reverse.doneRefund") : t("payments.reverse.donePayment"));
    setOpen(false);
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { setError(null); setShown(""); setOpen(next); }}>
      <DialogTrigger asChild>
        <Button type="button" size="sm" variant="secondary">{t("payments.reverse")}</Button>
      </DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[560px]">
          <DialogHeader><DialogTitle>{t("payments.reverse.title", { kind: what, date: formatDay(payment.received_on) })}</DialogTitle></DialogHeader>
          <DialogDescription>{t("payments.reverse.description", { kind: what })}</DialogDescription>
          <form onSubmit={submit} className="grid gap-4">
            <Field label={t("payments.reverse.reason")}>
              <Textarea maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
            </Field>
            <FormError message={shown || null} />
            <FormError message={error ? paymentErrorText(error, t) : null} />
            <DialogFooter>
              <Button type="submit" variant="destructive" disabled={reversing.isLoading}>{t("payments.reverse")}</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      )}
    </Dialog>
  );
}
