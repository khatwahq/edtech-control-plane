import { Archive, ArchiveRestore } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { describeApiError } from "@/lib/api/errorMessages";

import { type Client, useArchiveClientMutation } from "./fleetApi";

/**
 * Archive or restore the selected clients: the existing per-client endpoint, one request after another, each naming the
 * version shown in the list when the person confirmed. A client changed meanwhile is refused by the server (409) and
 * left as it is: never retried on a newer version the person did not see. Nothing is exported or downloaded.
 */
export function BulkArchive({ clients, restore, onDone, label }: { clients: Client[]; restore: boolean; onDone: () => void; /** The Clients list's selection bar: a 24 px board button with this word (the dialog is unchanged). */ label?: string }) {
  const [archive] = useArchiveClientMutation();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failures, setFailures] = useState<{ name: string; reason: string }[]>([]);
  const verb = restore ? "Restore" : "Archive";
  const count = clients.length;
  if (!count) return null;

  async function run() {
    setBusy(true);
    const failed: { name: string; reason: string }[] = [];
    let done = 0;
    for (const client of clients) {
      const result = await archive({ id: client.id, version: client.version, restore });
      if ("error" in result && result.error) failed.push({ name: client.name, reason: describeApiError(result.error) });
      else done += 1;
    }
    setBusy(false);
    setFailures(failed);
    if (done) toast.success(`${done} ${done === 1 ? "client" : "clients"} ${restore ? "restored" : "archived"}.`);
    if (!failed.length) {
      setOpen(false);
      onDone();
    }
  }

  return (
    <AlertDialog open={open} onOpenChange={(next) => { if (!busy) { setFailures([]); setOpen(next); } }}>
      <AlertDialogTrigger asChild>
        {label ? (
          <Button variant="secondary" size="compact" aria-label={`${verb} ${count}`}>{label}</Button>
        ) : (
          <Button variant="ghost" size="lg" className="hover:bg-gray-50/15 hover:text-white space-x-2">
            {restore ? <ArchiveRestore className="w-4 h-4" aria-hidden="true" /> : <Archive className="w-4 h-4" aria-hidden="true" />}
            <span>{verb} {count}</span>
          </Button>
        )}
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogTitle>{verb} {count} {count === 1 ? "client" : "clients"}?</AlertDialogTitle>
        <AlertDialogDescription asChild>
          <div className="space-y-2">
            <p>
              {restore
                ? "Each client comes back as active, with its servers and contacts as they were."
                : "Archived clients are kept for history and hidden from the default list. Nothing is deleted, and each can be restored."}
            </p>
            <p>Each one is sent on its own, on the version shown in the list. A client someone changed meanwhile is left unchanged.</p>
          </div>
        </AlertDialogDescription>
        {failures.length > 0 && (
          <div role="alert" className="mt-3 space-y-1 rounded-md border border-red-200 bg-red-50 p-3 text-sm text-gray-900">
            <p className="font-medium">Not {restore ? "restored" : "archived"}:</p>
            <ul className="list-disc ps-5">
              {failures.map((failure) => <li key={failure.name}>{failure.name}: {failure.reason}</li>)}
            </ul>
          </div>
        )}
        <div className="flex flex-col-reverse sm:flex-row sm:justify-end sm:space-x-2">
          <AlertDialogCancel asChild><Button variant="outline" disabled={busy}>{failures.length ? "Close" : "Cancel"}</Button></AlertDialogCancel>
          {!failures.length && (
            <Button variant={restore ? "default" : "destructive"} disabled={busy} onClick={() => void run()}>
              {verb} {count === 1 ? "client" : "clients"}
            </Button>
          )}
        </div>
      </AlertDialogContent>
    </AlertDialog>
  );
}
