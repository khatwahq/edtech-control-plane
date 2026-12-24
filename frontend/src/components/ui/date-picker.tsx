import { format } from "date-fns";
import { Calendar as CalendarIcon } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Calendar } from "@/components/ui/calendar";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { focusCalendarDay, parseDay } from "@/lib/day";
import { cn } from "@/lib/utils";

/**
 * The CRM's date picker (components/ui/date-picker.tsx): an outline Button that opens the calendar in a popover. The
 * value stays the API's "YYYY-MM-DD" day; choosing the selected day again clears it, as in the CRM.
 */
export function DatePicker({ value, onChange, placeholder = "Pick a date", display, id, className, "aria-label": label, "aria-describedby": describedBy }: {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  /** How the chosen day reads on the button (default "PPP", English); pages in Arabic pass lib/datetime's. */
  display?: (day: string) => string;
  id?: string;
  className?: string;
  "aria-label"?: string;
  "aria-describedby"?: string;
}) {
  const [open, setOpen] = useState(false);
  const date = parseDay(value);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          id={id}
          type="button"
          variant="outline"
          aria-label={label}
          aria-describedby={describedBy}
          data-empty={!date}
          className={cn(
            "flex h-12 w-full items-center justify-start rounded-[8px] border border-input bg-white px-3 text-sm shadow-sm transition-colors placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary disabled:cursor-not-allowed disabled:opacity-50",
            !date && "text-muted-foreground",
            className,
          )}
        >
          <CalendarIcon className="me-2 h-4 w-4" />
          {date ? (display ? display(value) : format(date, "PPP")) : <span>{placeholder}</span>}
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-auto p-0" onOpenAutoFocus={focusCalendarDay}>
        <Calendar
          mode="single"
          selected={date}
          defaultMonth={date}
          onSelect={(next) => {
            onChange(next ? format(next, "yyyy-MM-dd") : "");
            setOpen(false);
          }}
          autoFocus
        />
      </PopoverContent>
    </Popover>
  );
}
