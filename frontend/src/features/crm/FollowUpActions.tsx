import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useT } from "@/i18n";
import { formatDayIn, formatDayTimeIn } from "@/lib/datetime";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";
import { fieldErrors } from "@/lib/api/errorMessages";

import { closedMeanwhile, followUpErrorText } from "./codes";
import { type FollowUp, useRescheduleFollowUpMutation } from "./crmApi";
import { shortTime } from "./format";

/** Reschedule a follow-up: a new day and an optional time (Cairo), on the version shown. */
export function RescheduleDialog({ followUp, quiet }: { followUp: Pick<FollowUp, "id" | "version" | "title" | "due_on" | "due_time">; /** Without a frame, beside buttons that have one. */ quiet?: boolean }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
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
    if (result.error) {
      // a closed row leaves the list and takes this dialog with it, so the reason is also said outside both
      if (closedMeanwhile(result.error)) toast.error(tx("This follow-up is already done or cancelled."));
      setError(result.error);
      return;
    }
    setOpen(false);
    toast.success(tx("Follow-up moved."));
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { setError(null); setDay(followUp.due_on); setTime(shortTime(followUp.due_time)); setOpen(next); }}>
      <DialogTrigger asChild><Button variant={quiet ? "ghost" : "secondary"} size={quiet ? "compact" : "sm"} className={quiet ? "h-7 px-3 max-sm:px-2" : undefined}>{tx("Snooze")}</Button></DialogTrigger>
      {open && (
        <DialogContent size="form">
          <DialogHeader><DialogTitle>{fill("Snooze “{title}”", { title: followUp.title })}</DialogTitle></DialogHeader>
          <DialogDescription>{fill("Now due {day}.", { day: `${formatDayIn(followUp.due_on, language)}${followUp.due_time ? `${language === "ar" ? "،" : ","} ${formatDayTimeIn(followUp.due_time, language)}` : ""}` })}</DialogDescription>
          <form className="grid gap-4" onSubmit={submit}>
            <Field label={tx("Due day · control")}><DatePicker value={day} onChange={setDay} /></Field>
            <FormError message={fields.due_on?.map(tx).join(" ")} />
            <Field label={tx("Due time")} hint={tx("Optional, Cairo time.")}><Input type="time" value={time} onChange={(event) => setTime(event.target.value)} /></Field>
            <FormError message={fields.due_time?.map(tx).join(" ")} />
            <FormError message={error && !Object.keys(fields).length ? tx(followUpErrorText(error)) : null} />
            <DialogFooter><Button type="submit" disabled={state.isLoading || !day}>{tx("Snooze")}</Button></DialogFooter>
          </form>
        </DialogContent>
      )}
    </Dialog>
  );
}
