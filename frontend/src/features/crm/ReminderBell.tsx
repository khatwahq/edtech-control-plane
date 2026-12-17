import { Bell } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Switch } from "@/components/ui/switch";
import { formatDay } from "@/lib/datetime";

import { FOLLOW_UPS_PATH } from "@/components/layout/navigation";
import { FollowUpDueActions } from "./FollowUpDueActions";
import { shortTime } from "./format";
import { FollowUpStatusPill } from "./look";
import type { Reminders } from "./useFollowUpReminders";
import { useSetCrmPreferencesMutation } from "./followUpsApi";

/** The sound switch ("Play a sound for due follow-ups"), stored on the server for this person. */
export function SoundSwitch({ checked, id }: { checked: boolean | undefined; id: string }) {
  const [save, state] = useSetCrmPreferencesMutation();
  return (
    <div className="flex items-center justify-between gap-3">
      <label htmlFor={id} className="text-sm text-gray-800">Play a sound for due follow-ups</label>
      <Switch id={id} checked={checked ?? true} disabled={checked === undefined || state.isLoading}
        onCheckedChange={(next) => void save({ play_sound: next }).then((result) => { if (result.error) toast.error("Could not save the sound setting. Try again."); })} />
    </div>
  );
}

/**
 * The header's bell (PR C-B): the count of my due and overdue follow-ups, and a list of them to open, finish or snooze
 * without leaving the page. The list is the poll's, so it needs no request of its own.
 */
export function ReminderBell({ reminders, canManage }: { reminders: Reminders; canManage: boolean }) {
  const [open, setOpen] = useState(false);
  const { attention, items } = reminders;
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button type="button" variant="ghost" className="relative h-auto rounded-lg p-2 hover:bg-gray-100"
          aria-label={attention ? `Follow-ups: ${attention} due or overdue` : "Follow-ups: none due"}>
          <Bell aria-hidden="true" className="h-5 w-5 text-gray-500" />
          {attention > 0 && (
            <span aria-hidden="true" className="absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-red-600 px-1 text-[10px] font-semibold leading-none text-white">
              {attention > 99 ? "99+" : attention}
            </span>
          )}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[min(24rem,calc(100vw-1.5rem))] space-y-3 p-3" aria-label="Due follow-ups">
        <h2 className="font-medium text-gray-900">Follow-ups due</h2>
        {items.length ? (
          <ul aria-label="Due follow-ups" className="max-h-96 space-y-3 overflow-y-auto">
            {items.map((row) => (
              <li key={row.id} className="space-y-2 rounded-lg border bg-white p-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="break-words font-medium text-gray-900">{row.title}</p>
                    <p className="text-sm text-gray-600">{row.prospect_name}</p>
                    <p className="text-xs text-gray-500">{formatDay(row.due_on)}{row.due_time ? `, ${shortTime(row.due_time)}` : ""}</p>
                  </div>
                  <FollowUpStatusPill status={row.status} />
                </div>
                <FollowUpDueActions followUp={row} canManage={canManage} onOpen={() => setOpen(false)} />
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-gray-600">Nothing is due. You are up to date.</p>
        )}
        <div className="space-y-3 border-t pt-3">
          <SoundSwitch checked={reminders.playSound} id="bell-sound" />
          <Link to={FOLLOW_UPS_PATH} onClick={() => setOpen(false)} className="block text-sm font-medium text-primary underline">See all my follow-ups</Link>
        </div>
      </PopoverContent>
    </Popover>
  );
}
