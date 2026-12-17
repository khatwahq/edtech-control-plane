import { useEffect } from "react";
import { Link } from "react-router";

import { ReminderToastCard } from "@/components/ds/ReminderToast";
import { Button } from "@/components/ui/button";
import { FOLLOW_UPS_PATH } from "@/components/layout/navigation";
import { useT } from "@/i18n";

import type { FollowUp } from "./crmApi";
import { useTitleFlash, type Reminders } from "./useFollowUpReminders";
import { useReminderHandlers } from "./useShowReminderToast";

/** How many reminder cards stand on the screen at once; the rest wait behind "and N more due", never dropped. */
export const POPUP_SHOWN = 4;

/** One card of the pop-up. Its effect runs once it is on screen: only then is the follow-up reported as shown. */
function DueCard({ row, displayed, dismiss }: { row: FollowUp; displayed: (id: string) => void; dismiss: (id: string) => void }) {
  const handlersFor = useReminderHandlers();
  useEffect(() => { displayed(row.id); }, [row.id, displayed]);
  return <ReminderToastCard followUp={row} handlers={handlersFor(row)} dismiss={() => dismiss(row.id)} />;
}

/**
 * The on-screen pop-up for follow-ups that have just become due (PR C-B): the DS reminder card (Done, Snooze 1 h, Open
 * lead) for each one, up to POPUP_SHOWN, until each is closed, done or snoozed. More than that: "and N more due" with a link
 * to My follow-ups, so no row is dropped. No backdrop, no focus trap, no timeout; the document title flashes while it is
 * open.
 */
export function DueFollowUpsPopup({ reminders }: { reminders: Reminders }) {
  const { t, tc } = useT();
  const { popup, displayed, dismiss, dismissAll } = reminders;
  useTitleFlash(popup.length, t("reminder.titleFlash"));
  if (!popup.length) return null;
  const shown = popup.slice(0, POPUP_SHOWN);
  const waiting = popup.length - shown.length;
  return (
    <section aria-label={t("reminder.popup.label")} className="fixed bottom-4 end-4 z-[60] flex w-[340px] max-w-[calc(100vw-2rem)] flex-col items-stretch gap-2">
      {shown.map((row) => <DueCard key={row.id} row={row} displayed={displayed} dismiss={dismiss} />)}
      {popup.length > 1 ? (
        <div className="flex items-center justify-between gap-2 rounded-xl border border-line-panel bg-surface px-3 py-2 text-meta text-t2 shadow-float">
          {waiting > 0 ? (
            <Link to={FOLLOW_UPS_PATH} className="underline underline-offset-2">{tc("reminder.popup.more", waiting)}</Link>
          ) : <span />}
          <Button type="button" variant="ghost" size="sm" onClick={dismissAll}>{t("reminder.popup.dismissAll")}</Button>
        </div>
      ) : null}
    </section>
  );
}
