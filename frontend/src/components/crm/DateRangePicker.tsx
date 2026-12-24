import { format } from "date-fns";
import { Calendar as CalendarIcon } from "lucide-react";
import { useId } from "react";

import { focusCalendarDay, parseDay } from "@/lib/day";
import { cn } from "@/lib/utils";

import { Button } from "../ui/button";
import { Calendar } from "../ui/calendar";
import { Label } from "../ui/label";
import { Popover, PopoverContent, PopoverTrigger } from "../ui/popover";

/**
 * The CRM's DateRangePicker (components/filters/DateRangePicker.tsx), used in its filter drawers for a from/to pair:
 * one outline Button that opens a two-month range calendar. The values stay the API's "YYYY-MM-DD" days.
 */
export function DateRangePicker({ label, from, to, onSelect }: {
  label: string;
  from: string;
  to: string;
  onSelect: (from: string, to: string) => void;
}) {
  const id = useId();
  const range = { from: parseDay(from), to: parseDay(to) };
  return (
    <div className="mb-2 space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Popover>
        <PopoverTrigger asChild>
          <Button id={id} type="button" variant="outline" className={cn("w-full h-8 justify-start text-start font-normal")}>
            <CalendarIcon className="mr-2 h-4 w-4" />
            {range.from || range.to ? (
              range.from && range.to ? (
                <>{format(range.from, "LLL dd, y")} - {format(range.to, "LLL dd, y")}</>
              ) : format((range.from ?? range.to)!, "LLL dd, y")
            ) : <span>Pick a date</span>}
          </Button>
        </PopoverTrigger>
        <PopoverContent className="w-auto p-0" align="start" onOpenAutoFocus={focusCalendarDay}>
          <Calendar
            autoFocus
            mode="range"
            defaultMonth={range.from}
            selected={range.from || range.to ? { from: range.from, to: range.to } : undefined}
            onSelect={(next) => onSelect(next?.from ? format(next.from, "yyyy-MM-dd") : "", next?.to ? format(next.to, "yyyy-MM-dd") : "")}
            numberOfMonths={2}
          />
        </PopoverContent>
      </Popover>
    </div>
  );
}
