import { UserRound } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog, DialogTrigger } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { SheetForm, SheetFrame } from "@/components/ui/form-sheet";
import { Input } from "@/components/ui/input";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import { staleCurrent } from "@/features/rbac/rbacApi";
import { useBoardText } from "@/pages/designV2/useBoardText";

import {
  type ClientDetail, type Contact, useAddContactMutation, useRemoveContactMutation, useUpdateContactMutation,
} from "./fleetApi";
import { type Draft, useVersionedDraft } from "./versionedDraft";

/*
 * Contacts are personal data (names, emails, phones). They are read with the client, shown here, and kept only in
 * component state and the in-memory API cache, which sign-out clears. They never go into the URL, browser storage or
 * the console. Each write's answer (the client with all its contacts) is dropped from the mutation state as soon as it
 * settles (`reset`); the cached client is what the panel shows.
 */

type ContactRecord = Contact & { version: number };

function contactDraft(contact?: ContactRecord): Draft {
  return { name: contact?.name ?? "", email: contact?.email ?? "", phone: contact?.phone ?? "", role_label: contact?.role_label ?? "" };
}

function ContactFormBody({ client, contact, onDone }: { client: ClientDetail; contact?: Contact; onDone: () => void }) {
  const form = useVersionedDraft<ContactRecord>(contact && { ...contact, version: client.version }, contactDraft);
  const { base, draft, changes, set } = form;
  // A new contact is added on the client's version as the person saw it when they opened the form.
  const tx = useBoardText();
  const [addVersion, setAddVersion] = useState(client.version);
  const [add, adding] = useAddContactMutation();
  const [update, updating] = useUpdateContactMutation();
  const [error, setError] = useState<unknown>(null);
  const [badEmail, setBadEmail] = useState(false);
  const saving = adding.isLoading || updating.isLoading;
  const fields = fieldErrors(error);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setError(null);
    const email = draft.email?.trim() ?? "";
    const wrong = Boolean(email) && !/^\S+@\S+\.\S+$/.test(email);
    setBadEmail(wrong);
    if (wrong) return;
    const request = base
      ? update({ clientId: client.id, contactId: base.id, version: base.version, ...changes })
      : add({ clientId: client.id, version: addVersion, ...Object.fromEntries(Object.entries(draft).filter(([, value]) => value)) });
    const result = await request;
    request.reset(); // drop this request's answer (a 409 carries the client with its contacts) from the mutation state
    if (!result.error) {
      toast.success(tx(base ? "Contact updated." : "Contact added."));
      onDone();
      return;
    }
    setError(result.error);
    const current = staleCurrent<ClientDetail>(result.error);
    if (!current) return;
    // Changed meanwhile: nothing was saved. Keep what this person typed, on the client as it is now.
    if (!base) setAddVersion(current.version);
    else {
      const now = current.contacts.find((item) => item.id === base.id);
      if (now) form.rebase({ ...now, version: current.version });
      else setError({ code: "not_found", message: tx("This contact was removed meanwhile."), fields: {} });
    }
  }

  return (
    <SheetForm onSubmit={submit} busy={saving} disabled={!draft.name?.trim() || (base && !Object.keys(changes).length)} submit={tx(base ? "Save contact" : "Add contact")}
      note={tx("Contact details are personal data: they stay in the panel and are never put in a link.")} error={error && !Object.keys(fields).length ? tx(describeApiError(error)) : null}>
      <Field required label={tx("Contact name")} error={fields.name?.map((message) => tx(message)).join(" ")}><Input required autoComplete="off" maxLength={200} value={draft.name} onChange={set("name")} /></Field>
      <Field label={tx("Role")} hint={tx("For example: head teacher, accounts.")} error={fields.role_label?.map((message) => tx(message)).join(" ")}><Input autoComplete="off" maxLength={100} value={draft.role_label} onChange={set("role_label")} /></Field>
      <Field label={tx("Email")} error={badEmail ? tx("Write the email in full, like name@example.org.") : fields.email?.map((message) => tx(message)).join(" ")}><Input type="email" autoComplete="off" dir="ltr" maxLength={254} value={draft.email} onChange={set("email")} /></Field>
      <Field label={tx("Phone")} error={fields.phone?.map((message) => tx(message)).join(" ")}><Input type="tel" autoComplete="off" dir="ltr" maxLength={40} value={draft.phone} onChange={set("phone")} /></Field>
    </SheetForm>
  );
}

/** The contact form's dialog content; the trigger button (below) or a row's menu (the hub) opens it. */
function ContactDialogContent({ client, contact, onDone }: { client: ClientDetail; contact?: Contact; onDone: () => void }) {
  const tx = useBoardText();
  return (
    <SheetFrame title={contact ? tx("Edit contact") : tx("Add a contact to {name}").replace("{name}", client.name)} description={tx("Contact details are personal data.")}>
      <ContactFormBody client={client} contact={contact} onDone={onDone} />
    </SheetFrame>
  );
}

/** Add or edit a contact, opened from elsewhere (the hub's People tab): the same form and writes as the Add and Edit buttons. */
export function ContactDialog({ client, contact, open, onOpenChange }: { client: ClientDetail; contact?: Contact; open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && <ContactDialogContent client={client} contact={contact} onDone={() => onOpenChange(false)} />}
    </Dialog>
  );
}

function ContactEditor({ client, contact }: { client: ClientDetail; contact?: Contact }) {
  const tx = useBoardText();
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button type="button" variant="secondary" aria-label={contact ? `${tx("Edit contact")} ${contact.name}` : undefined}>
          {contact ? tx("Edit") : tx("Add contact")}
        </Button>
      </DialogTrigger>
      {open && <ContactDialogContent client={client} contact={contact} onDone={() => setOpen(false)} />}
    </Dialog>
  );
}

/** Remove a contact after a confirmation; with `open` and `onOpenChange` it is opened from elsewhere instead of by its own button. */
export function RemoveContact({ client, contact, open, onOpenChange }: { client: ClientDetail; contact: Contact; open?: boolean; onOpenChange?: (open: boolean) => void }) {
  const [remove] = useRemoveContactMutation();
  const tx = useBoardText();
  return (
    <ConfirmAction
      trigger={onOpenChange ? undefined : tx("Remove")} open={open} onOpenChange={onOpenChange} danger title={tx("Remove this contact?")} confirmLabel={tx("Remove contact")} success={tx("Contact removed.")}
      description={<p>{tx("{name} is removed from {client}. The audit log keeps that a contact was removed, not their details.").replace("{name}", contact.name).replace("{client}", client.name)}</p>}
      version={client.version}
      run={async (version) => {
        const request = remove({ clientId: client.id, contactId: contact.id, version });
        const result = await request;
        request.reset(); // drop the answer (the client with its contacts) from the mutation state
        return result;
      }}
    />
  );
}

export function Contacts({ client, canManage }: { client: ClientDetail; canManage: boolean }) {
  const tx = useBoardText();
  const editable = canManage && client.status !== "archived";
  return (
    <section aria-labelledby="contacts-heading" className="space-y-3 border-t border-border pt-4">
      <div className="flex items-center justify-between gap-3">
        <h3 id="contacts-heading" className="text-row font-semibold text-t1">{tx("Contacts")}</h3>
        {editable && <ContactEditor client={client} />}
      </div>
      {client.status === "archived" && canManage && <p className="text-meta text-t3">{tx("Restore the client to change its contacts.")}</p>}
      {client.contacts.length ? (
        <ul aria-label={tx("Contacts")} className="divide-y divide-border rounded-lg border border-border">
          {client.contacts.map((contact) => (
            <li key={contact.id} className="flex items-start justify-between gap-3 p-3">
              <div className="min-w-0 text-sm">
                <p className="font-medium text-t1">{contact.name}{contact.role_label && <span className="text-t3"> · {contact.role_label}</span>}</p>
                {contact.email && <p className="break-all text-t3">{contact.email}</p>}
                {contact.phone && <p className="text-t3" dir="ltr">{contact.phone}</p>}
              </div>
              {editable && (
                <div className="flex shrink-0 gap-2">
                  <ContactEditor client={client} contact={contact} />
                  <RemoveContact client={client} contact={contact} />
                </div>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="flex items-center gap-2 text-sm text-t3"><UserRound aria-hidden="true" className="h-4 w-4" /> {tx("No contacts yet.")}</p>
      )}
    </section>
  );
}
