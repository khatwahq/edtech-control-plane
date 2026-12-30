import { Plus } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { Dialog, DialogTrigger } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { FieldPair, SheetForm, SheetFrame } from "@/components/ui/form-sheet";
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
import { ServerOsField, ServerPlanFields } from "./ServerChoices";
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

/** What the server would refuse, said under its field before anything is sent. */
function problems(draft: Draft): Record<string, string> {
  const found: Record<string, string> = {};
  if (!/^[a-z0-9]+(-[a-z0-9]+)*$/.test(draft.label?.trim() ?? "")) found.label = "Use only lower-case letters, digits and single dashes.";
  for (const name of NUMBERS) {
    const typed = draft[name]?.trim();
    if (!typed) continue;
    if (!/^[1-9]\d*$/.test(typed)) found[name] = "Write a whole number above zero.";
    else if (name === "vcpu" && Number(typed) > 1024) found[name] = "No more than 1024 processors."; // the other two are capped by their nine digits
  }
  return found;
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
  const [shown, setShown] = useState<Record<string, string>>({});
  const saving = creating.isLoading || updating.isLoading;
  const fields = fieldErrors(error);
  // The address and the fingerprint are read only here, for everyone: they change only through "Set address and host
  // key" (servers.set_host_key, a fresh step-up, and a 1-hour hold on a server in use).
  const setsHostKey = hasPermission(me, "servers.set_host_key");
  const editable = withoutKeys(changes, ["client", ...HOST_FIELDS]);
  const nextStatuses = base ? [base.status, ...NEXT_STATUS[base.status]] : [];

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setError(null);
    const wrong = problems(draft);
    setShown(wrong);
    if (Object.keys(wrong).length) return;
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

  const errorOf = (name: string) => (shown[name] ? tx(shown[name]) : fields[name]?.map((message) => tx(message)).join(" "));
  const text = (name: string, label: string, { required, hint, ...props }: Partial<React.ComponentProps<typeof Input>> & { hint?: string } = {}) => (
    <Field label={label} required={required} hint={hint} error={errorOf(name)}><Input required={required} value={draft[name]} onChange={set(name)} {...props} /></Field>
  );
  /** Arabic digits (٨١٩٢) are kept as 0 to 9, the only ones the server takes. */
  const digits = (name: string) => ({ target }: { target: { value: string } }) =>
    set(name)({ target: { value: target.value.replace(/[٠-٩۰-۹]/g, (digit) => String(digit.charCodeAt(0) & 0xf)) } });
  const number = { inputMode: "numeric", dir: "ltr", className: "font-mono tabular-nums", maxLength: 9 } as const;
  return (
    <SheetForm onSubmit={submit} busy={saving} disabled={!draft.label?.trim() || (base && !Object.keys(editable).length)} submit={tx(base ? "Save changes" : "Create server")}
      error={error && !Object.keys(fields).length ? tx(describeApiError(error)) : null}>
      {text("label", tx("Label"), { required: true, maxLength: 100, dir: "ltr", className: "font-mono", hint: tx("Lower-case letters, digits and dashes.") })}
      <ServerPlanFields draft={draft} set={set} errorOf={errorOf} creating={!base}
        provider_ref={text("provider_ref", tx("Provider reference"), { maxLength: 100, dir: "ltr", className: "font-mono" })}
        sizes={(
          <div className="grid items-start gap-x-3.5 gap-y-[18px] sm:grid-cols-3">
            {text("vcpu", tx("vCPU"), { ...number, onChange: digits("vcpu") })}
            {text("ram_mb", tx("RAM (MB)"), { ...number, onChange: digits("ram_mb") })}
            {text("disk_gb", tx("Disk (GB)"), { ...number, onChange: digits("disk_gb") })}
          </div>
        )} />
      <FieldPair>
        <ServerOsField draft={draft} set={set} errorOf={errorOf} creating={!base} recorded={base?.os} />
        <Field label={tx("Renewal date")} error={errorOf("renewal_date")}>
          <DatePicker placeholder={tx("Pick a date")} value={draft.renewal_date ?? ""} onChange={(value) => set("renewal_date")({ target: { value } })} />
        </Field>
      </FieldPair>
      {base && (
        <>
          <LabeledSelect label={tx("Status")} hint={tx("Forward only: planned → provisioned → ready, and decommissioned (final) from any of them.")}
            value={draft.status ?? ""} error={errorOf("status")} onValueChange={(value) => set("status")({ target: { value } })}
            options={nextStatuses.map((status) => ({
              value: status, disabled: status === "decommissioned" && liveClient,
              label: `${tx(SERVER_STATUS_LABELS[status])}${status === "decommissioned" && liveClient ? ` ${tx("(not while its client is live)")}` : ""}`,
            }))} />
          {draft.status === "decommissioned" && base.status !== "decommissioned" && (
            <p role="note" className="m-0 rounded-lg bg-warn-tint px-3.5 py-3 text-[12.5px] leading-[1.65] text-warn-text">
              {tx("Decommissioning is final: the server cannot come back to service or be assigned again.")}
            </p>
          )}
        </>
      )}
      {!base && clients && !clientId && (
        <LabeledSelect label={tx("Client")} hint={tx("Optional: leave empty for a server in inventory.")}
          value={draft.client ?? ""} error={errorOf("client")} onValueChange={(value) => set("client")({ target: { value } })}
          options={[{ value: "", label: tx("No client (inventory)") }, ...clients.map((client) => ({ value: client.id, label: client.name }))]} />
      )}
      <section aria-labelledby="form-host-heading" className="flex flex-col gap-2.5 rounded-xl bg-soft px-3.5 py-3">
        <h3 id="form-host-heading" className="m-0 text-[13.5px] font-semibold text-t1">{tx("Address and SSH host key")}</h3>
        {base && (
          <dl className="m-0 flex flex-col gap-2 text-[13px]">
            <div className="flex flex-col gap-0.5">
              <dt className="text-[12px] text-t3">{tx("Address")}</dt>
              <dd className="m-0"><SelectableValue value={base.address} label={tx("Address")} /></dd>
            </div>
            <div className="flex flex-col gap-0.5">
              <dt className="text-[12px] text-t3">{tx("Host-key fingerprint (public)")}</dt>
              <dd className="m-0 break-all"><SelectableValue value={base.ssh_host_key_fingerprint} label={tx("Fingerprint")} /></dd>
            </div>
          </dl>
        )}
        <p className="m-0 text-[12.5px] leading-[1.6] text-t3">
          {setsHostKey
            ? base
              ? tx("Read only in this form. Change them with “Set address and host key” on the server's page: it asks for a fresh authenticator code, and a server already in use then waits one hour.")
              : tx("Not set here. Once the server is created, set them with “Set address and host key” on its page: it asks for a fresh authenticator code.")
            : base
              ? tx("Read only. Only someone with servers.set_host_key can change them, with a fresh authenticator code.")
              : tx("Not set here: someone with servers.set_host_key sets them once the server is created.")}
        </p>
      </section>
      <Field label={tx("Notes")} hint={tx("No passwords, keys or other secrets: they never belong in the panel.")} error={errorOf("notes")}>
        <Textarea rows={3} maxLength={1000} value={draft.notes} onChange={set("notes")} />
      </Field>
    </SheetForm>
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
          <Button type="button" variant={server ? "secondary" : "default"}>
            {server ? tx("Edit") : <><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" /><span>{tx("Create server")}</span></>}
          </Button>
        )}
      </DialogTrigger>
      {open && (
        <SheetFrame title={server ? tx("Edit server {name}").replace("{name}", server.label) : clientName ? tx("Create server for {name}").replace("{name}", clientName) : tx("Create server")}
          description={tx(server ? "Saved on the version you opened." : "A new server starts planned.")}>
          <ServerFormBody server={server} clients={clients} liveClient={liveClient} clientId={clientId} onDone={() => setOpen(false)} />
        </SheetFrame>
      )}
    </Dialog>
  );
}
