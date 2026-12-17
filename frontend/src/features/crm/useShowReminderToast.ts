import { useCallback } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import type { ReminderFollowUp, ReminderHandlers } from "@/components/ds/ReminderToast";
import { showReminderToast } from "@/components/ds/showReminderToast";
import { cairoPlusHour } from "@/lib/datetime";

import { crmErrorText } from "./codes";
import { type FollowUp, useCompleteFollowUpMutation, useRescheduleFollowUpMutation } from "./crmApi";

type Due = ReminderFollowUp & Pick<FollowUp, "version">;

/**
 * What the DS reminder toast's three buttons do, wired to the CRM's own endpoints: Done completes the follow-up, Snooze 1 h
 * moves it one hour later (Cairo time), Open lead goes to the prospect. Each write sends the version the toast was shown
 * with; a refusal is said in words and keeps the toast open. The one wiring both the toast and the pop-up use.
 */
export function useReminderHandlers() {
  const [complete] = useCompleteFollowUpMutation();
  const [reschedule] = useRescheduleFollowUpMutation();
  const navigate = useNavigate();

  return useCallback((followUp: Due): ReminderHandlers => ({
    onDone: async () => {
      const result = await complete({ id: followUp.id, version: followUp.version });
      if (result.error) { toast.error(crmErrorText(result.error)); return false; }
      return true;
    },
    onSnooze: async () => {
      const result = await reschedule({ id: followUp.id, version: followUp.version, ...cairoPlusHour() });
      if (result.error) { toast.error(crmErrorText(result.error)); return false; }
      return true;
    },
    onOpen: () => void navigate(`/crm/leads/${encodeURIComponent(followUp.prospect)}`),
  }), [complete, reschedule, navigate]);
}

/** Shows the DS reminder toast for a follow-up (sonner, until it is closed). */
export function useShowReminderToast() {
  const handlersFor = useReminderHandlers();
  return useCallback((followUp: Due) => showReminderToast(followUp, handlersFor(followUp)), [handlersFor]);
}
