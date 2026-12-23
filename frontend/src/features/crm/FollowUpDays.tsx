import { Calendar } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDayShort, formatWeekday } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import type { StripDay } from "./followUpsApi";

/**
 * The next 7 days with their counts of open follow-ups (the Deal CRM's components/todos/DaysList.tsx, "Week
 * overview"): today first, marked "Today"; the chosen day filled in the primary colour. Choosing a day lists the
 * follow-ups due that day; choosing it again, or a pill, goes back to the pills.
 */
export function FollowUpDays({ days, selected, onSelect }: {
  days: StripDay[] | undefined;
  selected: string;
  onSelect: (day: string) => void;
}) {
  return (
    <div className="sticky top-[70px]">
      <div className="bg-surface/80 backdrop-blur-lg rounded-2xl shadow-lg border border-gray-200">
        <div className="p-4 border-b border-gray-100">
          <div className="flex items-center gap-2 text-primary-text">
            <Calendar className="w-5 h-5" aria-hidden="true" />
            <h2 id="crm-follow-up-days" className="font-semibold">Next 7 days</h2>
          </div>
        </div>
        <ul aria-labelledby="crm-follow-up-days" className="p-2">
          {!days && [0, 1, 2].map((key) => <li key={key} className="p-2"><Skeleton className="h-12 w-full rounded-xl" /></li>)}
          {days?.map((day) => {
            const chosen = selected === day.date;
            const taskCount = day.count;
            return (
              <li key={day.date} className="relative">
                <Button
                  type="button"
                  variant="ghost"
                  aria-pressed={chosen}
                  aria-label={`${formatWeekday(day.date)} ${formatDayShort(day.date)}${day.today ? " (today)" : ""}: ${taskCount} open follow-up${taskCount === 1 ? "" : "s"}`}
                  className={cn(
                    "h-auto w-full justify-start flex items-center gap-3 p-3 text-sm font-normal transition-all duration-200 rounded-xl",
                    "hover:bg-gray-50",
                    "focus:outline-none focus:ring-2 focus:ring-primary/20",
                    chosen && ["bg-primary-strong text-primary-foreground hover:bg-primary-strong/90", "shadow-lg shadow-primary/20", "scale-[1.02]"],
                    day.today && !chosen && "bg-green-50",
                  )}
                  onClick={() => onSelect(chosen ? "" : day.date)}
                >
                  <span className={cn(
                    "w-8 h-8 flex items-center justify-center rounded-full text-sm font-bold transition-colors",
                    chosen ? "bg-white/20 text-white" : taskCount > 0 ? "bg-primary/10 text-primary-text" : "bg-gray-100 text-gray-600",
                  )}>
                    {taskCount}
                  </span>
                  <div className="flex flex-col items-start">
                    <span className={cn("font-medium", chosen ? "text-white" : "text-gray-700")}>{formatWeekday(day.date)}</span>
                    <span className={cn("text-xs", chosen ? "text-white/80" : "text-gray-500")}>{formatDayShort(day.date)}</span>
                  </div>
                  {day.today && !chosen && (
                    <span className="absolute right-3 text-xs font-medium text-green-600 bg-green-100 px-2 py-1 rounded-full">Today</span>
                  )}
                  {taskCount > 0 && !day.today && !chosen && (
                    <span className="absolute right-3 text-xs font-medium text-primary-text bg-primary/10 px-2 py-1 rounded-full">
                      {taskCount} {taskCount === 1 ? "follow-up" : "follow-ups"}
                    </span>
                  )}
                </Button>
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}
