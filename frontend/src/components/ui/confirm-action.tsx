import { type ReactNode, useState } from "react";
import { toast } from "sonner";

import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { useBoardText } from "@/pages/designV2/useBoardText";

import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogTitle, AlertDialogTrigger,
} from "./alert-dialog";
import { Button } from "./button";
import { FormError } from "./field";

/**
 * A confirmed write on a versioned record (archive, restore, withdraw, remove a contact, take a server off its client):
 * the trigger opens a dialog that says what will happen, and the `version` on screen at that moment is kept. Confirming
 * runs `run` with that version, never a newer one that arrived while the dialog was open: if the record changed
 * meanwhile, the server refuses with 409 `stale_version` instead of applying the write to a state the person did not
 * see. The refusal stays in the dialog with the current record in the cache (the page behind shows it); confirming
 * again is a new decision, made on the version the refusal reported.
 */
export function ConfirmAction({ trigger, open: controlledOpen, onOpenChange, title, description, confirmLabel, success, danger, version, run, describe = describeApiError, size = "sm" }: {
  /** The button that opens the dialog; leave it out and pass `open` and `onOpenChange` to open it from elsewhere (a row's menu). */
  trigger?: string;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  title: string;
  description: ReactNode;
  confirmLabel: string;
  success: string;
  danger?: boolean;
  version: number;
  run: (version: number) => Promise<{ error?: unknown }>;
  /** A refusal in words: a feature with its own codes (the CRM) passes its map; the panel's usual words otherwise. */
  describe?: (error: unknown) => string;
  /** The trigger's size: compact in a table's row, sm in a side sheet's header, the default in a page's action bar. */
  size?: "compact" | "sm" | "default";
}) {
  const tx = useBoardText(); // English stays as written; Arabic only where the board export has the words
  const [innerOpen, setInnerOpen] = useState(false);
  const open = controlledOpen ?? innerOpen;
  const setOpen = (next: boolean) => { if (onOpenChange) onOpenChange(next); else setInnerOpen(next); };
  const [seen, setSeen] = useState(version);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  // opened from elsewhere (a row's menu or switch), where the dialog's own onOpenChange never runs: the version on
  // screen at that moment, not the one of the first render
  const [wasOpen, setWasOpen] = useState(open);
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) { setSeen(version); setError(null); }
  }

  async function confirm() {
    setBusy(true);
    setError(null);
    const result = await run(seen);
    setBusy(false);
    if (result.error) {
      setError(result.error);
      const current = (result.error as Partial<ApiError>).code === "stale_version" ? (result.error as ApiError).version : undefined;
      if (current !== undefined) setSeen(current);
      return;
    }
    setOpen(false);
    toast.success(tx(success));
  }

  return (
    <AlertDialog open={open} onOpenChange={setOpen}>
      {trigger && (
        <AlertDialogTrigger asChild>
          <Button variant={danger ? "danger" : "secondary"} size={size}>{tx(trigger)}</Button>
        </AlertDialogTrigger>
      )}
      <AlertDialogContent>
        <AlertDialogTitle>{tx(title)}</AlertDialogTitle>
        <AlertDialogDescription asChild><div className="space-y-2">{description}</div></AlertDialogDescription>
        <FormError message={error ? tx(describe(error)) : null} />
        <AlertDialogFooter>
          <AlertDialogCancel asChild><Button variant="ghost">{tx("Cancel")}</Button></AlertDialogCancel>
          <Button variant={danger ? "dangerConfirm" : "default"} disabled={busy} onClick={() => void confirm()}>{tx(confirmLabel)}</Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
