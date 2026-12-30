import { Undo2 } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { SheetBody, SheetFooter, SheetForm, SheetFrame } from "@/components/ui/form-sheet";
import { Input } from "@/components/ui/input";
import { LabeledSelect } from "@/components/ui/select-field";
import { StatusBadge } from "@/components/ui/status-badge";
import { Textarea } from "@/components/ui/textarea";
import type { ApiError } from "@/lib/api/errors";

import { DUPLICATE_REASON_TEXT, METHOD_TEXT, PURPOSE_TEXT, SERVICE_TEXT, labelOf, paymentErrorText } from "../codes";
import { ReceiptList } from "../expenses/receipts";
import { type Allocation, type Payment, useAddPaymentReceiptMutation, useWithdrawPaymentReceiptMutation } from "../financeApi";
import { amountText, parseAmount } from "../format";
import { ClassifyDialog, ReverseDialog } from "../Payments";
import { useFinanceText } from "../text";
import { useGetOpenInvoicesQuery, useLinkPaymentMutation, useUnlinkPaymentMutation } from "./financePageApi";
import { standing, useFinanceAccess } from "./hooks";
import { InvoiceOrPayment } from "./PlainWords";

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return <li className="flex min-w-0 flex-col gap-0.5"><span className="text-[12px] text-t3">{label}</span><span className="break-words text-[13px] font-medium text-t1">{children}</span></li>;
}

/** One payment or refund: everything recorded with it, the invoices it pays, and what can still be done with it. */
export function PaymentSheet({ payment: row, reversal, close }: { payment: Payment; /** The row that cancelled it, when the list holds it. */ reversal?: Payment; close: () => void }) {
  const { tx, day, money } = useFinanceText();
  const { canRecord, readsAll } = useFinanceAccess();
  const [action, setAction] = useState<"classify" | "reverse" | "link" | null>(null);
  const [cancelling, setCancelling] = useState<Allocation | null>(null);
  const live = standing(row);
  const links = row.allocations ?? [];
  const canLink = canRecord && readsAll && live && row.kind === "payment" && (row.unallocated_minor ?? 0) > 0;
  return (
    <Dialog open onOpenChange={(next) => { if (!next) close(); }}>
      <SheetFrame title={tx(row.kind === "refund" ? "Refund of {day}" : "Payment of {day}", { day: day(row.received_on) })} description={tx("Payment details")}>
        <SheetBody>
          <InvoiceOrPayment />
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[20px] font-semibold text-t1">{money(row.amount_minor, row.currency)}</span>
            <PaymentFlags row={row} />
          </div>
          <ul aria-label={tx("Payment details")} className="m-0 grid list-none grid-cols-2 gap-x-6 gap-y-3.5 p-0">
            <Fact label={tx("Client")}>{row.client.name}</Fact>
            <Fact label={tx("Method")}>{tx(labelOf(METHOD_TEXT, row.method))}</Fact>
            <Fact label={tx("What it is for")}>{row.purpose ? tx(labelOf(PURPOSE_TEXT, row.purpose)) : tx("Not classified")}</Fact>
            <Fact label={tx("Service")}>{row.service ? labelOf(SERVICE_TEXT, row.service) : tx("No single service")}</Fact>
            <Fact label={tx("Reference")}>{row.reference ? <bdi dir="ltr">{row.reference}</bdi> : "—"}</Fact>
            <Fact label={tx("Recorded on")}>{day(row.recorded_at.slice(0, 10))}</Fact>
            {row.note && <li className="col-span-2"><ul className="m-0 list-none p-0"><Fact label={tx("Note")}>{row.note}</Fact></ul></li>}
            {row.duplicate_confirmed && <Fact label={tx("Duplicate confirmed")}>{tx(labelOf(DUPLICATE_REASON_TEXT, row.duplicate_reason ?? ""))}</Fact>}
            {row.reversed_by && <Fact label={tx("Reversed · section")}>{reversal ? `${day(reversal.received_on)} · ${reversal.reason}` : tx("Yes")}</Fact>}
          </ul>
          {row.kind === "payment" && (
            <section className="flex flex-col gap-2.5" aria-label={tx("Invoices it pays")}>
              <h2 className="m-0 text-[14px] font-semibold text-t1">{tx("Invoices it pays")}</h2>
              {links.length === 0 && !row.allocations_hidden && <p className="m-0 text-[12.5px] text-t3">{tx("It is linked to no invoice yet.")}</p>}
              {links.map((link) => (
                <div key={link.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border border-line px-3.5 py-2.5 text-[13px]">
                  <bdi dir="ltr" className="font-mono text-[12.5px] font-medium text-t1">{link.invoice.number}</bdi>
                  <span className="text-t2">{money(link.amount_minor, link.currency)}</span>
                  {link.state === "cancelled" && <StatusBadge>{tx("Link cancelled")}</StatusBadge>}
                  {link.state === "payment_reversed" && <StatusBadge>{tx("Does not count: the payment was reversed")}</StatusBadge>}
                  {link.state === "counted" && canRecord && <Button size="compact" variant="secondary" className="ms-auto" onClick={() => setCancelling(link)}>{tx("Cancel the link")}</Button>}
                  {link.cancelled && <span className="basis-full text-[12.5px] text-t3">{link.cancelled.reason}</span>}
                </div>
              ))}
              {row.allocations_hidden && <p className="m-0 text-[12.5px] text-t3">{tx("Some of its invoices are hidden for your role.")}</p>}
              {live && links.length > 0 && (row.unallocated_minor ?? 0) > 0 && <p className="m-0 text-[12.5px] text-t3">{tx("{amount} is linked to no invoice.", { amount: money(row.unallocated_minor, row.currency) })}</p>}
            </section>
          )}
          {row.kind !== "reversal" && <PaymentReceipts row={row} manages={canRecord} />}
          {row.kind === "refund" && live && <p className="m-0 text-[12.5px] leading-[1.65] text-t3">{tx("A refund does not open an invoice again. If the client owes it once more, open the payment that paid it and cancel the link.")}</p>}
        </SheetBody>
        {canRecord && live && (
          <SheetFooter>
            <div role="toolbar" aria-label={tx("Payment actions")} className="flex flex-wrap justify-end gap-2">
              {canLink && <Button variant="secondary" onClick={() => setAction("link")}>{tx("Link to an invoice")}</Button>}
              <Button variant="secondary" onClick={() => setAction("classify")}>{tx(row.purpose ? "Change what it is for" : "Classify")}</Button>
              <Button variant="danger" onClick={() => setAction("reverse")}>{tx("Reverse")}</Button>
            </div>
          </SheetFooter>
        )}
        <PaymentAction row={row} action={action} close={() => setAction(null)} />
        {cancelling && <UnlinkDialog link={cancelling} close={() => setCancelling(null)} />}
      </SheetFrame>
    </Dialog>
  );
}

/** The proof kept with a payment or a refund, a reversed one's too. */
function PaymentReceipts({ row, manages }: { row: Payment; manages: boolean }) {
  const { tx } = useFinanceText();
  const [add, adding] = useAddPaymentReceiptMutation();
  const [withdraw] = useWithdrawPaymentReceiptMutation();
  const refusal = (result: { error?: unknown }) => (result.error ? paymentErrorText(result.error) : null);
  return (
    <section className="flex flex-col gap-2.5" aria-label={tx("Receipt")}>
      <h2 className="m-0 text-[14px] font-semibold text-t1">{tx("Receipt")}</h2>
      <ReceiptList of="payment" receipts={row.receipts ?? []} manages={manages} canAdd={manages} adding={adding.isLoading}
        onAdd={async (file) => refusal(await add({ id: row.id, file }))} onWithdraw={async (receipt, reason) => refusal(await withdraw({ id: row.id, receipt, reason }))} />
    </section>
  );
}

/** The dialog of a payment's action, opened from its row's menu or its sheet. */
export function PaymentAction({ row, action, close }: { row: Payment; action: "classify" | "reverse" | "link" | null; close: () => void }) {
  if (action === "classify") return <ClassifyDialog payment={row} close={close} />;
  if (action === "reverse") return <ReverseDialog payment={row} close={close} />;
  return action === "link" ? <LinkSheet payment={row} close={close} /> : null;
}

/** What sets a row apart: reversed, a refund, nobody said what it is for, a confirmed duplicate. */
export function PaymentFlags({ row }: { row: Payment }) {
  const { tx } = useFinanceText();
  return (
    <span className="flex flex-wrap items-center gap-1">
      {row.reversed_by && <StatusBadge dot><Undo2 aria-hidden="true" strokeWidth={2} className="size-[11px] rtl:-scale-x-100" />{tx("Reversed · section")}</StatusBadge>}
      {row.kind === "refund" && <StatusBadge dot tone="warn">{tx("Refund · section")}</StatusBadge>}
      {standing(row) && !row.purpose && <StatusBadge dot tone="warn">{tx("Not classified")}</StatusBadge>}
      {row.duplicate_confirmed && standing(row) && <StatusBadge>{tx("Duplicate confirmed")}</StatusBadge>}
    </span>
  );
}

/** Link a payment to an invoice it pays: the API's open invoices are offered, none is chosen. */
function LinkSheet({ payment, close }: { payment: Payment; close: () => void }) {
  const { tx, money } = useFinanceText();
  const left = payment.unallocated_minor ?? 0;
  const open = useGetOpenInvoicesQuery({ clientId: payment.client.id, currency: payment.currency, amount_minor: left });
  const [invoice, setInvoice] = useState("");
  const [amount, setAmount] = useState("");
  const [shown, setShown] = useState<{ invoice?: string; amount?: string }>({});
  const [link, linking] = useLinkPaymentMutation();
  const rows = open.currentData?.results ?? [];
  const error = linking.error as ApiError | undefined;

  function choose(id: string) {
    setInvoice(id);
    linking.reset();
    const row = rows.find((one) => one.id === id);
    if (row?.open_minor != null) setAmount(amountText(row.open_minor < left ? row.open_minor : left, payment.currency));
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (linking.isLoading) return;
    const parsed = parseAmount(amount, payment.currency);
    const wrong = { ...(invoice ? {} : { invoice: "Choose the invoice it pays." }), ...(parsed.error || !parsed.minor ? { amount: parsed.error ?? "Give the amount above zero." } : {}) };
    setShown(wrong);
    if (!parsed.minor || !invoice || wrong.amount) return;
    const result = await link({ id: payment.id, invoice, amount_minor: parsed.minor });
    if (!result.data) return;
    toast.success(tx("Payment linked."));
    close();
  }

  return (
    <Dialog open onOpenChange={(next) => { if (!next) close(); }}>
      <SheetFrame title={tx("Link to an invoice")} description={tx("Say which invoice this payment pays.")}>
        <SheetForm onSubmit={submit} busy={linking.isLoading} submit={tx("Link the payment")} error={error ? tx(paymentErrorText(error)) : null}
          note={tx("The payment and the invoice do not change. A wrong link is cancelled with a reason. Saving asks for a code from your authenticator.")}>
          <p className="m-0 rounded-xl bg-soft px-3.5 py-3 text-[13px] text-t2">{tx("{amount} is linked to no invoice.", { amount: money(left, payment.currency) })}</p>
          {open.isError ? <FormError message={tx("Could not load the open invoices.")} />
            : open.currentData && rows.length === 0 ? <p className="m-0 text-[13px] text-t2">{tx("This client has no open invoice in this currency.")}</p> : (
              <LabeledSelect required label={tx("Invoice")} value={invoice} onValueChange={choose} error={shown.invoice && !invoice ? tx(shown.invoice) : null}
                options={[{ value: "", label: tx("Choose"), disabled: true }, ...rows.map((row) => ({ value: row.id, label: [row.number, row.open_minor === null ? null : tx("{amount} open", { amount: money(row.open_minor, row.currency) }), row.exact ? tx("same amount") : null].filter(Boolean).join(" · ") }))]} />
            )}
          <Field required label={tx("Amount that pays it")} error={shown.amount ? tx(shown.amount) : null}>
            <Input inputMode="decimal" dir="ltr" placeholder="0.00" className="font-mono tabular-nums" value={amount} onChange={(event) => { setAmount(event.target.value); setShown({}); linking.reset(); }} />
          </Field>
        </SheetForm>
      </SheetFrame>
    </Dialog>
  );
}

function UnlinkDialog({ link, close }: { link: Allocation; close: () => void }) {
  const { tx, money } = useFinanceText();
  const [reason, setReason] = useState("");
  const [tried, setTried] = useState(false);
  const [unlink, unlinking] = useUnlinkPaymentMutation();
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (unlinking.isLoading) return;
    setTried(true);
    if (!reason.trim()) return;
    const result = await unlink({ id: link.id, reason: reason.trim() });
    if (!result.data) return;
    toast.success(tx("Link cancelled."));
    close();
  }
  return (
    <Dialog open onOpenChange={(next) => { if (!next) close(); }}>
      <DialogContent>
        <DialogHeader><DialogTitle>{tx("Cancel the link to {number}?", { number: link.invoice.number ?? "" })}</DialogTitle></DialogHeader>
        <DialogDescription>{tx("{amount} of the invoice is owed again, and it can turn overdue. The payment itself stays. It asks for a code from your authenticator.", { amount: money(link.amount_minor, link.currency) })}</DialogDescription>
        <form onSubmit={submit} className="grid gap-4">
          <Field required label={tx("Reason")} error={tried && !reason.trim() ? tx("Give the reason.") : null}><Textarea maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} /></Field>
          <FormError message={unlinking.error ? tx(paymentErrorText(unlinking.error)) : null} />
          <DialogFooter>
            <DialogClose asChild><Button type="button" variant="secondary">{tx("Keep the link")}</Button></DialogClose>
            <Button type="submit" variant="dangerConfirm" disabled={unlinking.isLoading}>{tx("Cancel the link")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
