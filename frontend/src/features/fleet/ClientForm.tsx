import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError, Input, Select, Textarea } from "@/components/ui/input";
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
    <form onSubmit={submit} className="mt-4 space-y-4">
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
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Kind"><Select value={draft.kind} onChange={set("kind")}>
          {options(KIND_LABELS).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
        </Select></Field>
        {editing && base.status !== "archived" && (
          <Field label="Status"><Select value={draft.status} onChange={set("status")}>
            {(["active", "suspended"] as const).map((value) => <option key={value} value={value}>{CLIENT_STATUS_LABELS[value]}</option>)}
          </Select></Field>
        )}
      </div>
      <Field label="Support policy" hint="What happens after support ends (decision 17: stop by default).">
        <Select value={draft.support_policy} onChange={set("support_policy")}>
          {options(POLICY_LABELS).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
        </Select>
      </Field>
      <div className="grid gap-4 sm:grid-cols-3">
        <Field label="Support until"><Input type="date" value={draft.support_until} onChange={set("support_until")} /></Field>
        <Field label="Contract start"><Input type="date" value={draft.contract_start} onChange={set("contract_start")} /></Field>
        <Field label="Contract end"><Input type="date" value={draft.contract_end} onChange={set("contract_end")} /></Field>
      </div>
      {fieldError("support_until")}{fieldError("contract_start")}{fieldError("contract_end")}
      <Field label="Notes" hint="No passwords, keys or other secrets: they never belong in the panel.">
        <Textarea maxLength={1000} value={draft.notes} onChange={set("notes")} />
      </Field>
      {fieldError("notes")}
      <FormError message={error && !Object.keys(fields).length ? describeApiError(error) : null} />
      <div className="flex justify-end gap-2">
        <DialogClose asChild><Button variant="secondary">Cancel</Button></DialogClose>
        <Button type="submit" disabled={saving || !draft.name?.trim() || (editing && !Object.keys(editable).length)}>
          {editing ? "Save changes" : "Create client"}
        </Button>
      </div>
    </form>
  );
}

/** Create a client (no `client`) or edit one, in a dialog. Only for clients.manage; the server checks again. */
export function ClientEditor({ client }: { client?: ClientDetail }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant={client ? "secondary" : "primary"} size={client ? "sm" : "md"}>{client ? "Edit" : "Create client"}</Button>
      </DialogTrigger>
      {open && (
        <DialogContent className="max-h-[90dvh] max-w-2xl overflow-y-auto">
          <DialogTitle>{client ? `Edit client ${client.name}` : "Create client"}</DialogTitle>
          <DialogDescription>
            {client ? "Saved on the version you opened; if someone else changed it meanwhile you will see their change first." : "A new client starts active, in UAT."}
          </DialogDescription>
          <ClientFormBody client={client} onDone={() => setOpen(false)} />
        </DialogContent>
      )}
    </Dialog>
  );
}
