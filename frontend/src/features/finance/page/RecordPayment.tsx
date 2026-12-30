import { type ReactNode, useState } from "react";

import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { SheetFrame } from "@/components/ui/form-sheet";

import type { Invoice } from "../financeApi";
import { RecordForm } from "../Payments";
import { useFinanceText } from "../text";
import { useFinanceAccess } from "./hooks";
import { NotAllowed } from "./parts";

/** Record payment from the Finance page: the form asks for the client first, so it needs the client list. */
export function RecordPaymentButton({ variant = "default", disabled }: { variant?: "default" | "secondary"; disabled?: boolean }) {
  const { tx } = useFinanceText();
  const { canRecord, readsClients } = useFinanceAccess();
  const [open, setOpen] = useState(false);
  const button = (off: boolean): ReactNode => <Button variant={variant} disabled={off} onClick={() => setOpen(true)}>{tx("Record payment · rule")}</Button>;
  if (!canRecord || !readsClients) return <NotAllowed why={canRecord ? tx("Your role does not list the clients. Open the client from a row, then record it there.") : undefined}>{button(true)}</NotAllowed>;
  return (
    <>
      {button(Boolean(disabled))}
      <Dialog open={open} onOpenChange={setOpen}>
        {open && (
          <SheetFrame title={tx("Record payment")} description={tx("Money received from the client, or returned to it.")}>
            <RecordForm currency="" done={() => setOpen(false)} />
          </SheetFrame>
        )}
      </Dialog>
    </>
  );
}

/** "Mark paid": the payment form with this invoice, its currency and what it still has open; everything stays to check. */
export function MarkPaidSheet({ invoice, close }: { invoice: Invoice; close: () => void }) {
  const { tx } = useFinanceText();
  return (
    <Dialog open onOpenChange={(next) => { if (!next) close(); }}>
      <SheetFrame title={tx("Mark {number} paid", { number: invoice.number ?? "" })} description={tx("Money received from the client, or returned to it.")}>
        <RecordForm clientId={invoice.client.id} currency={invoice.currency} invoice={invoice} done={close} />
      </SheetFrame>
    </Dialog>
  );
}
