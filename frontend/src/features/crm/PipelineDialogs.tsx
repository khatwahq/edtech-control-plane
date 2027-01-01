import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { LabeledSelect } from "@/components/ui/select-field";
import { Textarea } from "@/components/ui/textarea";
import { ManageListLink } from "@/features/lists/ManageListLink";
import type { ApiError } from "@/lib/api/errors";
import { fieldErrors } from "@/lib/api/errorMessages";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { crmErrorText, isStale } from "./codes";
import { type Prospect, useGetCrmOptionsQuery, useMarkLostMutation } from "./crmApi";

/** The version a refused write reported as current (409 stale_version), so a second try is a decision on it. */
function currentVersion(error: unknown): number | undefined {
  return isStale(error) ? (error as ApiError).version : undefined;
}

/**
 * Mark lost (the Deal CRM's cancel reason on an action): a lost reason, and a description when the reason asks for
 * one. Open follow-ups are cancelled with it. crm.manage only.
 *
 * On the sheet it has its own "Mark lost" button. The board opens it itself on a drop into Lost (the Deal CRM's
 * `closed-by-modal.tsx` on a drop into Closed): it passes `open`, hears every close through `onOpenChange`, and
 * `onLost` once the prospect is lost.
 */
export function LostDialog({ prospect, open: shown, onOpenChange, onLost }: {
  prospect: Pick<Prospect, "id" | "name" | "version">;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  onLost?: () => void;
}) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const [ownOpen, setOwnOpen] = useState(false);
  const controlled = shown !== undefined;
  const open = controlled ? shown : ownOpen;
  const setOpen = (next: boolean) => {
    if (!controlled) setOwnOpen(next);
    onOpenChange?.(next);
  };
  const [reason, setReason] = useState("");
  const [description, setDescription] = useState("");
  const [version, setVersion] = useState(prospect.version);
  const [error, setError] = useState<unknown>(null);
  const reasons = (useGetCrmOptionsQuery().currentData?.lost_reasons ?? []).filter((item) => item.is_active);
  const [markLost, state] = useMarkLostMutation();
  const chosen = reasons.find((item) => item.slug === reason);
  const needsDescription = Boolean(chosen?.requires_description);
  const fields = fieldErrors(error);

  async function submit() {
    setError(null);
    const result = await markLost({ id: prospect.id, version, reason, description: description.trim() });
    if (result.error) {
      setError(result.error);
      const current = currentVersion(result.error);
      if (current !== undefined) setVersion(current);
      return;
    }
    onLost?.();
    setOpen(false);
    toast.success(tx("Lead marked lost."));
  }

  // a board drop opens it without its trigger: start from the prospect as it is now
  const [openedFor, setOpenedFor] = useState<string | null>(null);
  if (controlled && open && openedFor !== prospect.id) {
    setOpenedFor(prospect.id); setError(null); setReason(""); setDescription(""); setVersion(prospect.version);
  } else if (controlled && !open && openedFor !== null) {
    setOpenedFor(null);
  }

  return (
    <Dialog open={open} onOpenChange={(next) => {
      setError(null); setReason(""); setDescription(""); setVersion(prospect.version); setOpen(next);
    }}>
      {!controlled && <DialogTrigger asChild><Button variant="ghost" size="compact">{tx("Mark as lost")}</Button></DialogTrigger>}
      {open && (
        <DialogContent size="form">
          <DialogHeader><DialogTitle>{fill("Mark {name} lost", { name: prospect.name })}</DialogTitle></DialogHeader>
          <DialogDescription>{tx("Its open follow-ups are cancelled. It can be reopened later.")}</DialogDescription>
          <LabeledSelect label={tx("Reason")} manage={<ManageListLink list="lost_reasons" />} value={reason} onValueChange={setReason}
            options={[{ value: "", label: tx("Choose a reason"), disabled: true }, ...reasons.map((item) => ({ value: item.slug, label: tx(item.name) }))]} />
          <FormError message={fields.reason?.map(tx).join(" ")} />
          {needsDescription && (
            <Field label={tx("Description · control")} hint={tx("This reason needs a few words.")}>
              <Textarea rows={3} maxLength={500} value={description} onChange={(event) => setDescription(event.target.value)} />
            </Field>
          )}
          <FormError message={fields.description?.map(tx).join(" ")} />
          <FormError message={error && !Object.keys(fields).length ? tx(crmErrorText(error)) : null} />
          <DialogFooter>
            <Button variant="ghost" onClick={() => setOpen(false)}>{tx("Cancel")}</Button>
            <Button variant="dangerConfirm" disabled={state.isLoading || !reason || (needsDescription && !description.trim())}
              onClick={() => void submit()}>{tx("Mark lost")}</Button>
          </DialogFooter>
        </DialogContent>
      )}
    </Dialog>
  );
}
