import { AlarmClock, CircleUser, SquareCheckBig } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";

import { crmErrorText, isStale } from "./codes";
import { type FollowUp, useCompleteFollowUpMutation, useRescheduleFollowUpMutation } from "./crmApi";
import { inOneHour, tomorrow } from "./snooze";

/**
 * What a person does with a follow-up that is due, from the bell or the pop-up: open its lead, mark it done, or snooze
 * it (an hour, or until tomorrow). Done and Snooze are the existing endpoints (complete and reschedule, on the version
 * shown) and need `crm.manage`; the lead link is for every reader. A refusal is said in words next to the buttons.
 */
export function FollowUpDueActions({ followUp, canManage, onOpen }: {
  followUp: FollowUp; canManage: boolean; onOpen?: () => void;
}) {
  const [complete, completing] = useCompleteFollowUpMutation();
  const [reschedule, rescheduling] = useRescheduleFollowUpMutation();
  const [error, setError] = useState<unknown>(null);
  const busy = completing.isLoading || rescheduling.isLoading;

  async function done() {
    setError(null);
    const result = await complete({ id: followUp.id, version: followUp.version });
    if (result.error) setError(result.error);
    else toast.success("Follow-up done.");
  }

  async function snooze(target: { due_on: string; due_time: string | null }, text: string) {
    setError(null);
    const result = await reschedule({ id: followUp.id, version: followUp.version, ...target });
    if (result.error) setError(result.error);
    else toast.success(text);
  }

  return (
    <div className="space-y-1">
      <div className="flex flex-wrap gap-2">
        <Button asChild variant="outline" size="sm">
          <Link to={`/crm/leads/${encodeURIComponent(followUp.prospect)}`} onClick={onOpen}>
            <CircleUser className="mr-1 h-3.5 w-3.5" aria-hidden="true" />Open lead
          </Link>
        </Button>
        {canManage && (
          <>
            <Button size="sm" disabled={busy} onClick={() => void done()}>
              <SquareCheckBig className="mr-1 h-3.5 w-3.5" aria-hidden="true" />Done
            </Button>
            <Button variant="outline" size="sm" disabled={busy} onClick={() => void snooze(inOneHour(), "Snoozed for an hour.")}>
              <AlarmClock className="mr-1 h-3.5 w-3.5" aria-hidden="true" />Snooze 1 hour
            </Button>
            <Button variant="outline" size="sm" disabled={busy} onClick={() => void snooze(tomorrow(), "Moved to tomorrow.")}>
              Tomorrow
            </Button>
          </>
        )}
      </div>
      <FormError message={error ? (isStale(error) ? "Someone else changed this follow-up meanwhile. It has been reloaded: try again." : crmErrorText(error)) : null} />
    </div>
  );
}
