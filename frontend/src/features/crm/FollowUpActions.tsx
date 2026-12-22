import { SquareCheckBig } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { DatePicker } from "@/components/ui/date-picker";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { formatDay } from "@/lib/datetime";
import { fieldErrors } from "@/lib/api/errorMessages";

import { crmErrorText, isStale } from "./codes";
import {
  type FollowUp, useCancelFollowUpMutation, useCompleteFollowUpMutation, useGetProspectQuery, useRescheduleFollowUpMutation,
} from "./crmApi";
import { shortTime } from "./format";
import { LogActivityDialog } from "./LogActivityDialog";

/** Reschedule a follow-up: a new day and an optional time (Cairo), on the version shown. */
export function RescheduleDialog({ followUp }: { followUp: Pick<FollowUp, "id" | "version" | "title" | "due_on" | "due_time"> }) {
  const [open, setOpen] = useState(false);
  const [day, setDay] = useState(followUp.due_on);
  const [time, setTime] = useState(shortTime(followUp.due_time));
  const [error, setError] = useState<unknown>(null);
  const [reschedule, state] = useRescheduleFollowUpMutation();
  const fields = fieldErrors(error);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    const result = await reschedule({ id: followUp.id, version: followUp.version, due_on: day, due_time: time || null });
    if (result.error) { setError(result.error); return; }
    setOpen(false);
    toast.success("Follow-up rescheduled.");
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { setError(null); setDay(followUp.due_on); setTime(shortTime(followUp.due_time)); setOpen(next); }}>
      <DialogTrigger asChild><Button variant="outline" size="sm">Reschedule</Button></DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[450px]">
          <DialogHeader><DialogTitle>Reschedule “{followUp.title}”</DialogTitle></DialogHeader>
          <DialogDescription>Now due {formatDay(followUp.due_on)}{followUp.due_time ? `, ${shortTime(followUp.due_time)}` : ""}.</DialogDescription>
          <form className="grid gap-4" onSubmit={submit}>
            <Field label="Due day"><DatePicker value={day} onChange={setDay} /></Field>
            <FormError message={fields.due_on?.join(" ")} />
            <Field label="Due time" hint="Optional, Cairo time."><Input type="time" value={time} onChange={(event) => setTime(event.target.value)} /></Field>
            <FormError message={fields.due_time?.join(" ")} />
            <FormError message={error && !Object.keys(fields).length ? crmErrorText(error) : null} />
            <DialogFooter><Button type="submit" disabled={state.isLoading || !day}>Reschedule</Button></DialogFooter>
          </form>
        </DialogContent>
      )}
    </Dialog>
  );
}

/**
 * Done and log: C3's Log activity dialog, opened on the follow-up's prospect with "Completes follow-up" set to this
 * one, so what was done is logged and the follow-up closed in one request. The prospect is loaded only when asked.
 */
function DoneAndLog({ followUp }: { followUp: FollowUp }) {
  const [open, setOpen] = useState(false);
  const prospect = useGetProspectQuery(followUp.prospect, { skip: !open });
  return (
    <>
      <Button variant="outline" size="sm" className="space-x-1" disabled={open && !prospect.currentData && !prospect.isError} onClick={() => setOpen(true)}>
        <SquareCheckBig className="h-3.5 w-3.5" aria-hidden="true" /><span>Done and log…</span>
      </Button>
      {open && prospect.currentData && (
        <LogActivityDialog prospect={prospect.currentData} completes={followUp.id} open onOpenChange={setOpen} />
      )}
      {open && prospect.isError && <FormError message={crmErrorText(prospect.error)} />}
    </>
  );
}

/**
 * A follow-up's actions, for a holder of crm.manage on an open one: Done, Done and log, Reschedule and Cancel, each on
 * the version shown. A refusal is said in words (a lost prospect's 409, a stale version, a closed follow-up).
 */
export function FollowUpActions({ followUp }: { followUp: FollowUp }) {
  const [complete, completing] = useCompleteFollowUpMutation();
  const [cancel] = useCancelFollowUpMutation();
  const [error, setError] = useState<unknown>(null);

  async function done() {
    setError(null);
    const result = await complete({ id: followUp.id, version: followUp.version });
    if (result.error) setError(result.error);
    else toast.success("Follow-up done.");
  }

  return (
    <div className="space-y-1">
      <div className="flex flex-wrap gap-2">
        <Button size="sm" disabled={completing.isLoading} onClick={() => void done()}>Done</Button>
        <DoneAndLog followUp={followUp} />
        <RescheduleDialog followUp={followUp} />
        <ConfirmAction trigger="Cancel" title={`Cancel “${followUp.title}”?`} confirmLabel="Cancel follow-up"
          success="Follow-up cancelled." description={<p>It stays on the lead as cancelled.</p>} version={followUp.version}
          describe={crmErrorText} run={(version) => cancel({ id: followUp.id, version })} />
      </div>
      <FormError message={error ? (isStale(error) ? "Someone else changed this follow-up meanwhile. It has been reloaded: try again." : crmErrorText(error)) : null} />
    </div>
  );
}
