import { type FormEvent, type ReactNode, useState } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { FormError } from "@/components/ui/field";
import { SheetForm, SheetFrame } from "@/components/ui/form-sheet";
import { fieldErrors } from "@/lib/api/errorMessages";

import { errorCode, invoiceErrorText } from "./codes";
import { useFinanceText } from "./text";

export const ASKS_CODE = "It asks for a code from your authenticator.";

/**
 * One action: a side sheet (what will happen, the form, the action button), or a confirmation when it cannot be undone. The write names the
 * invoice's version (409 stale_version reloads it: the next try names the new one); the button is off while it runs,
 * so a double click sends one request, and the server's single-use code refuses a second anyway.
 */
export function ActionDialog({ trigger, icon, title, description, label, danger, children, submit }: {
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
