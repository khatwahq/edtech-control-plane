import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import { Button, type ButtonProps } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { SheetForm, SheetFrame } from "@/components/ui/form-sheet";
import { LabeledSelect } from "@/components/ui/select-field";
import type { ApiError } from "@/lib/api/errors";
import { cairoToday } from "@/lib/datetime";

import { invoiceErrorText } from "../codes";
import { ClientPicker } from "../ContractDialogs";
import { useFinanceText } from "../text";
import { useBuildInvoiceMutation } from "./financePageApi";
import { useFinanceAccess } from "./hooks";
import { NotAllowed, PlusMark } from "./parts";

/** The closed months an invoice can be for, newest first: the API refuses the open one. */
function closedMonths(today: string, count = 12): string[] {
  const start = Number(today.slice(0, 4)) * 12 + Number(today.slice(5, 7)) - 1;
  return Array.from({ length: count }, (_, index) => start - 1 - index).map((at) => `${Math.floor(at / 12)}-${String((at % 12) + 1).padStart(2, "0")}`);
}

/**
 * New invoice: the draft of a client's closed month, built by the API from the contract and the month's data. The first of
 * each month builds them by itself, so a month that already has one says so and offers to open it.
 */
export function NewInvoiceButton({ client, size, variant }: { client?: { id: string }; size?: ButtonProps["size"]; variant?: ButtonProps["variant"] }) {
  const { tx } = useFinanceText();
  const { canManage, readsClients } = useFinanceAccess();
  const [open, setOpen] = useState(false);
  const allowed = canManage && (readsClients || Boolean(client));
  const button = <Button size={size} variant={variant} disabled={!allowed} onClick={() => setOpen(true)}><PlusMark />{tx("New invoice")}</Button>;
  if (!allowed) return <NotAllowed>{button}</NotAllowed>;
  return (
    <>
      {button}
      <Dialog open={open} onOpenChange={setOpen}>
        {open && <SheetFrame title={tx("New invoice")} description={tx("A draft for one client and one closed month.")}><NewInvoiceForm client={client} done={() => setOpen(false)} /></SheetFrame>}
      </Dialog>
    </>
  );
}

function NewInvoiceForm({ client: known, done }: { client?: { id: string }; done: () => void }) {
  const { tx, month } = useFinanceText();
  const navigate = useNavigate();
  const [client, setClient] = useState(known?.id ?? "");
  const [period, setPeriod] = useState("");
  const [tried, setTried] = useState(false);
  const [build, building] = useBuildInvoiceMutation();
  const error = building.error as ApiError | undefined;

  const show = (id: string) => {
    done();
    void navigate(known ? `/clients/${encodeURIComponent(known.id)}?tab=money&invoice=${encodeURIComponent(id)}` : `/finance/invoices?invoice=${encodeURIComponent(id)}`);
  };

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (building.isLoading) return;
    setTried(true);
    if (!client || !period) return;
    const result = await build({ client, period });
    if (!result.data) return;
    toast.success(tx("Draft built."));
    show(result.data.id);
  }

  return (
    <SheetForm onSubmit={submit} busy={building.isLoading} submit={tx("Build the draft")} error={error ? tx(invoiceErrorText(error)) : null}
      note={tx("This builds a draft from the contract and the month's numbers. Nothing is sent, and it has no number until you issue it. Saving asks for a code from your authenticator.")}>
      {!known && <ClientPicker value={client} onChange={(next) => { setClient(next); building.reset(); }} error={tried && !client ? tx("Choose a client.") : undefined} />}
      <LabeledSelect required label={tx("Month")} value={period} onValueChange={(next) => { setPeriod(next); building.reset(); }} error={tried && !period ? tx("Choose a month.") : null}
        hint={tx("Only a closed month is invoiced.")}
        options={[{ value: "", label: tx("Choose a month · control"), disabled: true }, ...closedMonths(cairoToday()).map((value) => ({ value, label: month(value) }))]} />
      {error?.invoice && <Button type="button" variant="secondary" className="self-start" onClick={() => show(error.invoice!)}>{tx("Open that invoice")}</Button>}
    </SheetForm>
  );
}
