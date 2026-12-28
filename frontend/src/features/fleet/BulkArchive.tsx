import { useState } from "react";
import { toast } from "sonner";

import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { describeApiError } from "@/lib/api/errorMessages";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type Client, useArchiveClientMutation } from "./fleetApi";
import { PartNote } from "./sheetParts";

/** Nothing is typed here, so a client changed meanwhile has no edits to review: the usual sentence would be wrong. */
const failureText = (error: unknown) => ((error as { code?: string }).code === "stale_version"
  ? "Someone else changed it meanwhile, so it was left as it is. Look at it, then try again." : describeApiError(error));

/**
 * Archive or restore the selected clients: the existing per-client endpoint, one request after another, each naming the
 * version shown in the list when the person confirmed. A client changed meanwhile is refused by the server (409) and
 * left as it is: never retried on a newer version the person did not see. Nothing is exported or downloaded.
 */
export function BulkArchive({ clients, restore, onDone }: { clients: Client[]; restore: boolean; onDone: () => void }) {
  const fill = useFilledBoardText();
  const [archive] = useArchiveClientMutation();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failures, setFailures] = useState<{ name: string; reason: string }[]>([]);
  const count = clients.length;
  if (!count) return null;

  async function run() {
    setBusy(true);
    const failed: { name: string; reason: string }[] = [];
    let done = 0;
    for (const client of clients) {
      const result = await archive({ id: client.id, version: client.version, restore });
      if ("error" in result && result.error) failed.push({ name: client.name, reason: failureText(result.error) });
      else done += 1;
    }
    setBusy(false);
    setFailures(failed);
    if (done) toast.success(fill(done === 1 ? (restore ? "Client restored." : "Client archived.") : restore ? "{count} clients restored." : "{count} clients archived.", { count: done }));
    if (!failed.length) {
      setOpen(false);
      onDone();
    }
  }

  const one = count === 1;
  return (
    <AlertDialog open={open} onOpenChange={(next) => { if (!busy) { setFailures([]); setOpen(next); } }}>
      <AlertDialogTrigger asChild>
        <Button variant="secondary" size="compact" aria-label={fill(restore ? "Restore {count}" : "Archive {count}", { count })}>{fill(restore ? "Restore" : "Archive")}</Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogTitle>
          {fill(one ? (restore ? "Restore 1 client?" : "Archive 1 client?") : restore ? "Restore {count} clients?" : "Archive {count} clients?", { count })}
        </AlertDialogTitle>
        <AlertDialogDescription asChild>
          <div className="flex flex-col gap-2">
            <p className="m-0">
              {fill(restore
                ? "Each client comes back as active, with its servers and contacts as they were."
                : "Archived clients are kept for history and hidden from the default list. Nothing is deleted, and each can be restored.")}
            </p>
            <p className="m-0">{fill("Each one is sent on its own, on the version shown in the list. A client someone changed meanwhile is left unchanged.")}</p>
          </div>
        </AlertDialogDescription>
        {failures.length > 0 && (
          <PartNote tone="bad" role="alert" title={fill(restore ? "Not restored:" : "Not archived:")}>
            <ul className="m-0 list-disc ps-5">
              {failures.map((failure) => <li key={failure.name}><span dir="auto">{failure.name}</span>: {fill(failure.reason)}</li>)}
            </ul>
          </PartNote>
        )}
        <AlertDialogFooter>
          <AlertDialogCancel asChild><Button variant="ghost" disabled={busy}>{fill(failures.length ? "Close" : "Cancel")}</Button></AlertDialogCancel>
          {!failures.length && (
            <Button variant={restore ? "default" : "dangerConfirm"} disabled={busy} onClick={() => void run()}>
              {fill(one ? (restore ? "Restore client" : "Archive client") : restore ? "Restore clients" : "Archive clients")}
            </Button>
          )}
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
