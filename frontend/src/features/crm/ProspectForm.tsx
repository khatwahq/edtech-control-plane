import { SquarePlus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { LabeledSelect } from "@/components/ui/select-field";
import { Textarea } from "@/components/ui/textarea";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { staleCurrent } from "@/features/rbac/rbacApi";
import { type Draft, useVersionedDraft } from "@/features/fleet/versionedDraft";
import { fieldErrors } from "@/lib/api/errorMessages";

import { CONTACT_LABEL, crmErrorText } from "./codes";
import {
  type ContactField, type ProspectDetail, type ProspectInput, useCreateProspectMutation, useGetAssigneesQuery,
  useGetCrmOptionsQuery, useUpdateProspectMutation,
} from "./crmApi";

const CONTACTS: ContactField[] = ["phone", "whatsapp", "email"];
const TEXT = ["name", "brand_name", "subject", "notes", "source", "kind"] as const;
const ME = "__me__";

function toDraft(prospect?: ProspectDetail): Draft {
  return {
    name: prospect?.name ?? "",
    brand_name: prospect?.brand_name ?? "",
    subject: prospect?.subject ?? "",
    source: prospect?.source ?? "",
    kind: prospect?.kind ?? "fresh",
    notes: prospect?.notes ?? "",
    // a contact is never sent to the form in clear: empty means "unchanged" on an edit
    phone: "",
    whatsapp: "",
    email: "",
    assignee: ME,
  };
}

/**
 * The fields of the Deal CRM's Add Lead modal (components/leads/AddLead.tsx), for a prospect: name, brand, subject,
 * source, phone, WhatsApp, email, notes, and the assignee for crm.assign holders. The contacts go in the POST or PATCH
 * body only. A duplicate is refused with words that never repeat the number or address (§9.2).
 */
function ProspectFormBody({ prospect, onDone }: { prospect?: ProspectDetail; onDone: (created?: string) => void }) {
  const me = useMe();
  const canAssign = hasPermission(me, "crm.assign", "all");
  const form = useVersionedDraft(prospect, toDraft);
  const { base, draft, changes, set } = form;
  const options = useGetCrmOptionsQuery().currentData;
  const people = useGetAssigneesQuery(undefined, { skip: !canAssign || prospect !== undefined }).currentData?.results ?? [];
  const [create, creating] = useCreateProspectMutation();
  const [update, updating] = useUpdateProspectMutation();
  const [error, setError] = useState<unknown>(null);
  const saving = creating.isLoading || updating.isLoading;
  const fields = fieldErrors(error);
  const editing = base !== undefined;

  function payload(values: Draft): ProspectInput {
    const body: Record<string, string | null> = {};
    for (const name of TEXT) if (name in values) body[name] = name === "source" ? values.source || null : values[name]!.trim();
    for (const name of CONTACTS) if (values[name]?.trim()) body[name] = values[name]!.trim();
    return body as ProspectInput;
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setError(null);
    if (!editing) {
      const body = Object.fromEntries(Object.entries(payload(draft)).filter(([, value]) => value)) as ProspectInput & { name: string; assignee?: string | null };
      if (canAssign && draft.assignee !== ME) body.assignee = draft.assignee || null;
      const result = await create(body);
      if (result.error) setError(result.error);
      else { toast.success("Lead added."); onDone(result.data.id); }
      return;
    }
    const result = await update({ id: base.id, version: base.version, ...payload(changes) });
    if (result.error) {
      setError(result.error);
      const current = staleCurrent<ProspectDetail>(result.error);
      if (current) form.rebase(current); // someone else's change is shown, this person's edits stay on top
      return;
    }
    toast.success("Lead updated.");
    onDone();
  }

  const fieldError = (name: string) => <FormError message={fields[name]?.join(" ")} />;
  const choose = (name: string) => (value: string) => set(name)({ target: { value } });
  const sources = (options?.sources ?? []).filter((source) => source.is_active || source.slug === base?.source);
  const changed = Object.keys(changes).filter((key) => key !== "assignee").length > 0;
  return (
    <form onSubmit={submit} className="grid gap-4">
      <Field label="Name"><Input required maxLength={200} value={draft.name} onChange={set("name")} /></Field>
      {fieldError("name")}
      <Field label="Brand" hint="How the teacher is known to students; it becomes the client's name on conversion.">
        <Input maxLength={200} value={draft.brand_name} onChange={set("brand_name")} />
      </Field>
      {fieldError("brand_name")}
      <Field label="Subject" hint="The subject or field taught, for example “Physics, secondary stage”.">
        <Input maxLength={100} value={draft.subject} onChange={set("subject")} />
      </Field>
      {fieldError("subject")}
      <LabeledSelect label="Type" value={draft.kind ?? "fresh"} onValueChange={choose("kind")}
        options={[{ value: "fresh", label: "Fresh: a new enquiry" }, { value: "cold", label: "Cold: found by us, no enquiry yet" }]} />
      {fieldError("kind")}
      <LabeledSelect label="Source" value={draft.source ?? ""} onValueChange={choose("source")}
        options={[{ value: "", label: "No source" }, ...sources.map((source) => ({ value: source.slug, label: source.name }))]} />
      {fieldError("source")}
      {CONTACTS.map((name) => {
        const current = prospect?.contacts[name];
        return (
          <div key={name} className="grid gap-4">
            <Field label={CONTACT_LABEL[name]}
              hint={editing ? (current ? `Leave empty to keep the current one (${current}).` : "Not set.") : name === "email" ? undefined : "Egypt (+20) is assumed when no country code is typed."}>
              <Input type={name === "email" ? "email" : "tel"} dir="ltr" autoComplete="off" spellCheck={false}
                maxLength={name === "email" ? 254 : 40} value={draft[name]} onChange={set(name)} />
            </Field>
            {fieldError(name)}
          </div>
        );
      })}
      <Field label="Notes" hint="A short standing summary. Dated notes go in the Notes tab.">
        <Textarea rows={3} maxLength={1000} value={draft.notes} onChange={set("notes")} />
      </Field>
      {fieldError("notes")}
      {!editing && canAssign && (
        <>
          <LabeledSelect label="Assignee" value={draft.assignee ?? ME} onValueChange={choose("assignee")}
            options={[{ value: ME, label: "Me" }, { value: "", label: "Unassigned" },
              ...people.filter((person) => person.id !== me?.id).map((person) => ({ value: person.id, label: person.name }))]} />
          {fieldError("assignee")}
        </>
      )}
      <FormError message={error && !Object.keys(fields).length ? crmErrorText(error) : null} />
      <DialogFooter>
        <Button type="submit" disabled={saving || !draft.name?.trim() || (editing && !changed)}>
          {editing ? "Save changes" : "Add lead"}
        </Button>
      </DialogFooter>
    </form>
  );
}

/** "New prospect" (no `prospect`) or "Edit": the same form, in a dialog. crm.manage only; the server checks again. */
export function ProspectEditor({ prospect, onCreated }: { prospect?: ProspectDetail; onCreated?: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        {prospect ? <Button type="button">Edit</Button>
          : <Button type="button" size="lg"><SquarePlus className="w-4 h-4 mr-2" /><span>New lead</span></Button>}
      </DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[625px] max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{prospect ? `Edit ${prospect.name}` : "New lead"}</DialogTitle>
          </DialogHeader>
          <DialogDescription className="sr-only">
            {prospect ? "Saved on the version you opened; if someone else changed it meanwhile you will see their change first."
              : "A new lead starts at the first stage of the pipeline."}
          </DialogDescription>
          <ProspectFormBody prospect={prospect} onDone={(created) => { setOpen(false); if (created) onCreated?.(created); }} />
        </DialogContent>
      )}
    </Dialog>
  );
}
