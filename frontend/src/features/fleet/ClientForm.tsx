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
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import { staleCurrent } from "@/features/rbac/rbacApi";

import { type ClientDetail, type ClientInput, useCreateClientMutation, useUpdateClientMutation } from "./fleetApi";
import { CLIENT_STATUS_LABELS, KIND_LABELS, POLICY_LABELS, options } from "./labels";
import { type Draft, toPayload, useVersionedDraft, withoutKeys } from "./versionedDraft";

const DATES = ["support_until", "contract_start", "contract_end"];

function toDraft(client?: ClientDetail): Draft {
  return {
    name: client?.name ?? "",
    slug: client?.slug ?? "",
    kind: client?.kind ?? "customer",
    support_policy: client?.support_policy ?? "stop",
    status: client?.status ?? "active",
    support_until: client?.support_until ?? "",
    contract_start: client?.contract_start ?? "",
    contract_end: client?.contract_end ?? "",
    notes: client?.notes ?? "",
    domain: client?.domain ?? "",
  };
}

function ClientFormBody({ client, onDone }: { client?: ClientDetail; onDone: () => void }) {
  const form = useVersionedDraft(client, toDraft);
  const { base, draft, changes, set } = form;
  const [create, creating] = useCreateClientMutation();
  const [update, updating] = useUpdateClientMutation();
  const [error, setError] = useState<unknown>(null);
  const saving = creating.isLoading || updating.isLoading;
  const fields = fieldErrors(error);
  const editable = withoutKeys(changes, ["slug"]); // the slug is set once, at creation
  const editing = base !== undefined;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setError(null);
    if (!editing) {
      // a new client is always active, in UAT; empty optional fields are left to the server's defaults
      const filled = Object.fromEntries(Object.entries(withoutKeys(draft, ["status"])).filter(([, value]) => value));
      const result = await create(toPayload(filled, { dates: DATES }) as ClientInput & { name: string; slug: string });
      if (result.error) setError(result.error);
      else { toast.success("Client created."); onDone(); }
      return;
    }
    const result = await update({ id: base.id, version: base.version, ...toPayload(editable, { dates: DATES }) });
    if (result.error) {
      setError(result.error);
      // Changed by someone else meanwhile: nothing was saved. Show the client as it is now with this person's edits
      // kept on top, to review and save again on the new version.
      const current = staleCurrent<ClientDetail>(result.error);
      if (current) form.rebase(current);
      return;
    }
    toast.success("Client updated.");
    onDone();
  }

  const fieldError = (name: string) => <FormError message={fields[name]?.join(" ")} />;
  return (
    <form onSubmit={submit} className="grid gap-4">
      <Field label="Name"><Input required maxLength={200} value={draft.name} onChange={set("name")} /></Field>
      {fieldError("name")}
      {!editing && (
        <>
          <Field label="Slug" hint="Lowercase letters, digits and dashes. Set once; it cannot change later.">
            <Input required maxLength={63} pattern="[-a-zA-Z0-9_]+" value={draft.slug} onChange={set("slug")} />
          </Field>
          {fieldError("slug")}
        </>
      )}
      <Field label="Domain" hint="The client's own domain, lower case, without https:// (for example example.org). The outside probe checks it, api. and dashboard. under it.">
        <Input maxLength={253} dir="ltr" value={draft.domain} onChange={set("domain")} placeholder="example.org" />
      </Field>
      {fieldError("domain")}
      <LabeledSelect label="Kind" value={draft.kind ?? ""} onValueChange={(value) => set("kind")({ target: { value } })}
          options={options(KIND_LABELS).map(([value, label]) => ({ value, label }))} />
        {editing && base.status !== "archived" && (
          <LabeledSelect label="Status" value={draft.status ?? ""} onValueChange={(value) => set("status")({ target: { value } })}
            options={(["active", "suspended"] as const).map((value) => ({ value, label: CLIENT_STATUS_LABELS[value] }))} />
        )}
      <LabeledSelect label="Support policy" hint="What happens after support ends (decision 17: stop by default)."
        value={draft.support_policy ?? ""} onValueChange={(value) => set("support_policy")({ target: { value } })}
        options={options(POLICY_LABELS).map(([value, label]) => ({ value, label }))} />
      {([["support_until", "Support until"], ["contract_start", "Contract start"], ["contract_end", "Contract end"]] as const).map(([name, label]) => (
        <Field key={name} label={label}>
          <DatePicker value={draft[name] ?? ""} onChange={(value) => set(name)({ target: { value } })} />
        </Field>
      ))}
      {fieldError("support_until")}{fieldError("contract_start")}{fieldError("contract_end")}
      <Field label="Notes" hint="No passwords, keys or other secrets: they never belong in the panel.">
        <Textarea rows={3} maxLength={1000} value={draft.notes} onChange={set("notes")} />
      </Field>
      {fieldError("notes")}
      <FormError message={error && !Object.keys(fields).length ? describeApiError(error) : null} />
      <DialogFooter>
        <Button type="submit" disabled={saving || !draft.name?.trim() || (editing && !Object.keys(editable).length)}>
          {editing ? "Save changes" : "Create client"}
        </Button>
      </DialogFooter>
    </form>
  );
}

/** Create a client (no `client`) or edit one, in a dialog. Only for clients.manage; the server checks again. */
export function ClientEditor({ client }: { client?: ClientDetail }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button type="button" variant={client ? "outline" : "default"} size={client ? "sm" : "lg"}>
          {client ? "Edit" : <><SquarePlus className="w-4 h-4 mr-2 " /><span>Create client</span></>}
        </Button>
      </DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[625px] max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{client ? `Edit client ${client.name}` : "Create client"}</DialogTitle>
          </DialogHeader>
          <DialogDescription className="sr-only">
            {client ? "Saved on the version you opened; if someone else changed it meanwhile you will see their change first." : "A new client starts active, in UAT."}
          </DialogDescription>
          <ClientFormBody client={client} onDone={() => setOpen(false)} />
        </DialogContent>
      )}
    </Dialog>
  );
}
