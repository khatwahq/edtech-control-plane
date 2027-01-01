import { ArrowRight, Building2, CircleCheck, FileSignature } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link } from "react-router";

import { financeReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { clientContractsPath } from "@/features/finance/financeApi";
import { clientPagePath } from "@/features/fleet/clientPath";
import { CLIENT_SLUG_HINT, CLIENT_SLUG_MAX, clientSlugError, slugifyClientName } from "@/features/fleet/clientSlug";
import type { ApiError } from "@/lib/api/errors";
import { fieldErrors } from "@/lib/api/errorMessages";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { convertErrorText } from "./codes";
import { type ProspectDetail, useConvertProspectMutation } from "./crmApi";

/** The client a converted lead became, as the refusal or the answer names it. */
function ClientLinks({ clientId, name }: { clientId: string; name?: string }) {
  const me = useMe();
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const readsFinance = financeReaders.some((key) => hasPermission(me, key));
  return (
    <div className="flex flex-wrap gap-3">
      {readsFinance && (
        <Button asChild>
          <Link to={clientContractsPath(clientId)} className="space-x-2">
            <FileSignature className="h-4 w-4" aria-hidden="true" /><span>{tx("Record the contract")}</span>
          </Link>
        </Button>
      )}
      <Button asChild variant={readsFinance ? "outline" : "default"}>
        <Link to={clientPagePath(clientId)} className="space-x-2">
          <Building2 className="h-4 w-4" aria-hidden="true" /><span>{name ? fill("Open {name}", { name }) : tx("Open the client")}</span>
        </Link>
      </Button>
    </div>
  );
}

/**
 * Convert to client (PR C6; docs/design/crm.md §3, §6): the Deal CRM's "Create deal" from a lead
 * (`pages/deals/CreateDeal.tsx`), reduced to the panel's form dialog. It says what will be created (a customer client
 * in UAT) and what stays on the lead; the client's name is prefilled from the brand (else the lead's name); the slug
 * is typed, checked as fleet checks it, and is also the confirmation (no step-up, CQ6); "Copy the contact" is on by
 * default. Convert is disabled while the request runs, so a double click sends one request (the server refuses a
 * second anyway: §9.3). No undo (CQ5).
 *
 * Success: links to the new client's finance page ("Record the contract", for finance readers) and to the client.
 * The page keeps the dialog mounted on a converted lead: the success refetches the lead (now converted), and the
 * success state must outlive that. A converted lead gets no trigger, so it offers no Convert.
 */
export function ConvertDialog({ prospect }: { prospect: ProspectDetail }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const [open, setOpen] = useState(false);
  // The slug follows the client's name until the person edits the slug by hand (`typedSlug`), then it stays theirs.
  const start = () => {
    const name = prospect.brand_name || prospect.name;
    return { name, slug: slugifyClientName(name), typedSlug: false, copy: true };
  };
  const [draft, setDraft] = useState(start);
  const [version, setVersion] = useState(prospect.version);
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState<{ clientId: string; name: string } | null>(null);
  const [convert, state] = useConvertProspectMutation();
  const slugError = clientSlugError(draft.slug);
  const fields = fieldErrors(error);
  const busy = state.isLoading;
  const ready = Boolean(draft.name.trim()) && Boolean(draft.slug) && !slugError;
  const convertedTo = (error as Partial<ApiError> | null)?.code === "already_converted" ? (error as ApiError).client_id : undefined;

  function reset(next: boolean) {
    if (next) { setDraft(start()); setVersion(prospect.version); setDone(null); }
    setError(null);
    setOpen(next);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !ready) return;
    setError(null);
    const name = draft.name.trim();
    const result = await convert({ id: prospect.id, version, slug: draft.slug, name, copy_contact: draft.copy });
    if (result.error) {
      setError(result.error);
      const stale = result.error as Partial<ApiError>;
      if (stale.code === "stale_version" && typeof stale.version === "number") setVersion(stale.version);
      return;
    }
    setDone({ clientId: result.data.client, name });
  }

  return (
    <Dialog open={open} onOpenChange={reset}>
      {prospect.stage !== "converted" && (
        <DialogTrigger asChild>
          <Button><ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-3.5 rtl:rotate-180" />{tx("Convert to client")}</Button>
        </DialogTrigger>
      )}
      {open && (
        <DialogContent size="form" className="max-h-[90vh] flex flex-col overflow-hidden">
          {done ? (
            <>
              <DialogHeader><DialogTitle>{fill("{name} is now a client", { name: prospect.name })}</DialogTitle></DialogHeader>
              <DialogDescription>
                {fill("{name} was created as a customer client in UAT. The lead stays converted and keeps its history.", { name: done.name })}
              </DialogDescription>
              <div role="status" className="flex items-start gap-3 rounded-lg bg-ok-tint p-3.5 text-[13px] text-t1">
                <CircleCheck className="mt-0.5 size-4 flex-none text-ok-text" aria-hidden="true" />
                <p>{tx("No contract was recorded: the price and terms belong to the client's finance page.")}</p>
              </div>
              <DialogFooter className="sm:justify-between gap-3">
                <ClientLinks clientId={done.clientId} name={done.name} />
                <Button variant="outline" onClick={() => reset(false)}>{tx("Close")}</Button>
              </DialogFooter>
            </>
          ) : (
            <>
              <DialogHeader><DialogTitle>{fill("Convert {name} to a client", { name: prospect.name })}</DialogTitle></DialogHeader>
              <DialogDescription>
                {tx("This creates a new customer client in UAT, active, that stops updates when its support ends. It can't be undone: a mistake is fixed by archiving the client.")}
              </DialogDescription>
              <form className="flex min-h-0 flex-1 flex-col gap-4" onSubmit={submit} aria-label={tx("Convert to client")}>
                <div className="grid min-h-0 flex-1 gap-2 space-y-2 overflow-y-auto -mx-1 px-1 py-2">
                  <Field label={tx("Client name")} hint={tx("Prefilled from the lead's brand. You can change it here or later.")}>
                    <Input required maxLength={200} value={draft.name} onChange={(event) => {
                      const name = event.target.value;
                      setDraft({ ...draft, name, slug: draft.typedSlug ? draft.slug : slugifyClientName(name) });
                    }} />
                  </Field>
                  <FormError message={fields.name?.map(tx).join(" ")} />
                  <Field label={tx("Slug")} hint={`${tx(CLIENT_SLUG_HINT)} ${tx("Typing it confirms the conversion.")}`}>
                    <Input required maxLength={CLIENT_SLUG_MAX} dir="ltr" autoComplete="off" spellCheck={false} placeholder="sample-teacher"
                      aria-invalid={slugError || fields.slug ? true : undefined} value={draft.slug}
                      onChange={(event) => setDraft({ ...draft, slug: event.target.value.trim(), typedSlug: true })} />
                  </Field>
                  <FormError message={slugError ? tx(slugError) : fields.slug?.map(tx).join(" ")} />
                  <div className="flex items-start gap-2 pt-2">
                    <Checkbox id="crm-convert-copy-contact" className="mt-0.5" checked={draft.copy}
                      onCheckedChange={(checked) => setDraft({ ...draft, copy: checked === true })} />
                    <div className="grid gap-1">
                      <Label htmlFor="crm-convert-copy-contact">{tx("Copy the contact to the client")}</Label>
                      <p className="m-0 text-[12.5px] text-t3">
                        {tx("The lead's name, phone (or WhatsApp when there is no phone) and email, as the client's Teacher contact.")}
                      </p>
                    </div>
                  </div>
                  <div className="rounded-lg bg-soft p-3.5 text-[12.5px] leading-[1.7] text-t2">
                    <p className="m-0 font-semibold text-t1">{tx("What stays on the lead")}</p>
                    <p className="mt-1">
                      {tx("Its history, activities, follow-ups, notes, source and subject. Open follow-ups stay open. The client's page shows them as Sales history.")}
                    </p>
                  </div>
                </div>
                <FormError message={error && !Object.keys(fields).length ? tx(convertErrorText(error)) : null} />
                {convertedTo && <ClientLinks clientId={convertedTo} />}
                <DialogFooter>
                  <Button type="button" variant="ghost" onClick={() => reset(false)}>{tx("Cancel")}</Button>
                  <Button type="submit" disabled={busy || !ready || Boolean(convertedTo)}>{tx(busy ? "Converting…" : "Convert")}</Button>
                </DialogFooter>
              </form>
            </>
          )}
        </DialogContent>
      )}
    </Dialog>
  );
}
