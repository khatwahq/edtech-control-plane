import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import { staleCurrent } from "@/features/rbac/rbacApi";

import { type Server, useSetHostKeyMutation } from "./fleetApi";
import { HostWarning } from "./HostWarning";
import { type Draft, useVersionedDraft } from "./versionedDraft";

const hostDraft = (server?: Server): Draft => ({
  address: server?.address ?? "",
  ssh_host_key_fingerprint: server?.ssh_host_key_fingerprint ?? "",
});

function HostKeyForm({ server, onDone }: { server: Server; onDone: () => void }) {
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
    toast.success("Address and host key saved.");
    onDone();
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <HostWarning />
      <Field label="Address"><Input required maxLength={253} dir="ltr" value={draft.address} onChange={set("address")} /></Field>
      <FormError message={fields.address?.join(" ")} />
      <Field label="SSH host-key fingerprint (public)" hint="As the server reports it, for example SHA256:…">
        <Input maxLength={50} dir="ltr" value={draft.ssh_host_key_fingerprint} onChange={set("ssh_host_key_fingerprint")} />
      </Field>
      <FormError message={fields.ssh_host_key_fingerprint?.join(" ")} />
      <FormError message={error && !Object.keys(fields).length ? describeApiError(error) : null} />
      <DialogFooter>
        <Button type="submit" disabled={saving.isLoading || !Object.keys(changes).length}>Confirm and save</Button>
      </DialogFooter>
    </form>
  );
}

/** servers.set_host_key only, for a server that is not archived or decommissioned (see hostRules). */
export function HostKeyDialog({ server }: { server: Server }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild><Button type="button" variant="outline" size="sm">Change address or host key</Button></DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[625px] max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>Change the address or host key of {server.label}</DialogTitle>
          </DialogHeader>
          <DialogDescription>
            Each change asks for a fresh code from your authenticator app, and is recorded in the audit log.
          </DialogDescription>
          <HostKeyForm server={server} onDone={() => setOpen(false)} />
        </DialogContent>
      )}
    </Dialog>
  );
}
