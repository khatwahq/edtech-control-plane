import { useRef, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Day } from "@/components/ui/day";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { FormError } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";

import { LINK_REFUSAL_TEXT, METHOD_TEXT, labelOf, linkErrorText } from "./codes";
import { type Invoice, type InvoicePayment, clientFinancePath, useGetInvoicePaymentOptionsQuery, useLinkPaymentMutation } from "./financeApi";
import { formatMinor } from "./format";
import { UnlinkPaymentDialog } from "./UnlinkPaymentDialog";

export function InvoicePayments({ invoice, canRecord }: { invoice: Invoice; canRecord: boolean }) {
  const live = invoice.status === "issued" || invoice.status === "overdue";
  if (!live && !invoice.payments.length) return null;

  return (
    <section aria-labelledby="invoice-payments" className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="invoice-payments" className="text-base font-medium">Payments</h3>
        {canRecord && live && invoice.outstanding_minor !== 0 && <RecordReceivedDialog invoice={invoice} />}
      </div>
      {invoice.payments.length > 0 ? (
        <ul className="divide-y rounded-md border">
          {invoice.payments.map((row) => (
            <li key={row.id} className="flex flex-wrap items-center justify-between gap-2 p-3">
              <PaymentSummary payment={row} />
              {row.reversed && <Badge variant="secondary">Reversed</Badge>}
              {canRecord && !row.reversed && <UnlinkPaymentDialog paymentId={row.payment} />}
            </li>
          ))}
        </ul>
      ) : <p className="text-sm text-muted-foreground">No payments linked yet.</p>}
    </section>
  );
}

function PaymentSummary({ payment }: {
  payment: Pick<InvoicePayment, "received_on" | "method" | "reference" | "amount_minor" | "currency">;
}) {
  return (
    <div className="flex min-w-0 flex-wrap gap-x-3 gap-y-1 text-sm">
      <Day value={payment.received_on} />
      <span>{labelOf(METHOD_TEXT, payment.method)}</span>
      <span className="min-w-0 break-words">{payment.reference ?? "—"}</span>
      <span className="tabular-nums">{formatMinor(payment.amount_minor, payment.currency)}</span>
    </div>
  );
}

function RecordReceivedDialog({ invoice }: { invoice: Invoice }) {
  const [open, setOpen] = useState(false);
  const [link, request] = useLinkPaymentMutation();
  const submitting = useRef(false);
  const [failure, setFailure] = useState<{ paymentId: string; message: string } | null>(null);

  async function submit(paymentId: string) {
    if (submitting.current) return;
    submitting.current = true;
    setFailure(null);
    const result = await link({ id: paymentId, invoice: invoice.id });
    if (result.error) {
      setFailure({ paymentId, message: linkErrorText(result.error) });
    } else {
      toast.success("Payment linked to invoice.");
      setOpen(false);
    }
    submitting.current = false;
  }

  return (
    <Dialog open={open} onOpenChange={(next) => {
      if (submitting.current) return;
      setFailure(null);
      setOpen(next);
    }}>
      <DialogTrigger asChild><Button type="button" size="sm">Record payment received</Button></DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[560px] max-h-[90vh] overflow-y-auto">
          <DialogHeader><DialogTitle>Record payment received</DialogTitle></DialogHeader>
          <DialogDescription>Choose a payment to put towards this invoice.</DialogDescription>
          <PaymentChoices invoice={invoice} busy={request.isLoading} failure={failure} choose={submit} />
        </DialogContent>
      )}
    </Dialog>
  );
}

function PaymentChoices({ invoice, busy, failure, choose }: {
  invoice: Invoice; busy: boolean; failure: { paymentId: string; message: string } | null; choose: (id: string) => Promise<void>;
}) {
  const query = useGetInvoicePaymentOptionsQuery(invoice.id, { refetchOnMountOrArgChange: true });
  if (query.error) return <FormError message={linkErrorText(query.error)} />;
  const data = query.currentData;
  if (!data) return <Spinner />;
  if (data.locked) return <p className="text-sm text-muted-foreground">{LINK_REFUSAL_TEXT.business_numbers_hidden}</p>;
  return (
    <>
      {failure && !data.results.some((row) => row.id === failure.paymentId) && <FormError message={failure.message} />}
      {data.results.length > 0 ? (
        <ul className="grid min-w-0 gap-2">
          {data.results.map((row) => {
            const suggested = row.id === data.suggested;
            return (
              <li key={row.id} className={`grid gap-2 rounded-md border p-3${suggested ? " border-primary" : ""}`}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <PaymentSummary payment={row} />
                  {suggested && <Badge variant="secondary">Suggested</Badge>}
                </div>
                <div><Button type="button" size="sm" variant={suggested ? "default" : "outline"}
                  disabled={busy || row.fits !== true} onClick={() => void choose(row.id)}>Pay with this</Button></div>
                {row.fits === false && <p className="text-sm text-muted-foreground">{LINK_REFUSAL_TEXT.would_overpay}</p>}
                {failure?.paymentId === row.id && <FormError message={failure.message} />}
              </li>
            );
          })}
        </ul>
      ) : (
        <div className="space-y-3">
          <p className="text-sm text-muted-foreground">No unlinked payment of this client in this currency. Record one on the Payments tab.</p>
          <Button asChild variant="outline"><Link to={clientFinancePath(invoice.client.id, "payments")}>Go to Payments</Link></Button>
        </div>
      )}
    </>
  );
}
