import { type FormEvent, useRef, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Textarea } from "@/components/ui/textarea";

import { LINK_REFUSAL_TEXT, linkErrorText } from "./codes";
import { useUnlinkPaymentMutation } from "./financeApi";

/** A reason is kept with the link's history. The payment can be linked again after unlinking. */
export function UnlinkPaymentDialog({ paymentId }: { paymentId: string }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [unlink, request] = useUnlinkPaymentMutation();
  const submitting = useRef(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (submitting.current) return;
    if (!reason.trim()) {
      setError(LINK_REFUSAL_TEXT.reason_required!);
      return;
    }
    submitting.current = true;
    setError(null);
    const result = await unlink({ id: paymentId, reason: reason.trim() });
    if (result.error) {
      setError(linkErrorText(result.error));
    } else {
      toast.success("Payment unlinked.");
      setOpen(false);
    }
    submitting.current = false;
  }

  return (
    <Dialog open={open} onOpenChange={(next) => {
      if (submitting.current) return;
      setReason("");
      setError(null);
      setOpen(next);
    }}>
      <DialogTrigger asChild><Button type="button" size="sm" variant="outline">Unlink</Button></DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[560px]">
          <DialogHeader><DialogTitle>Unlink payment?</DialogTitle></DialogHeader>
          <DialogDescription>
            This removes the payment from the invoice. The payment stays on record and can be linked again.
            You’ll be asked for a code from your authenticator.
          </DialogDescription>
          <form onSubmit={submit} className="grid gap-4">
            <Field label="Reason">
              <Textarea aria-required="true" maxLength={500} value={reason} disabled={request.isLoading}
                onChange={(event) => { setReason(event.target.value); setError(null); }} />
            </Field>
            <FormError message={error} />
            <DialogFooter>
              <Button type="submit" variant="destructive" disabled={request.isLoading}>Unlink payment</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      )}
    </Dialog>
  );
}
