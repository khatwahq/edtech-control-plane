import { useState } from "react";

import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";

import { Iso } from "./Iso";
import { ToastCard } from "./Toast";

/** What the toast needs to know about a follow-up. */
export interface ReminderFollowUp {
  id: string;
  prospect: string;
  prospect_name: string;
  title: string;
  /** "HH:MM" or "HH:MM:SS"; null for a follow-up that has a day only. */
  due_time: string | null;
}

/**
 * What the three buttons do. The caller wires them (the shell's reminder hook does, with the CRM's own endpoints), so the
 * toast needs neither the store nor the router: it lives in the Toaster, outside both. A handler that returns `false`
 * (the write was refused) keeps the toast open.
 */
export interface ReminderHandlers {
  onDone: () => Promise<boolean | void> | boolean | void;
  onSnooze: () => Promise<boolean | void> | boolean | void;
  onOpen: () => void;
}

/**
 * The reminder toast (spec "Toast (reminders)"): an eyebrow with a dot and "DUE NOW 11:16", the title, the lead's name,
 * then Done (primary), Snooze 1 h and Open lead. 340 px, bottom corner, never a big panel over the page.
 */
export function ReminderToastCard({ followUp, handlers, dismiss }: { followUp: ReminderFollowUp; handlers: ReminderHandlers; dismiss: () => void }) {
  const { t } = useT();
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<boolean | void> | boolean | void) {
    setBusy(true);
    try {
      if ((await action()) !== false) dismiss();
    } finally {
      setBusy(false);
    }
  }

  return (
    <ToastCard
      status="danger"
      eyebrow={t(followUp.due_time ? "reminder.dueNow" : "reminder.dueToday")}
      time={followUp.due_time ? followUp.due_time.slice(0, 5) : undefined}
      title={<Iso>{followUp.title}</Iso>}
      meta={<Iso>{followUp.prospect_name}</Iso>}
      actions={(
        <>
          <Button disabled={busy} onClick={() => void run(handlers.onDone)}>{t("reminder.done")}</Button>
          <Button variant="secondary" disabled={busy} onClick={() => void run(handlers.onSnooze)}>{t("reminder.snooze")}</Button>
          <Button variant="secondary" disabled={busy} onClick={() => { handlers.onOpen(); dismiss(); }}>{t("reminder.open")}</Button>
        </>
      )}
    />
  );
}
