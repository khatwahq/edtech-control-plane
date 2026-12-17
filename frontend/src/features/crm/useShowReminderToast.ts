import { useCallback } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import type { ReminderFollowUp } from "@/components/ds/ReminderToast";
import { showReminderToast } from "@/components/ds/showReminderToast";
import { cairoPlusHour } from "@/lib/datetime";

import { crmErrorText } from "./codes";
import { type FollowUp, useCompleteFollowUpMutation, useRescheduleFollowUpMutation } from "./crmApi";

/**
 * Shows the reminder toast for a follow-up, wired to the CRM's own endpoints: Done completes it, Snooze 1 h moves it one
 * hour later (Cairo time), Open lead goes to the prospect. Each write sends the version the toast was shown with; a
 * refusal is said in words and keeps the toast open.
 */
export function useShowReminderToast() {
  const [complete] = useCompleteFollowUpMutation();
  const [reschedule] = useRescheduleFollowUpMutation();
  const navigate = useNavigate();

  return useCallback((followUp: ReminderFollowUp & Pick<FollowUp, "version">) => showReminderToast(followUp, {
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
