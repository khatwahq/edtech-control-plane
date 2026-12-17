import { Bell } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import { Num } from "@/components/ds/Num";
import { FOLLOW_UPS_PATH } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Switch } from "@/components/ui/switch";
import { useT } from "@/i18n";
import { formatDay } from "@/lib/datetime";

import { FollowUpDueActions } from "./FollowUpDueActions";
import { shortTime } from "./format";
import { useSetCrmPreferencesMutation } from "./followUpsApi";
import { FollowUpStatusPill } from "./look";
import type { Reminders } from "./useFollowUpReminders";

/** The sound switch ("Play a sound for due follow-ups"), stored on the server for this person. */
export function SoundSwitch({ checked, id }: { checked: boolean | undefined; id: string }) {
  const { t } = useT();
  const [save, state] = useSetCrmPreferencesMutation();
  return (
    <div className="flex items-center justify-between gap-3">
      <label htmlFor={id} className="text-meta text-t2">{t("reminder.sound")}</label>
      <Switch id={id} checked={checked ?? true} disabled={checked === undefined || state.isLoading}
        onCheckedChange={(next) => void save({ play_sound: next }).then((result) => { if (result.error) toast.error(t("reminder.soundError")); })} />
    </div>
  );
}

/**
 * The bell (PR C-B), in the sidebar's top row: the count of my due and overdue follow-ups, and a list of the earliest to
 * open, finish or snooze without leaving the page. More are due than the list holds ("and N more due"): the line links to
 * My follow-ups, so no due follow-up is left out unsaid. The list is the poll's, so it needs no request of its own.
 */
export function ReminderBell({ reminders, canManage }: { reminders: Reminders; canManage: boolean }) {
  const { t, tc } = useT();
  const [open, setOpen] = useState(false);
  const { attention, items } = reminders;
  const hidden = Math.max(attention - items.length, 0);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button type="button" variant="ghost" size="icon" className="relative size-7 shrink-0 text-t3 hover:bg-nav-active/60 hover:text-t1"
          aria-label={attention ? t("reminder.bell.count", { due: tc("nav.followUpsDue", attention) }) : t("reminder.bell.none")}>
          <Bell aria-hidden="true" className="size-[15px]" strokeWidth={1.75} />
          {attention > 0 && (
            <span aria-hidden="true" className="absolute -end-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-danger px-1 text-[10px] font-semibold leading-none text-white">
              <Num plain>{attention > 99 ? "99+" : attention}</Num>
            </span>
          )}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-[min(24rem,calc(100vw-1.5rem))] space-y-3 p-3" aria-label={t("reminder.listLabel")}>
        <h2 className="text-row font-medium text-t1">{t("reminder.bell.title")}</h2>
        {items.length ? (
          <ul aria-label={t("reminder.listLabel")} className="max-h-96 space-y-2.5 overflow-y-auto">
            {items.map((row) => (
              <li key={row.id} className="space-y-2 rounded-lg border border-line bg-surface p-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="break-words text-row font-medium text-t1">{row.title}</p>
                    <p className="text-meta text-t2">{row.prospect_name}</p>
                    <p className="text-meta text-t3"><Num>{formatDay(row.due_on)}{row.due_time ? `, ${shortTime(row.due_time)}` : ""}</Num></p>
                  </div>
                  <FollowUpStatusPill status={row.status} />
                </div>
                <FollowUpDueActions followUp={row} canManage={canManage} onOpen={() => setOpen(false)} />
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-meta text-t2">{t("reminder.bell.empty")}</p>
        )}
        {hidden > 0 ? (
          <p className="text-meta text-t2">
            <Link to={FOLLOW_UPS_PATH} onClick={() => setOpen(false)} className="underline underline-offset-2">{tc("reminder.bell.more", hidden)}</Link>
          </p>
        ) : null}
        <div className="space-y-3 border-t border-line pt-3">
          <SoundSwitch checked={reminders.playSound} id="bell-sound" />
          <Link to={FOLLOW_UPS_PATH} onClick={() => setOpen(false)} className="block text-meta font-medium text-t1 underline underline-offset-2">{t("reminder.seeAll")}</Link>
        </div>
      </PopoverContent>
    </Popover>
  );
}
