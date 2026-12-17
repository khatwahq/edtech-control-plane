import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { FollowUp } from "./crmApi";
import { mayPlay, playDueTone, watchForInteraction } from "./dueSound";
import { REMINDERS_POLL, useGetFollowUpRemindersQuery, useMarkRemindedMutation } from "./followUpsApi";

/**
 * The in-app reminders (docs/design/crm.md §5.2; PR C5, reworked in PR C-B), for the header. Polls my reminders once a
 * minute while the panel's tab is in front (RTK Query's `pollingInterval` with `skipPollingIfUnfocused`; no websocket).
 *
 * - `attention` and `items`: my due and overdue follow-ups, for the bell and the sidebar's badge.
 * - `popup`: EVERY due follow-up no panel has shown yet (Deal CRM showed only the first of a poll). The ones queued stay
 *   until the person closes, completes or snoozes them (or they stop being due elsewhere), so the next poll never makes
 *   them vanish. The pop-up calls `displayed(id)` for each row once it is on screen, and only then is the follow-up
 *   marked reminded on the server (so one never shown is shown again by the next tab or poll).
 * - the tone plays ONCE for each batch of new items (never looping), only after the person has touched the page, and
 *   only while their own switch (`play_sound`) is on.
 *
 * Nothing is kept in the browser's storage: the ids already queued or marked in this tab are in memory only.
 */
export interface Reminders {
  attention: number;
  items: FollowUp[];
  popup: FollowUp[];
  playSound: boolean | undefined;
  displayed: (id: string) => void;
  dismiss: (id: string) => void;
  dismissAll: () => void;
}

export function useFollowUpReminders(enabled: boolean): Reminders {
  const reminders = useGetFollowUpRemindersQuery(undefined, { skip: !enabled, ...REMINDERS_POLL });
  const [markReminded] = useMarkRemindedMutation();
  const data = reminders.currentData;
  const [queue, setQueue] = useState<FollowUp[]>([]);
  const queued = useRef(new Set<string>());
  const marked = useRef(new Set<string>());
  const switchOn = useRef<boolean | undefined>(undefined);
  switchOn.current = data?.play_sound;

  useEffect(() => { watchForInteraction(); }, []);

  useEffect(() => {
    const fresh = (data?.to_remind ?? []).filter((row) => !queued.current.has(row.id));
    if (!fresh.length) return;
    for (const row of fresh) queued.current.add(row.id);
    setQueue((current) => [...current, ...fresh]);
    if (mayPlay(switchOn.current)) playDueTone();
  }, [data]);

  const items = useMemo(() => data?.items ?? [], [data]);
  const popup = useMemo(() => {
    if (!data) return queue;
    const latest = new Map([...data.to_remind, ...data.items].map((row) => [row.id, row]));
    // one that is no longer due (done, snoozed or rescheduled, here or elsewhere) leaves; the rest show their newest version
    return queue.flatMap((row) => { const now = latest.get(row.id); return now ? [now] : []; });
  }, [queue, data]);

  const displayed = useCallback((id: string) => {
    if (marked.current.has(id)) return;
    marked.current.add(id);
    void markReminded(id); // the answer does not matter: it was shown, and the server records that it was
  }, [markReminded]);
  const dismiss = useCallback((id: string) => setQueue((current) => current.filter((row) => row.id !== id)), []);
  const dismissAll = useCallback(() => setQueue([]), []);

  return {
    attention: enabled ? data?.attention ?? 0 : 0, items: enabled ? items : [], popup: enabled ? popup : [],
    playSound: data?.play_sound, displayed, dismiss, dismissAll,
  };
}

/** While `count` follow-ups wait unacknowledged, the document title flashes ("(2) Follow-up due" and the page's own
 * title); with reduced motion it only carries the count, without flashing. The title is put back afterwards. */
export function useTitleFlash(count: number) {
  useEffect(() => {
    if (!count) return;
    const original = document.title;
    const alert = `(${count}) Follow-up due`;
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      document.title = `(${count}) ${original}`;
      return () => { document.title = original; };
    }
    let on = true;
    document.title = alert;
    const timer = window.setInterval(() => { on = !on; document.title = on ? alert : original; }, 1000);
    return () => { window.clearInterval(timer); document.title = original; };
  }, [count]);
}
