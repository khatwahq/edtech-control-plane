import { AlarmClock } from "lucide-react";
import { useEffect } from "react";

import { Button } from "@/components/ui/button";
import { formatDay } from "@/lib/datetime";

import type { FollowUp } from "./crmApi";
import { FollowUpDueActions } from "./FollowUpDueActions";
import { shortTime } from "./format";
import { useTitleFlash, type Reminders } from "./useFollowUpReminders";

/** One row of the pop-up. Its effect runs once it is on screen: only then is the follow-up reported as shown. */
function DueRow({ row, canManage, displayed, dismiss }: {
  row: FollowUp; canManage: boolean; displayed: (id: string) => void; dismiss: (id: string) => void;
}) {
  useEffect(() => { displayed(row.id); }, [row.id, displayed]);
  return (
    <li className="space-y-2 rounded-lg border bg-white p-3">
      <p className="break-words font-medium text-gray-900">{row.title}</p>
      <p className="text-sm text-gray-600">
        {row.prospect_name} · {formatDay(row.due_on)}{row.due_time ? `, ${shortTime(row.due_time)}` : ""}
      </p>
      <FollowUpDueActions followUp={row} canManage={canManage} onOpen={() => dismiss(row.id)} />
      <Button type="button" variant="ghost" size="sm" onClick={() => dismiss(row.id)}>Dismiss</Button>
    </li>
  );
}

/**
 * The on-screen pop-up for follow-ups that have just become due (PR C-B): ALL of them in one list, until each is
 * dismissed, done or snoozed. It has no backdrop and does not trap focus, so the person keeps working; the document
 * title flashes while it is open. Not a toast: it must not time out.
 */
export function DueFollowUpsPopup({ reminders, canManage }: { reminders: Reminders; canManage: boolean }) {
  const { popup, displayed, dismiss, dismissAll } = reminders;
  useTitleFlash(popup.length);
  if (!popup.length) return null;
  return (
    <section role="alertdialog" aria-modal="false" aria-labelledby="due-popup-title"
      className="fixed bottom-4 right-4 z-[60] w-[min(26rem,calc(100vw-2rem))] space-y-3 rounded-xl border border-amber-300 bg-amber-50 p-4 shadow-xl">
      <div className="flex items-center gap-2">
        <AlarmClock className="h-5 w-5 text-amber-700" aria-hidden="true" />
        <h2 id="due-popup-title" className="font-semibold text-gray-900">
          {popup.length === 1 ? "A follow-up is due" : `${popup.length} follow-ups are due`}
        </h2>
      </div>
      <ul aria-label="Follow-ups that just became due" className="max-h-[60vh] space-y-3 overflow-y-auto">
        {popup.map((row) => <DueRow key={row.id} row={row} canManage={canManage} displayed={displayed} dismiss={dismiss} />)}
      </ul>
      <Button type="button" variant="outline" size="sm" onClick={dismissAll}>OK, got it</Button>
    </section>
  );
}
