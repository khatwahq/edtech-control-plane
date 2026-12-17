import { useEffect, useRef } from "react";

import { REMINDERS_POLL, useGetFollowUpRemindersQuery, useMarkRemindedMutation } from "./followUpsApi";
import { useShowReminderToast } from "./useShowReminderToast";

/**
 * The in-app reminders (docs/design/crm.md §5.2; PR C5), for the sidebar. Polls my reminders once a minute while the
 * panel's tab is in front (RTK Query's `pollingInterval` with `skipPollingIfUnfocused`, as the deployment page polls
 * an unclear end), and returns how many of my follow-ups are due or overdue, for the badge.
 *
 * For each due follow-up of mine that no panel has shown yet, it asks the server to mark it reminded and shows ONE
 * reminder toast (the DS one: Done, Snooze 1 h, Open lead), only when the server answers that this call was the first. So
 * a follow-up is shown once across tabs and devices, and nothing is kept in the browser's storage: the ids already
 * asked about in this tab are kept in memory only, so a re-render or the next poll does not ask twice.
 */
export function useFollowUpReminders(enabled: boolean): number {
  const reminders = useGetFollowUpRemindersQuery(undefined, { skip: !enabled, ...REMINDERS_POLL });
  const [markReminded] = useMarkRemindedMutation();
  const show = useShowReminderToast();
  const asked = useRef(new Set<string>());
  const rows = reminders.currentData?.to_remind;

  useEffect(() => {
    for (const row of rows ?? []) {
      if (asked.current.has(row.id)) continue;
      asked.current.add(row.id);
      void markReminded(row.id).then((result) => {
        if (!result.data?.show) return; // another tab or device showed it, or it is no longer due
        show(row);
      });
    }
  }, [rows, markReminded, show]);

  return enabled ? reminders.currentData?.attention ?? 0 : 0;
}
