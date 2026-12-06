import { SquarePlus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { LabeledSelect } from "@/components/ui/select-field";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useMe } from "@/features/auth/useMe";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import { staleCurrent } from "@/features/rbac/rbacApi";

import { type ClientChoice, NEXT_STATUS, type Server, type ServerInput, useCreateServerMutation, useUpdateServerMutation } from "./fleetApi";
import { hostAccess } from "./hostRules";
import { HostWarning } from "./HostWarning";
import { SERVER_STATUS_LABELS } from "./labels";
import { type Draft, toPayload, useVersionedDraft, withoutKeys } from "./versionedDraft";

const NUMBERS = ["vcpu", "ram_mb", "disk_gb"];
const DATES = ["renewal_date"];
const HOST_FIELDS = ["address", "ssh_host_key_fingerprint"];

function toDraft(server?: Server): Draft {
  const text = (value: string | number | null | undefined) => (value === null || value === undefined ? "" : String(value));
  return {
    label: text(server?.label), provider: text(server?.provider), provider_ref: text(server?.provider_ref), plan: text(server?.plan), region: text(server?.region), os: text(server?.os),
    vcpu: text(server?.vcpu), ram_mb: text(server?.ram_mb), disk_gb: text(server?.disk_gb),
    renewal_date: text(server?.renewal_date), notes: text(server?.notes), status: server?.status ?? "planned",
    address: text(server?.address), ssh_host_key_fingerprint: text(server?.ssh_host_key_fingerprint), client: text(server?.client),
  };
}

function ServerFormBody({ server, clients, liveClient, onDone }: {
  server?: Server;
  clients?: ClientChoice[];
  liveClient: boolean;
  onDone: () => void;
}) {
  const me = useMe();
  const form = useVersionedDraft(server, toDraft);
  const { base, draft, changes, set } = form;
  const [create, creating] = useCreateServerMutation();
  const [update, updating] = useUpdateServerMutation();
  const [error, setError] = useState<unknown>(null);
  const saving = creating.isLoading || updating.isLoading;
  const fields = fieldErrors(error);
  // The address and the fingerprint are in this form only while the server is planned (servers.manage); afterwards they
  // change only through the host-key action, with servers.set_host_key and a fresh step-up.
  const hostInForm = hostAccess(me, base) === "form";
  const editable = withoutKeys(changes, ["client", ...(hostInForm ? [] : HOST_FIELDS)]);
  const nextStatuses = base ? [base.status, ...NEXT_STATUS[base.status]] : [];

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setError(null);
    if (!base) {
      const filled = Object.fromEntries(Object.entries(withoutKeys(draft, ["status"])).filter(([, value]) => value));
      const result = await create(toPayload(filled, { numbers: NUMBERS, dates: DATES }) as ServerInput & { label: string });
      if (result.error) setError(result.error);
      else { toast.success("Server created."); onDone(); }
      return;
    }
    const result = await update({ id: base.id, version: base.version, ...toPayload(editable, { numbers: NUMBERS, dates: DATES }) } as ServerInput & { id: string; version: number });
    if (result.error) {
      setError(result.error);
      const current = staleCurrent<Server>(result.error);
      if (current) form.rebase(current); // nothing saved: the server as it is now, with this person's edits on top
      return;
    }
    toast.success("Server updated.");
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
      {text("label", "Label", { required: true, maxLength: 100, pattern: "[-a-zA-Z0-9_]+" })}
      {text("provider", "Provider", { maxLength: 100 })}
      {text("provider_ref", "Provider reference", { maxLength: 100, dir: "ltr" })}
      {text("plan", "Plan", { maxLength: 100 })}
      {text("region", "Region", { maxLength: 100 })}
      {text("os", "Operating system", { maxLength: 100 })}
      {text("vcpu", "vCPU", { type: "number", min: 1, max: 1024 })}
      {text("ram_mb", "RAM (MB)", { type: "number", min: 1 })}
      {text("disk_gb", "Disk (GB)", { type: "number", min: 1 })}
      <Field label="Renewal date">
        <DatePicker value={draft.renewal_date ?? ""} onChange={(value) => set("renewal_date")({ target: { value } })} />
      </Field>
      {fieldError("renewal_date")}
      {base && (
        <>
          <LabeledSelect label="Status" hint="Forward only: planned → provisioned → ready, and decommissioned (final) from any of them."
            value={draft.status ?? ""} onValueChange={(value) => set("status")({ target: { value } })}
            options={nextStatuses.map((status) => ({
              value: status, disabled: status === "decommissioned" && liveClient,
              label: `${SERVER_STATUS_LABELS[status]}${status === "decommissioned" && liveClient ? " (not while its client is live)" : ""}`,
            }))} />
          {fieldError("status")}
          {draft.status === "decommissioned" && base.status !== "decommissioned" && (
            <p role="note" className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-gray-900">
              Decommissioning is final: the server cannot come back to service or be assigned again.
            </p>
          )}
        </>
      )}
      {!base && clients && (
        <LabeledSelect label="Client" hint="Optional: leave empty for a server in inventory."
          value={draft.client ?? ""} onValueChange={(value) => set("client")({ target: { value } })}
          options={[{ value: "", label: "No client (inventory)" }, ...clients.map((client) => ({ value: client.id, label: client.name }))]} />
      )}
      {hostInForm ? (
        <fieldset className="space-y-3 rounded-lg border border-border p-3">
          <legend className="px-1 text-sm font-medium text-gray-900">Address and SSH host key</legend>
          <HostWarning />
          {text("address", "Address", { maxLength: 253, dir: "ltr", placeholder: "IPv4 or IPv6 address", inputMode: "text" })}
          {text("ssh_host_key_fingerprint", "SSH host-key fingerprint (public)", { maxLength: 50, dir: "ltr", placeholder: "SHA256:…" })}
          <p className="text-xs text-gray-500">Editable here only while the server is planned.</p>
        </fieldset>
      ) : base && (
        <p className="text-xs text-gray-500">
          The address and the SSH host key are not in this form: once a server is provisioned they change only through
          &quot;Change address or host key&quot;, which needs servers.set_host_key and a fresh authenticator code.
        </p>
      )}
      <Field label="Notes" hint="No passwords, keys or other secrets: they never belong in the panel.">
        <Textarea rows={3} maxLength={1000} value={draft.notes} onChange={set("notes")} />
      </Field>
      {fieldError("notes")}
      <FormError message={error && !Object.keys(fields).length ? describeApiError(error) : null} />
      <DialogFooter>
        <Button type="submit" disabled={saving || !draft.label?.trim() || (base && !Object.keys(editable).length)}>
          {base ? "Save changes" : "Create server"}
        </Button>
      </DialogFooter>
    </form>
  );
}

/** Create a server (no `server`; it starts planned) or edit one, in a dialog. servers.manage only; the server checks again. */
export function ServerEditor({ server, clients, liveClient = false }: { server?: Server; clients?: ClientChoice[]; liveClient?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button type="button" variant={server ? "outline" : "default"} size={server ? "sm" : "lg"}>
          {server ? "Edit" : <><SquarePlus className="w-4 h-4 mr-2" /><span>Create server</span></>}
        </Button>
      </DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[625px] max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{server ? `Edit server ${server.label}` : "Create server"}</DialogTitle>
          </DialogHeader>
          <DialogDescription className="sr-only">{server ? "Saved on the version you opened." : "A new server starts planned."}</DialogDescription>
          <ServerFormBody server={server} clients={clients} liveClient={liveClient} onDone={() => setOpen(false)} />
        </DialogContent>
      )}
    </Dialog>
  );
}
