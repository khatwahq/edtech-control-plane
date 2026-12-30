import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogTrigger } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { SheetForm, SheetFrame } from "@/components/ui/form-sheet";
import { Input } from "@/components/ui/input";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import { staleCurrent } from "@/features/rbac/rbacApi";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type Server, useSetHostKeyMutation } from "./fleetApi";
import { holdActive, startsHold } from "./hostRules";
import { HostWarning } from "./HostWarning";
import { type Draft, useVersionedDraft } from "./versionedDraft";

const hostDraft = (server?: Server): Draft => ({
  address: server?.address ?? "",
  ssh_host_key_fingerprint: server?.ssh_host_key_fingerprint ?? "",
});

function HostKeyForm({ server, onDone }: { server: Server; onDone: () => void }) {
  const tx = useBoardText();
  const form = useVersionedDraft(server, hostDraft);
  const { base, draft, changes, set } = form;
  const [setHostKey, saving] = useSetHostKeyMutation();
  const [error, setError] = useState<unknown>(null);
  const fields = fieldErrors(error);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving.isLoading || !base) return;
    setError(null);
    // The server answers 403 step_up_required (purpose servers.set_host_key): the base query opens the step-up dialog,
    // the person types a fresh authenticator code, and the request is sent once more. The proof stays on the server,
    // is used once, and nothing of it is kept here; the next change asks again.
    const result = await setHostKey({ id: base.id, version: base.version, ...changes });
    if (result.error) {
      setError(result.error);
      const current = staleCurrent<Server>(result.error);
      if (current) form.rebase(current);
      return;
    }
    toast.success(tx(result.data && holdActive(result.data) ? "Saved. The 1-hour hold has started." : "Saved. It takes effect now."));
    onDone();
  }

  const held = startsHold(server);
  const said = (name: string) => fields[name]?.map((message) => tx(message)).join(" ");
  return (
    <SheetForm onSubmit={submit} busy={saving.isLoading} disabled={!draft.address?.trim() || !Object.keys(changes).length} submit={tx(held ? "Confirm and start the hold" : "Save the address and key")}
      note={tx("It asks for a fresh code from your authenticator app, tells every Owner, and is recorded in the audit log.")}
      error={error && !Object.keys(fields).length ? tx(describeApiError(error)) : null}>
      <HostWarning />
      <Field label={tx("Address")} required error={said("address")}><Input required maxLength={253} dir="ltr" className="font-mono" value={draft.address} onChange={set("address")} /></Field>
      <Field label={tx("SSH host-key fingerprint (public)")} hint={tx("As the server reports it. It starts with SHA256.")} error={said("ssh_host_key_fingerprint")}>
        <Input maxLength={50} dir="ltr" className="font-mono" value={draft.ssh_host_key_fingerprint} onChange={set("ssh_host_key_fingerprint")} />
      </Field>
      <HoldNotice server={server} held={held} />
    </SheetForm>
  );
}

/** What saving starts (fleet.services.set_host_key): said before the person confirms, not after. */
function HoldNotice({ server, held }: { server: Server; held: boolean }) {
  const tx = useBoardText();
  return (
    <div role="note" className="flex flex-col gap-1 rounded-lg bg-soft px-3.5 py-3 text-[13px] leading-[1.65] text-t2">
      <p className="m-0 font-medium text-t1">{tx(held ? "Saving starts a 1-hour hold." : "It takes effect at once: this server is new.")}</p>
      {held ? (
        <>
          <p className="m-0">{tx("For one hour no deployment reaches this server, and any Owner can revert to the values from before the hold.")}</p>
          <p className="m-0">{tx(holdActive(server)
            ? "A hold is already running: this change starts a new hour, and a revert still restores the values from before the first change."
            : "After the hour the new values are in force.")}</p>
        </>
      ) : <p className="m-0">{tx("There is nothing to revert on a new server. If something is wrong, set the values again.")}</p>}
    </div>
  );
}

/** servers.set_host_key only, for a server that is not archived or decommissioned (see hostRules). */
export function HostKeyDialog({ server }: { server: Server }) {
  const fill = useFilledBoardText();
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild><Button type="button" variant="secondary" size="compact">{fill("Set address and host key")}</Button></DialogTrigger>
      {open && (
        <SheetFrame title={fill("Set the address and host key of {name}", { name: server.label })} description={fill("The fingerprint is public; no key is ever entered or shown here.")}>
          <HostKeyForm server={server} onDone={() => setOpen(false)} />
        </SheetFrame>
      )}
    </Dialog>
  );
}
