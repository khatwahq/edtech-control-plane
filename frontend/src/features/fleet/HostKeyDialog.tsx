import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogTrigger } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { SheetForm, SheetFrame } from "@/components/ui/form-sheet";
import { Input } from "@/components/ui/input";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import { staleCurrent } from "@/features/rbac/rbacApi";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type Server, useSetHostKeyMutation } from "./fleetApi";
import { holdActive, startsHold } from "./hostRules";
import { HostWarning, SheetNote } from "./HostWarning";
import { type Draft, useVersionedDraft } from "./versionedDraft";

const hostDraft = (server?: Server): Draft => ({
  address: server?.address ?? "",
  ssh_host_key_fingerprint: server?.ssh_host_key_fingerprint ?? "",
});

function HostKeyForm({ server, onDone }: { server: Server; onDone: () => void }) {
  const fill = useFilledBoardText();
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
    toast.success(fill(result.data && holdActive(result.data) ? "Saved. The 1-hour hold has started." : "Saved. It takes effect now."));
    onDone();
  }

  const held = startsHold(server);
  const wrong = (name: string) => fields[name]?.map((message) => fill(message)).join(" ");
  return (
    <SheetForm onSubmit={submit} busy={saving.isLoading} disabled={!Object.keys(changes).length || !draft.address?.trim()} submit={fill(held ? "Confirm and start the hold" : "Save the address and key")}
      note={fill("Each change asks for a fresh code from your authenticator app, and is recorded in the audit log.")}
      error={error && !Object.keys(fields).length ? fill(describeApiError(error)) : null}>
      <HostWarning />
      {held ? (
        <SheetNote title={fill("Saving starts a 1-hour hold.")}>
          {fill("For one hour no deployment or other SSH job reaches this server, every Owner is told at once, and any Owner can revert to the values from before the hold.")}{" "}
          {fill(holdActive(server)
            ? "A hold is already running: this change starts a new hour, and a revert still restores the values from before the first change."
            : "After the hour the new values are in force.")}
        </SheetNote>
      ) : (
        <SheetNote title={fill("It takes effect at once: this server is new.")}>
          {fill("There is nothing to revert on a new server. If something is wrong, set the values again.")}
        </SheetNote>
      )}
      <Field required label={fill("Address")} error={wrong("address")}><Input required maxLength={253} dir="ltr" className="font-mono" value={draft.address} onChange={set("address")} /></Field>
      <Field label={fill("SSH host-key fingerprint (public)")} hint={fill("As the server reports it, for example SHA256:… No key is ever entered or shown here.")} error={wrong("ssh_host_key_fingerprint")}>
        <Input maxLength={50} dir="ltr" className="font-mono" value={draft.ssh_host_key_fingerprint} onChange={set("ssh_host_key_fingerprint")} />
      </Field>
    </SheetForm>
  );
}

/** servers.set_host_key only, for a server that is not archived or decommissioned (see hostRules). */
export function HostKeyDialog({ server }: { server: Server }) {
  const fill = useFilledBoardText();
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild><Button type="button" variant="secondary" size="sm">{fill("Set address and host key")}</Button></DialogTrigger>
      {open && (
        <SheetFrame title={fill("Set the address and host key of {name}", { name: server.label })} description={fill("Each change asks for a fresh code from your authenticator app, and is recorded in the audit log.")}>
          <HostKeyForm server={server} onDone={() => setOpen(false)} />
        </SheetFrame>
      )}
    </Dialog>
  );
}
