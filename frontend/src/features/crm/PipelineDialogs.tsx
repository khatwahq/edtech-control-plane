import { UserPlus } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { LabeledSelect } from "@/components/ui/select-field";
import { Textarea } from "@/components/ui/textarea";
import { ManageListLink } from "@/features/lists/ManageListLink";
import type { ApiError } from "@/lib/api/errors";
import { fieldErrors } from "@/lib/api/errorMessages";

import { crmErrorText, isStale } from "./codes";
import {
  type Prospect, type ProspectDetail, useAssignProspectMutation, useBulkAssignMutation, useGetAssigneesQuery,
  useGetCrmOptionsQuery, useMarkLostMutation,
} from "./crmApi";

/** The version a refused write reported as current (409 stale_version), so a second try is a decision on it. */
function currentVersion(error: unknown): number | undefined {
  return isStale(error) ? (error as ApiError).version : undefined;
}

/**
 * Assign (the Deal CRM's AssignTo, components/leads/AssignTo.tsx): one prospect from its sheet, or the rows chosen in
 * the list (at most 50, all or nothing). crm.assign only; the server applies the three checks of §4.1 and its refusal
 * is shown in words.
 */
export function AssignDialog({ prospects, onDone, bulk = false }: {
  prospects: (Prospect | ProspectDetail)[];
  onDone?: () => void;
  bulk?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [assignee, setAssignee] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [versions, setVersions] = useState<Record<string, number>>({});
  const people = useGetAssigneesQuery(undefined, { skip: !open }).currentData?.results;
  const [assignOne, one] = useAssignProspectMutation();
  const [assignMany, many] = useBulkAssignMutation();
  const navigate = useNavigate();
  const busy = one.isLoading || many.isLoading;
  const target = assignee === "__none__" ? null : assignee;
  const noun = prospects.length === 1 ? "lead" : "leads";

  async function submit() {
    setError(null);
    const items = prospects.map((prospect) => ({ id: prospect.id, version: versions[prospect.id] ?? prospect.version }));
    if (!bulk) {
      const result = await assignOne({ ...items[0]!, assignee: target });
      if (result.error) {
        setError(result.error);
        const version = currentVersion(result.error);
        if (version !== undefined) setVersions({ [items[0]!.id]: version });
        return;
      }
      setOpen(false);
      toast.success(target ? "Lead assigned." : "Lead unassigned.");
      // 204: assigned away from someone who sees only their own prospects: done, and no longer theirs to open
      if (result.data === null) navigate("/crm/leads");
      onDone?.();
      return;
    }
    const result = await assignMany({ assignee: target, items });
    if (result.error) { setError(result.error); return; }
    setOpen(false);
    toast.success(`${result.data.assigned} ${result.data.assigned === 1 ? "lead" : "leads"} ${target ? "assigned" : "unassigned"}.`);
    onDone?.();
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { setError(null); setAssignee(""); setVersions({}); setOpen(next); }}>
      <DialogTrigger asChild>
        {bulk ? (
          <Button variant="ghost" className="space-x-2 text-white hover:bg-white/10 hover:text-white">
            <UserPlus className="w-4 h-4" aria-hidden="true" /><span>Assign</span>
          </Button>
        ) : <Button className="space-x-2"><UserPlus className="w-4 h-4" aria-hidden="true" /><span>Assign</span></Button>}
      </DialogTrigger>
      {open && (
        <DialogContent size="form">
          <DialogHeader>
            <DialogTitle>{bulk ? `Assign ${prospects.length} ${noun}` : `Assign ${prospects[0]?.name ?? "lead"}`}</DialogTitle>
          </DialogHeader>
          <DialogDescription>
            The assignee sees the {noun} and {prospects.length === 1 ? "its" : "their"} open follow-ups move to them.
            {bulk ? " All or nothing: if one cannot be assigned, none is." : ""}
          </DialogDescription>
          <LabeledSelect label="Assign to" value={assignee} onValueChange={setAssignee}
            options={[
              { value: "", label: people ? "Choose a person" : "Loading people…", disabled: true },
              { value: "__none__", label: "Nobody (unassigned)" },
              ...(people ?? []).map((person) => ({ value: person.id, label: person.name })),
            ]} />
          <FormError message={fieldErrors(error).assignee?.join(" ") ?? (error ? crmErrorText(error) : null)} />
          <DialogFooter>
            <Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
            <Button disabled={busy || !assignee} onClick={() => void submit()}>Assign</Button>
          </DialogFooter>
        </DialogContent>
      )}
    </Dialog>
  );
}

/**
 * Mark lost (the Deal CRM's cancel reason on an action): a lost reason, and a description when the reason asks for
 * one. Open follow-ups are cancelled with it. crm.manage only.
 *
 * On the sheet it has its own "Mark lost" button. The board opens it itself on a drop into Lost (the Deal CRM's
 * `closed-by-modal.tsx` on a drop into Closed): it passes `open`, hears every close through `onOpenChange`, and
 * `onLost` once the prospect is lost.
 */
export function LostDialog({ prospect, open: shown, onOpenChange, onLost }: {
  prospect: Pick<Prospect, "id" | "name" | "version">;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  onLost?: () => void;
}) {
  const [ownOpen, setOwnOpen] = useState(false);
  const controlled = shown !== undefined;
  const open = controlled ? shown : ownOpen;
  const setOpen = (next: boolean) => {
    if (!controlled) setOwnOpen(next);
    onOpenChange?.(next);
  };
  const [reason, setReason] = useState("");
  const [description, setDescription] = useState("");
  const [version, setVersion] = useState(prospect.version);
  const [error, setError] = useState<unknown>(null);
  const reasons = (useGetCrmOptionsQuery().currentData?.lost_reasons ?? []).filter((item) => item.is_active);
  const [markLost, state] = useMarkLostMutation();
  const chosen = reasons.find((item) => item.slug === reason);
  const needsDescription = Boolean(chosen?.requires_description);
  const fields = fieldErrors(error);

  async function submit() {
    setError(null);
    const result = await markLost({ id: prospect.id, version, reason, description: description.trim() });
    if (result.error) {
      setError(result.error);
      const current = currentVersion(result.error);
      if (current !== undefined) setVersion(current);
      return;
    }
    onLost?.();
    setOpen(false);
    toast.success("Lead marked lost.");
  }

  // a board drop opens it without its trigger: start from the prospect as it is now
  const [openedFor, setOpenedFor] = useState<string | null>(null);
  if (controlled && open && openedFor !== prospect.id) {
    setOpenedFor(prospect.id); setError(null); setReason(""); setDescription(""); setVersion(prospect.version);
  } else if (controlled && !open && openedFor !== null) {
    setOpenedFor(null);
  }

  return (
    <Dialog open={open} onOpenChange={(next) => {
      setError(null); setReason(""); setDescription(""); setVersion(prospect.version); setOpen(next);
    }}>
      {!controlled && <DialogTrigger asChild><Button variant="destructive">Mark lost</Button></DialogTrigger>}
      {open && (
        <DialogContent size="form">
          <DialogHeader><DialogTitle>Mark {prospect.name} lost</DialogTitle></DialogHeader>
          <DialogDescription>Its open follow-ups are cancelled. It can be reopened later.</DialogDescription>
          <LabeledSelect label="Reason" manage={<ManageListLink list="lost_reasons" />} value={reason} onValueChange={setReason}
            options={[{ value: "", label: "Choose a reason", disabled: true }, ...reasons.map((item) => ({ value: item.slug, label: item.name }))]} />
          <FormError message={fields.reason?.join(" ")} />
          {needsDescription && (
            <Field label="Description" hint="This reason needs a few words.">
              <Textarea rows={3} maxLength={500} value={description} onChange={(event) => setDescription(event.target.value)} />
            </Field>
          )}
          <FormError message={fields.description?.join(" ")} />
          <FormError message={error && !Object.keys(fields).length ? crmErrorText(error) : null} />
          <DialogFooter>
            <Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
            <Button variant="destructive" disabled={state.isLoading || !reason || (needsDescription && !description.trim())}
              onClick={() => void submit()}>Mark lost</Button>
          </DialogFooter>
        </DialogContent>
      )}
    </Dialog>
  );
}
