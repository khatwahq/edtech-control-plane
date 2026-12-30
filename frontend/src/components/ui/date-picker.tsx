import { format } from "date-fns";
import { Calendar as CalendarIcon } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Calendar } from "@/components/ui/calendar";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useT } from "@/i18n";
import { formatDayIn } from "@/lib/datetime";
import { focusCalendarDay, parseDay } from "@/lib/day";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

/**
 * The panel's date field (32 px, as every other field): it opens the calendar in a popover. The
 * value stays the API's "YYYY-MM-DD" day; choosing the selected day again clears it.
 */
export function DatePicker({ value, onChange, placeholder, display, id, className, "aria-label": label, "aria-describedby": describedBy }: {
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
  const { language } = useT();
  const tx = useBoardText();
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
            "flex h-8 w-full rounded-md border border-line-panel bg-surface px-2.5 text-[13.5px] ar:text-[14px] text-t1 transition-colors items-center justify-start gap-2 font-normal hover:bg-surface focus-visible:border-primary focus-visible:shadow-field-focus focus-visible:outline-none aria-invalid:border-bad focus-visible:ring-0 focus-visible:ring-offset-0",
            !date && "text-t3",
            className,
          )}
        >
          <span className="min-w-0 truncate">{date ? (display ? display(value) : formatDayIn(value, language)) : placeholder ?? tx("Pick a date")}</span>
          <CalendarIcon aria-hidden="true" strokeWidth={1.75} className="ms-auto size-3.5 shrink-0 text-t3" />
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
