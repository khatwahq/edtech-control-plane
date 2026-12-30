import { Check, Info } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { Textarea } from "@/components/ui/textarea";
import { LoadingLine } from "@/features/finance/expenses/states";
import { clientPagePath } from "@/features/fleet/clientPath";
import { useT } from "@/i18n";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type OutdatedClient, useGetPackageQuery, useReapplyPackageMutation } from "./packagesApi";
import { needText, packageErrorText } from "./words";

/**
 * "Update all": the clients whose choice is an older version of the package, each moved to the newest by its own button.
 * The server takes them one at a time, each with its own fresh code, and it records what the client is meant to have: the
 * platform itself changes once that client's features file is signed and sent.
 */
export function UpdateClientsDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const { currentData: item, error, refetch } = useGetPackageQuery(id);
  const [reason, setReason] = useState("");
  const [done, setDone] = useState<OutdatedClient[]>([]);
  const waiting = (item?.outdated_clients ?? []).filter((row) => !done.some((one) => one.client === row.client));
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent size="form" className="max-h-[90vh] overflow-y-auto">
        <DialogHeader><DialogTitle>{fill("Update the clients of {name}", { name: item?.name ?? "…" })}</DialogTitle></DialogHeader>
        <DialogDescription>{fill("Each client moves to the package's newest version on its own, with a new code from your authenticator app.")}</DialogDescription>
        {error && !item ? <QueryError title={fill("Could not load this package")} error={error} retry={refetch} /> : !item ? <LoadingLine>{fill("Loading")}</LoadingLine> : (
          <div className="grid gap-4">
            <p role="note" className="m-0 flex items-start gap-2.5 rounded-lg bg-soft px-3.5 py-3 text-[13px] leading-[1.65] text-t2">
              <Info aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 flex-none text-t3" />
              {fill("This records what the client is meant to have. Its platform changes after you sign and send its features file, from the client's Features tab.")}
            </p>
            {!item.clients_visible && item.outdated > 0 && <p className="m-0 text-[13px] text-t2">{`${needText(item.outdated, language)}. ${fill("Only someone who can also see clients can update them.")}`}</p>}
            {waiting.length > 0 && (
              <Field label={fill("Reason")} hint={fill("Kept with each client you update here.")}>
                <Textarea maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
              </Field>
            )}
            <ul aria-label={fill("Clients on an older version")} className="m-0 flex list-none flex-col p-0">
              {done.map((row) => (
                <li key={row.client} className="flex min-h-12 items-center gap-3 border-b border-line py-2 last:border-0">
                  <Name row={row} />
                  <span className="ms-auto inline-flex items-center gap-1.5 text-[12.5px] font-medium text-ok-text"><Check aria-hidden="true" strokeWidth={2} className="size-3.5" />{fill("Updated · state")}</span>
                </li>
              ))}
              {waiting.map((row) => <Waiting key={row.client} row={row} newest={item.version} reason={reason} onDone={() => setDone((rows) => [...rows, row])} />)}
            </ul>
            {!waiting.length && item.clients_visible && <p role="status" className="m-0 text-[13px] text-t2">{fill("Every client on this package has its newest version.")}</p>}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

function Name({ row }: { row: OutdatedClient }) {
  return <Link to={`${clientPagePath(row.client)}?tab=features`} dir="auto" className="block w-fit min-w-0 max-w-full truncate text-[13.5px] font-medium text-t1 hover:underline">{row.name}</Link>;
}

function Waiting({ row, newest, reason, onDone }: { row: OutdatedClient; newest: number; reason: string; onDone: () => void }) {
  const fill = useFilledBoardText();
  const [reapply, state] = useReapplyPackageMutation();
  const [error, setError] = useState<unknown>(null);
  return (
    <li className="flex min-h-12 flex-wrap items-center gap-x-3 gap-y-2 border-b border-line py-2 last:border-0">
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <Name row={row} />
        <span className="text-[12px] text-t3">{fill("Has version {old}, the newest is {new}", { old: row.package_version, new: newest })}</span>
      </div>
      <Button size="compact" variant="secondary" loading={state.isLoading} disabled={!reason.trim()} aria-label={`${fill("Update · control")} ${row.name}`} onClick={async () => {
        setError(null);
        const result = await reapply({ clientId: row.client, version: row.version, reason: reason.trim() });
        if (result.error) setError(result.error);
        else onDone();
      }}>{fill("Update · control")}</Button>
      {Boolean(error) && <div className="w-full"><FormError message={fill(packageErrorText(error))} /></div>}
    </li>
  );
}
