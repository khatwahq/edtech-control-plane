import { Plus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { Dialog, DialogTrigger } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { FieldPair, SegmentField, SheetForm, SheetFrame } from "@/components/ui/form-sheet";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import { staleCurrent } from "@/features/rbac/rbacApi";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { type ClientDetail, type ClientInput, useCreateClientMutation, useUpdateClientMutation } from "./fleetApi";
import { KIND_LABELS, options } from "./labels";
import { SUPPORT_LINK_HINT, SUPPORT_LINK_MAX, supportLinkError } from "./supportLink";
import { type Draft, toPayload, useVersionedDraft, withoutKeys } from "./versionedDraft";

const DATES = ["support_until", "contract_start", "contract_end"];
const SUPPORT_LINK = "support_whatsapp_url";
const SLUG = /^[a-z0-9]+(-[a-z0-9]+)*$/; // the server's rule (fleet/validators.py)

/** The support group link as sent: trimmed, and null when empty (none). Other fields unchanged. */
function withSupportLink<T extends Record<string, unknown>>(payload: T): T {
  if (!(SUPPORT_LINK in payload)) return payload;
  const value = String(payload[SUPPORT_LINK] ?? "").trim();
  return { ...payload, [SUPPORT_LINK]: value || null };
}

function toDraft(client?: ClientDetail): Draft {
  return {
    name: client?.name ?? "",
    slug: client?.slug ?? "",
    kind: client?.kind ?? "customer",
    support_policy: client?.support_policy ?? "stop",
    support_until: client?.support_until ?? "",
    contract_start: client?.contract_start ?? "",
    contract_end: client?.contract_end ?? "",
    notes: client?.notes ?? "",
    domain: client?.domain ?? "",
    support_whatsapp_url: client?.support_whatsapp_url ?? "",
  };
}

function ClientFormBody({ client, onDone }: { client?: ClientDetail; onDone: () => void }) {
  const tx = useBoardText();
  const form = useVersionedDraft(client, toDraft);
  const { base, draft, changes, set } = form;
  const [create, creating] = useCreateClientMutation();
  const [update, updating] = useUpdateClientMutation();
  const [error, setError] = useState<unknown>(null);
  const [shown, setShown] = useState<Record<string, string>>({});
  const saving = creating.isLoading || updating.isLoading;
  const fields = fieldErrors(error);
  const editable = withoutKeys(changes, ["slug"]); // the slug is set once, at creation
  const editing = base !== undefined;
  const linkError = supportLinkError(draft.support_whatsapp_url ?? "");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setError(null);
    const slug = draft.slug?.trim() ?? "";
    const wrong: Record<string, string> = editing || SLUG.test(slug) ? {} : { slug: slug ? "Use only lower-case letters, digits and single dashes." : "Write the slug." };
    setShown(wrong);
    if (linkError || Object.keys(wrong).length) return; // shown under the field; the server refuses it too
    if (!editing) {
      // a new client is always active, in UAT; empty optional fields are left to the server's defaults
      const filled = Object.fromEntries(Object.entries(draft).filter(([, value]) => value));
      const result = await create(withSupportLink(toPayload(filled, { dates: DATES })) as ClientInput & { name: string; slug: string });
      if (result.error) setError(result.error);
      else { toast.success(tx("Client created.")); onDone(); }
      return;
    }
    const result = await update({ id: base.id, version: base.version, ...withSupportLink(toPayload(editable, { dates: DATES })) });
    if (result.error) {
      setError(result.error);
      // Changed by someone else meanwhile: nothing was saved. Show the client as it is now with this person's edits
      // kept on top, to review and save again on the new version.
      const current = staleCurrent<ClientDetail>(result.error);
      if (current) form.rebase(current);
      return;
    }
    toast.success(tx("Client updated."));
    onDone();
  }

  const errorOf = (name: string) => (shown[name] ? tx(shown[name]) : fields[name]?.map((message) => tx(message)).join(" "));
  const day = (name: string, label: string) => (
    <Field label={label} error={errorOf(name)}>
      <DatePicker placeholder={tx("Pick a date")} value={draft[name] ?? ""} onChange={(value) => set(name)({ target: { value } })} />
    </Field>
  );
  return (
    <SheetForm onSubmit={submit} busy={saving} disabled={!draft.name?.trim() || Boolean(linkError) || (editing && !Object.keys(editable).length)} submit={tx(editing ? "Save changes" : "Create client")}
      error={error && !Object.keys(fields).length ? tx(describeApiError(error)) : null}>
      <Field required label={tx("Name")} error={errorOf("name")}><Input required maxLength={200} value={draft.name} onChange={set("name")} /></Field>
      {!editing && (
        <Field required label={tx("Slug")} hint={tx("Lower-case letters, digits and dashes. Set once; it cannot change later.")} error={errorOf("slug")}>
          <Input required maxLength={63} dir="ltr" className="font-mono" value={draft.slug} onChange={set("slug")} />
        </Field>
      )}
      <Field label={tx("Domain")} hint={tx("The client's own domain, lower case, without https:// (for example example.org). The outside probe checks it, api. and dashboard. under it.")} error={errorOf("domain")}>
        <Input maxLength={253} dir="ltr" className="font-mono" value={draft.domain} onChange={set("domain")} placeholder="example.org" />
      </Field>
      <Field label={tx("Support WhatsApp group link")} hint={tx(SUPPORT_LINK_HINT)} error={linkError ? tx(linkError) : errorOf("support_whatsapp_url")}>
        <Input maxLength={SUPPORT_LINK_MAX} dir="ltr" inputMode="url" autoComplete="off" spellCheck={false} className="font-mono"
          aria-invalid={linkError ? true : undefined} value={draft.support_whatsapp_url}
          onChange={set("support_whatsapp_url")} placeholder="chat.whatsapp.com/…" />
      </Field>
      <SegmentField label={tx("Kind")} value={draft.kind ?? ""} onValueChange={(value) => set("kind")({ target: { value } })} error={errorOf("kind")}
        options={options(KIND_LABELS).map(([value, label]) => ({ value, label: tx(label) }))} />
      <SegmentField label={tx("When support ends")} hint={tx("Updates stop unless you choose otherwise.")} value={draft.support_policy ?? ""} onValueChange={(value) => set("support_policy")({ target: { value } })} error={errorOf("support_policy")}
        options={[{ value: "stop", label: tx("Stop updates") }, { value: "continue", label: tx("Keep updating") }]} />
      {day("support_until", tx("Support until"))}
      <FieldPair>
        {day("contract_start", tx("Contract start"))}
        {day("contract_end", tx("Contract end"))}
      </FieldPair>
      <Field label={tx("Notes")} hint={tx("No passwords, keys or other secrets: they never belong in the panel.")} error={errorOf("notes")}>
        <Textarea rows={3} maxLength={1000} value={draft.notes} onChange={set("notes")} />
      </Field>
    </SheetForm>
  );
}

/** Create a client (no `client`) or edit one, in a dialog. Only for clients.manage; the server checks again. */
export function ClientEditor({ client, newLabel }: { client?: ClientDetail; /** The Clients list's own "New client" button (the board's 28 px primary with a plus), in the viewer's language. */ newLabel?: string }) {
  const [open, setOpen] = useState(false);
  const tx = useBoardText();
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        {client ? <Button type="button" variant="secondary">{tx("Edit")}</Button> : (
          <Button type="button">
            <Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />
            <span>{newLabel ?? tx("Create client")}</span>
          </Button>
        )}
      </DialogTrigger>
      {open && (
        <SheetFrame title={client ? tx("Edit client {name}").replace("{name}", client.name) : tx("Create client")}
          description={tx(client ? "Saved on the version you opened; if someone else changed it meanwhile you will see their change first." : "A new client starts active, in UAT.")}>
          <ClientFormBody client={client} onDone={() => setOpen(false)} />
        </SheetFrame>
      )}
    </Dialog>
  );
}
