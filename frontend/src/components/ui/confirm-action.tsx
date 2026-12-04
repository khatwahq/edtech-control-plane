import { type ReactNode, useState } from "react";
import { toast } from "sonner";

import { describeApiError } from "@/lib/api/errorMessages";

import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogTitle, AlertDialogTrigger,
} from "./alert-dialog";
import { Button } from "./button";
import { FormError } from "./input";

/**
 * A confirmed write on a versioned record (archive, restore, withdraw): the trigger opens a dialog that says what will
 * happen; confirming runs `run`, which sends the version the person is looking at. A refusal stays in the dialog. On
 * 409 `stale_version` the API layer has already put the current record in the cache, so the page behind shows it and
 * the person decides again on what is there now.
 */
export function ConfirmAction({ trigger, title, description, confirmLabel, success, danger, run }: {
  trigger: string;
  title: string;
  description: ReactNode;
  confirmLabel: string;
  success: string;
  danger?: boolean;
  run: () => Promise<{ error?: unknown }>;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function confirm() {
    setBusy(true);
    setError(null);
    const result = await run();
    setBusy(false);
    if (result.error) {
      setError(result.error);
      return;
    }
    setOpen(false);
    toast.success(success);
  }

  return (
    <AlertDialog open={open} onOpenChange={(next) => { setError(null); setOpen(next); }}>
      <AlertDialogTrigger asChild>
        <Button variant={danger ? "danger" : "secondary"} size="sm">{trigger}</Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogTitle>{title}</AlertDialogTitle>
        <AlertDialogDescription asChild><div className="space-y-2">{description}</div></AlertDialogDescription>
        <div className="mt-3"><FormError message={error ? describeApiError(error) : null} /></div>
        <div className="mt-4 flex justify-end gap-2">
          <AlertDialogCancel asChild><Button variant="secondary">Cancel</Button></AlertDialogCancel>
          <Button variant={danger ? "danger" : "primary"} disabled={busy} onClick={() => void confirm()}>{confirmLabel}</Button>
        </div>
      </AlertDialogContent>
    </AlertDialog>
  );
}
