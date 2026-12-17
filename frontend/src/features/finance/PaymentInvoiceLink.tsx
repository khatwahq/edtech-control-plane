import { useRef, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Day } from "@/components/ui/day";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { FormError } from "@/components/ui/field";
import { LabeledSelect } from "@/components/ui/select-field";
import { Spinner } from "@/components/ui/spinner";

import { LINK_REFUSAL_TEXT, errorCode, linkErrorText } from "./codes";
import { type Payment, clientFinancePath, useGetPaymentInvoiceOptionsQuery, useLinkPaymentMutation } from "./financeApi";
import { formatMinor } from "./format";
import { UnlinkPaymentDialog } from "./UnlinkPaymentDialog";

export function PaymentInvoiceLink({ payment, canRecord, readsInvoices }: {
  payment: Payment; canRecord: boolean; readsInvoices: boolean;
}) {
  const [error, setError] = useState<string | null>(null);
  const { link, suggested_invoice: suggestion, reversed_by: reversal } = payment;

  return (
    <div className="flex min-w-0 flex-col items-start gap-2 text-sm">
      {link && (
        <>
          <Badge variant="secondary" className="whitespace-normal">
            {link.invoice_number && readsInvoices ? (
              <Link to={`${clientFinancePath(payment.client.id, "invoices")}&invoice=${encodeURIComponent(link.invoice)}`} className="hover:underline">
                {paymentLinkText(link.invoice_number, reversal)}
              </Link>
            ) : paymentLinkText(link.invoice_number, reversal)}
          </Badge>
          {canRecord && !reversal && <UnlinkPaymentDialog paymentId={payment.id} />}
        </>
      )}
      {!link && !reversal && suggestion && (
        <p className="break-words text-muted-foreground">
          {`Suggested: ${suggestion.number} (due `}<Day value={suggestion.due_on} />
          {suggestion.outstanding_minor === null ? ")" : `, ${formatMinor(suggestion.outstanding_minor, suggestion.currency)} still owed)`}
        </p>
      )}
      {!link && !reversal && suggestion && canRecord && (
        <LinkInvoiceActions payment={payment} reportError={setError} />
      )}
      <FormError message={error} />
    </div>
  );
}

function paymentLinkText(number: string | null, reversal: string | null) {
  return `Paid invoice${number ? ` ${number}` : ""}${reversal ? " (reversed)" : ""}`;
}

function LinkInvoiceActions({ payment, reportError }: { payment: Payment; reportError: (message: string | null) => void }) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [link, request] = useLinkPaymentMutation();
  const submitting = useRef(false);
  const suggestion = payment.suggested_invoice;
  const busy = request.isLoading || request.isSuccess;

  async function submit(invoice: string) {
    if (submitting.current) return;
    submitting.current = true;
    setError(null);
    reportError(null);
    const result = await link({ id: payment.id, invoice });
    if (result.error) {
      const message = linkErrorText(result.error);
      if (open) setError(message);
      if (!open || errorCode(result.error) === "already_linked") reportError(message);
      submitting.current = false;
      return;
    }
    toast.success("Payment linked to invoice.");
    setOpen(false);
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      {suggestion && (
        <Button type="button" size="sm" className="h-auto min-h-9 whitespace-normal" disabled={busy}
          onClick={() => void submit(suggestion.id)}>Mark paid by this payment</Button>
      )}
      <Dialog open={open} onOpenChange={(next) => {
        if (submitting.current) return;
        setError(null);
        reportError(null);
        setOpen(next);
      }}>
        <DialogTrigger asChild>
          <Button type="button" size="sm" variant="outline" disabled={busy}>Other invoice</Button>
        </DialogTrigger>
        {open && (
          <DialogContent className="sm:max-w-[560px]">
            <DialogHeader><DialogTitle>Other invoice</DialogTitle></DialogHeader>
            <DialogDescription>Choose the invoice this payment is for.</DialogDescription>
            <InvoiceChoices payment={payment} busy={busy} error={error} choose={submit} clearError={() => setError(null)} />
          </DialogContent>
        )}
      </Dialog>
    </div>
  );
}

function InvoiceChoices({ payment, busy, error, choose, clearError }: {
  payment: Payment; busy: boolean; error: string | null; choose: (invoice: string) => Promise<void>; clearError: () => void;
}) {
  const query = useGetPaymentInvoiceOptionsQuery(payment.id, { refetchOnMountOrArgChange: true });
  const [selected, setSelected] = useState("");
  if (query.error) return <FormError message={linkErrorText(query.error)} />;
  const options = query.currentData?.results;
  if (!options) return <Spinner />;
  if (!options.length) return <p className="text-sm text-muted-foreground">There are no open invoices for this payment.</p>;
  const chosen = options.find((option) => option.id === selected);
  const canLink = chosen && !chosen.locked && chosen.fits !== false;
  return (
    <form className="grid min-w-0 gap-4" onSubmit={(event) => { event.preventDefault(); if (canLink) void choose(chosen.id); }}>
      <LabeledSelect label="Invoice" value={selected} disabled={busy}
        contentClassName="max-w-[calc(100vw-2rem)]"
        onValueChange={(value) => { clearError(); setSelected(value); }}
        options={[
          { value: "", label: "Choose an invoice", disabled: true },
          ...options.map((option) => {
            const owed = option.locked ? null : option.outstanding_minor;
            const refusal = option.locked ? LINK_REFUSAL_TEXT.business_numbers_hidden
              : option.fits === false ? LINK_REFUSAL_TEXT.would_overpay : null;
            return {
              value: option.id,
              label: option.number,
              disabled: option.locked || option.fits === false,
              content: (
                <>
                  {`${option.number} · due `}<Day value={option.due_on} />
                  {owed !== null && ` · ${formatMinor(owed, payment.currency)} still owed`}
                  {refusal && <span className="block">{refusal}</span>}
                </>
              ),
            };
          }),
        ]} />
      <FormError message={error} />
      <DialogFooter><Button type="submit" disabled={busy || !canLink}>Link payment</Button></DialogFooter>
    </form>
  );
}
