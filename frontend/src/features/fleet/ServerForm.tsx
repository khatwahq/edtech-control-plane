import { SquarePlus } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { LabeledSelect } from "@/components/ui/select-field";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useBoardText } from "@/pages/designV2/useBoardText";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import { staleCurrent } from "@/features/rbac/rbacApi";

import { type ClientChoice, NEXT_STATUS, type Server, type ServerInput, useCreateServerMutation, useUpdateServerMutation } from "./fleetApi";
import { SelectableValue } from "./SelectableValue";
import { SERVER_STATUS_LABELS } from "./labels";
import { type Draft, toPayload, useVersionedDraft, withoutKeys } from "./versionedDraft";

const NUMBERS = ["vcpu", "ram_mb", "disk_gb"];
const DATES = ["renewal_date"];
// Never sent from this form: the API refuses them here (403 host_key_permission_required), at any status and at create.
const HOST_FIELDS = ["address", "ssh_host_key_fingerprint"];

function toDraft(server?: Server): Draft {
  const text = (value: string | number | null | undefined) => (value === null || value === undefined ? "" : String(value));
  return {
    label: text(server?.label), provider: text(server?.provider), provider_ref: text(server?.provider_ref), plan: text(server?.plan), region: text(server?.region), os: text(server?.os),
    vcpu: text(server?.vcpu), ram_mb: text(server?.ram_mb), disk_gb: text(server?.disk_gb),
    renewal_date: text(server?.renewal_date), notes: text(server?.notes), status: server?.status ?? "planned",
    client: text(server?.client),
  };
}

function ServerFormBody({ server, clients, liveClient, clientId, onDone }: {
  server?: Server;
  clients?: ClientChoice[];
  liveClient: boolean;
  /** Create only: the client the server is for, already chosen (the client hub's Create server). */
  clientId?: string;
  onDone: () => void;
}) {
  const me = useMe();
  const tx = useBoardText();
  const form = useVersionedDraft(server, toDraft);
  const { base, draft, changes, set } = form;
  const [create, creating] = useCreateServerMutation();
  const [update, updating] = useUpdateServerMutation();
  const [error, setError] = useState<unknown>(null);
  const saving = creating.isLoading || updating.isLoading;
  const fields = fieldErrors(error);
  // The address and the fingerprint are read only here, for everyone: they change only through "Set address and host
  // key" (servers.set_host_key, a fresh step-up and a 1-hour hold).
  const setsHostKey = hasPermission(me, "servers.set_host_key");
  const editable = withoutKeys(changes, ["client", ...HOST_FIELDS]);
  const nextStatuses = base ? [base.status, ...NEXT_STATUS[base.status]] : [];

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setError(null);
    if (!base) {
      const filled = Object.fromEntries(Object.entries({ ...withoutKeys(draft, ["status", ...HOST_FIELDS]), ...(clientId ? { client: clientId } : {}) }).filter(([, value]) => value));
      const result = await create(toPayload(filled, { numbers: NUMBERS, dates: DATES }) as ServerInput & { label: string });
      if (result.error) setError(result.error);
      else { toast.success(tx("Server created.")); onDone(); }
      return;
    }
    const result = await update({ id: base.id, version: base.version, ...toPayload(editable, { numbers: NUMBERS, dates: DATES }) } as ServerInput & { id: string; version: number });
    if (result.error) {
      setError(result.error);
      const current = staleCurrent<Server>(result.error);
      if (current) form.rebase(current); // nothing saved: the server as it is now, with this person's edits on top
      return;
    }
    toast.success(tx("Server updated."));
    onDone();
  }

  const fieldError = (name: string) => <FormError message={fields[name]?.join(" ")} />;
  const text = (name: string, label: string, props: Partial<React.ComponentProps<typeof Input>> = {}) => (
    <>
      <Field label={label}><Input value={draft[name]} onChange={set(name)} {...props} /></Field>
      {fieldError(name)}
    </>
  );
  return (
    <form onSubmit={submit} className="grid gap-4">
      {text("label", tx("Label"), { required: true, maxLength: 100, pattern: "[-a-zA-Z0-9_]+" })}
      {text("provider", tx("Provider"), { maxLength: 100 })}
      {text("provider_ref", tx("Provider reference"), { maxLength: 100, dir: "ltr" })}
      {text("plan", tx("Plan"), { maxLength: 100 })}
      {text("region", tx("Region"), { maxLength: 100 })}
      {text("os", tx("Operating system"), { maxLength: 100 })}
      {text("vcpu", tx("vCPU"), { type: "number", min: 1, max: 1024 })}
      {text("ram_mb", tx("RAM (MB)"), { type: "number", min: 1 })}
      {text("disk_gb", tx("Disk (GB)"), { type: "number", min: 1 })}
      <Field label={tx("Renewal date")}>
        <DatePicker value={draft.renewal_date ?? ""} onChange={(value) => set("renewal_date")({ target: { value } })} />
      </Field>
      {fieldError("renewal_date")}
      {base && (
        <>
          <LabeledSelect label={tx("Status")} hint={tx("Forward only: planned → provisioned → ready, and decommissioned (final) from any of them.")}
            value={draft.status ?? ""} onValueChange={(value) => set("status")({ target: { value } })}
            options={nextStatuses.map((status) => ({
              value: status, disabled: status === "decommissioned" && liveClient,
              label: `${tx(SERVER_STATUS_LABELS[status])}${status === "decommissioned" && liveClient ? ` ${tx("(not while its client is live)")}` : ""}`,
            }))} />
          {fieldError("status")}
          {draft.status === "decommissioned" && base.status !== "decommissioned" && (
            <p role="note" className="rounded-md bg-warn-tint p-3 text-meta text-warn-text">
              {tx("Decommissioning is final: the server cannot come back to service or be assigned again.")}
            </p>
          )}
        </>
      )}
      {!base && clients && !clientId && (
        <LabeledSelect label={tx("Client")} hint={tx("Optional: leave empty for a server in inventory.")}
          value={draft.client ?? ""} onValueChange={(value) => set("client")({ target: { value } })}
          options={[{ value: "", label: tx("No client (inventory)") }, ...clients.map((client) => ({ value: client.id, label: client.name }))]} />
      )}
      <section aria-labelledby="form-host-heading" className="space-y-2 rounded-lg border border-border p-3">
        <h3 id="form-host-heading" className="text-section font-medium text-t1">{tx("Address and SSH host key")}</h3>
        {base && (
          <dl className="space-y-1 text-sm">
            <div className="grid grid-cols-3 gap-2">
              <dt className="text-t3">{tx("Address")}</dt>
              <dd className="col-span-2"><SelectableValue value={base.address} label={tx("Address")} /></dd>
            </div>
            <div className="grid grid-cols-3 gap-2">
              <dt className="text-t3">{tx("Host-key fingerprint (public)")}</dt>
              <dd className="col-span-2"><SelectableValue value={base.ssh_host_key_fingerprint} label={tx("Fingerprint")} /></dd>
            </div>
          </dl>
        )}
        <p className="text-meta text-t3">
          {setsHostKey
            ? base
              ? tx("Read only in this form. Change them with “Set address and host key” on the server's page: it asks for a fresh authenticator code and starts a 1-hour hold.")
              : tx("Not set here. Once the server is created, set them with “Set address and host key” on its page: it asks for a fresh authenticator code and starts a 1-hour hold.")
            : base
              ? tx("Read only. Only someone with servers.set_host_key can change them, with a fresh authenticator code.")
              : tx("Not set here: someone with servers.set_host_key sets them once the server is created.")}
        </p>
      </section>
      <Field label={tx("Notes")} hint={tx("No passwords, keys or other secrets: they never belong in the panel.")}>
        <Textarea rows={3} maxLength={1000} value={draft.notes} onChange={set("notes")} />
      </Field>
      {fieldError("notes")}
      <FormError message={error && !Object.keys(fields).length ? describeApiError(error) : null} />
      <DialogFooter>
        <Button type="submit" disabled={saving || !draft.label?.trim() || (base && !Object.keys(editable).length)}>
          {tx(base ? "Save changes" : "Create server")}
        </Button>
      </DialogFooter>
    </form>
  );
}

/** Create a server (no `server`; it starts planned) or edit one, in a dialog. servers.manage only; the server checks again. */
export function ServerEditor({ server, clients, liveClient = false, clientId, clientName, trigger }: {
  server?: Server;
  clients?: ClientChoice[];
  liveClient?: boolean;
  /** The client hub's Create server: the new server is for this client (named in the title), opened from `trigger`. */
  clientId?: string;
  clientName?: string;
  trigger?: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const tx = useBoardText();
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        {trigger ?? (
          <Button type="button" variant={server ? "outline" : "default"} size={server ? "sm" : "lg"}>
            {server ? tx("Edit") : <><SquarePlus aria-hidden="true" className="size-4" /><span>{tx("Create server")}</span></>}
          </Button>
        )}
      </DialogTrigger>
      {open && (
        <DialogContent size="form" className="max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{server ? tx("Edit server {name}").replace("{name}", server.label) : clientName ? tx("Create server for {name}").replace("{name}", clientName) : tx("Create server")}</DialogTitle>
          </DialogHeader>
          <DialogDescription className="sr-only">{tx(server ? "Saved on the version you opened." : "A new server starts planned.")}</DialogDescription>
          <ServerFormBody server={server} clients={clients} liveClient={liveClient} clientId={clientId} onDone={() => setOpen(false)} />
        </DialogContent>
      )}
    </Dialog>
  );
}
