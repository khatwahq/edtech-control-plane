import { useEffect, useRef } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import { shortTime } from "./format";
import { REMINDERS_POLL, useGetFollowUpRemindersQuery, useMarkRemindedMutation } from "./followUpsApi";

/**
 * The in-app reminders (docs/design/crm.md §5.2; PR C5), for the sidebar. Polls my reminders once a minute while the
 * panel's tab is in front (RTK Query's `pollingInterval` with `skipPollingIfUnfocused`, as the deployment page polls
 * an unclear end), and returns how many of my follow-ups are due or overdue, for the badge.
 *
 * For each due follow-up of mine that no panel has shown yet, it asks the server to mark it reminded and shows ONE
 * toast, with its title and a link to its prospect, only when the server answers that this call was the first. So
 * a follow-up is shown once across tabs and devices, and nothing is kept in the browser's storage: the ids already
 * asked about in this tab are kept in memory only, so a re-render or the next poll does not ask twice.
 */
export function useFollowUpReminders(enabled: boolean): number {
  const reminders = useGetFollowUpRemindersQuery(undefined, { skip: !enabled, ...REMINDERS_POLL });
  const [markReminded] = useMarkRemindedMutation();
  const navigate = useNavigate();
  const asked = useRef(new Set<string>());
  const rows = reminders.currentData?.to_remind;

  useEffect(() => {
    for (const row of rows ?? []) {
      if (asked.current.has(row.id)) continue;
      asked.current.add(row.id);
      void markReminded(row.id).then((result) => {
        if (!result.data?.show) return; // another tab or device showed it, or it is no longer due
        const path = `/crm/leads/${encodeURIComponent(row.prospect)}`;
        toast(`Follow-up due: ${row.title}`, {
          id: `crm-follow-up-due-${row.id}`,
          duration: Infinity, // a reminder stays until it is closed
          description: (
            <span>
              {row.due_time ? `At ${shortTime(row.due_time)}. ` : "Today. "}
              <a href={path} className="font-medium text-primary underline"
                onClick={(event) => { event.preventDefault(); toast.dismiss(`crm-follow-up-due-${row.id}`); void navigate(path); }}>
                Open {row.prospect_name}
              </a>
            </span>
          ),
        });
      });
    }
  }, [rows, markReminded, navigate]);

  return enabled ? reminders.currentData?.attention ?? 0 : 0;
}
