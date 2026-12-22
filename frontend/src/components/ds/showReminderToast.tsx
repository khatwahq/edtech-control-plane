import { toast } from "sonner";

import { ReminderToastCard, type ReminderFollowUp, type ReminderHandlers } from "./ReminderToast";

/** The toast's id for a follow-up: showing it again replaces it instead of stacking a second one. */
export const reminderToastId = (followUpId: string) => `reminder-${followUpId}`;

/** Shows the reminder toast for a follow-up, until it is closed (a reminder stays until someone acts on it). */
export function showReminderToast(followUp: ReminderFollowUp, handlers: ReminderHandlers) {
  const id = reminderToastId(followUp.id);
  return toast.custom((toastId) => <ReminderToastCard followUp={followUp} handlers={handlers} dismiss={() => toast.dismiss(toastId)} />, { id, duration: Infinity });
}
