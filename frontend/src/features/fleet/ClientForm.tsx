import { Lock, SquarePlus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError, LABEL_COLON } from "@/components/ui/field";
import { Label } from "@/components/ui/label";
import { LabeledSelect } from "@/components/ui/select-field";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { useT } from "@/i18n";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import { staleCurrent } from "@/features/rbac/rbacApi";

import { type ClientDetail, type ClientInput, useCreateClientMutation, useUpdateClientMutation } from "./fleetApi";
import { KIND_LABELS, POLICY_LABELS, options } from "./labels";
import { SUPPORT_LINK_HINT, SUPPORT_LINK_MAX, supportLinkError, supportLinkSavedAs } from "./supportLink";
import { type Draft, toPayload, useVersionedDraft, withoutKeys } from "./versionedDraft";

const DATES = ["support_until", "contract_start", "contract_end"];
const SUPPORT_LINK = "support_whatsapp_url";

/** The support group link as sent: trimmed, and null when empty (none); the server cleans a paste and stores the
 * canonical link. Other fields unchanged. */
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
  const form = useVersionedDraft(client, toDraft);
  const { base, draft, changes, set } = form;
  const [create, creating] = useCreateClientMutation();
  const [update, updating] = useUpdateClientMutation();
  const [error, setError] = useState<unknown>(null);
  const saving = creating.isLoading || updating.isLoading;
  const fields = fieldErrors(error);
  const editable = withoutKeys(changes, ["slug"]); // the slug is set once, at creation
  const editing = base !== undefined;
  const linkError = supportLinkError(draft.support_whatsapp_url ?? "");
  const savedAs = supportLinkSavedAs(draft.support_whatsapp_url ?? "");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setError(null);
    if (linkError) return; // shown under the field; the server refuses it too
    if (!editing) {
      // a new client is always active, in UAT; empty optional fields are left to the server's defaults
      const filled = Object.fromEntries(Object.entries(draft).filter(([, value]) => value));
      const result = await create(withSupportLink(toPayload(filled, { dates: DATES })) as ClientInput & { name: string; slug: string });
      if (result.error) setError(result.error);
      else { toast.success("Client created."); onDone(); }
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
      <Field label="Support WhatsApp group link" hint={SUPPORT_LINK_HINT}>
        <Input maxLength={SUPPORT_LINK_MAX} dir="ltr" inputMode="url" autoComplete="off" spellCheck={false}
          aria-invalid={linkError ? true : undefined} value={draft.support_whatsapp_url}
          onChange={set("support_whatsapp_url")} placeholder="chat.whatsapp.com/…" />
      </Field>
      <FormError message={linkError} />
      {savedAs && (
        <p className="-mt-2 text-sm text-muted-foreground" aria-live="polite">
          Saved as <span dir="ltr" className="break-all font-mono text-foreground">{savedAs}</span> (over https; WhatsApp&apos;s extras removed)
        </p>
      )}
      {fieldError("support_whatsapp_url")}
      {!editing && (
        <StageChoice />
      )}
      <LabeledSelect label="Kind" value={draft.kind ?? ""} onValueChange={(value) => set("kind")({ target: { value } })}
          options={options(KIND_LABELS).map(([value, label]) => ({ value, label }))} />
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
        <Button type="submit" disabled={saving || !draft.name?.trim() || Boolean(linkError) || (editing && !Object.keys(editable).length)}>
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

/**
 * The stage of a new client, as a display (never a disabled input): a two-option segmented control with UAT chosen and
 * Live locked. Live opens from the client's page once the live checks pass, so nothing here is sent with the form.
 */
function StageChoice() {
  const { t } = useT();
  return (
    <div className="flex flex-col items-start gap-4">
      <Label id="client-stage-label" className={LABEL_COLON}>{t("clients.stage.label")}</Label>
      <div role="radiogroup" aria-labelledby="client-stage-label" className="inline-flex rounded-lg border border-border bg-muted p-0.5">
        <span role="radio" aria-checked="true" className="rounded-md bg-background px-3 py-1 text-sm font-medium text-t1 shadow-sm">
          {t("clients.stage.uat")}
        </span>
        <TooltipProvider delayDuration={150}>
        <Tooltip content={t("clients.stage.liveLocked")}>
          <span role="radio" aria-checked="false" aria-disabled="true" tabIndex={0} aria-describedby="client-stage-live-why"
            className="inline-flex cursor-not-allowed items-center gap-1.5 rounded-md px-3 py-1 text-sm text-t3">
            <Lock aria-hidden="true" className="size-3.5" />
            {t("clients.stage.live")}
          </span>
        </Tooltip>
        </TooltipProvider>
      </div>
      <p id="client-stage-live-why" className="text-sm text-muted-foreground">{t("clients.stage.hint")}</p>
    </div>
  );
}
