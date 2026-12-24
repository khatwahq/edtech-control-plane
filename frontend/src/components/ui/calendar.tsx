import * as React from "react";
import { arEG } from "date-fns/locale/ar-EG";
import { ChevronLeftIcon, ChevronRightIcon } from "@radix-ui/react-icons";
import { type ChevronProps, type DayButtonProps, DayPicker, type DropdownProps } from "react-day-picker";

import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";
import { formatWeekdayNarrowAr } from "@/lib/datetime";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { cn } from "@/lib/utils";

/**
 * The CRM's calendar (components/ui/calendar.tsx), on react-day-picker 9: the CRM's 8.10.1 does not accept React 19.
 * The class names are the CRM's, moved to version 9's slots (v8 "cell" is v9 "day", v8 "day" is v9 "day_button").
 * Every control is the shadcn Button or Select, as in the CRM; no native select or button.
 */
export type CalendarProps = React.ComponentProps<typeof DayPicker>;

function CalendarDropdown({ options, value, onChange, "aria-label": label }: DropdownProps) {
  const selected = options?.find((option) => option.value === value);
  return (
    <Select value={value?.toString()}
      onValueChange={(next) => onChange?.({ target: { value: next } } as React.ChangeEvent<HTMLSelectElement>)}>
      <SelectTrigger aria-label={label}
        className="pr-1.5 focus:ring-0 h-8 w-fit shadow-none border-none hover:bg-accent focus:bg-accent text-sm font-medium mx-1">
        <SelectValue>{selected?.label}</SelectValue>
      </SelectTrigger>
      <SelectContent position="popper">
        {options?.map((option) => (
          <SelectItem key={option.value} value={option.value.toString()} disabled={option.disabled}>{option.label}</SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

function CalendarDayButton({ day, modifiers, className, ...props }: DayButtonProps) {
  // As react-day-picker's own DayButton: the focused day takes focus (on open, and when moving with the arrow keys).
  const ref = React.useRef<HTMLButtonElement>(null);
  React.useEffect(() => {
    if (modifiers.focused) ref.current?.focus();
  }, [modifiers.focused]);
  return (
    <Button ref={ref} type="button" variant="ghost" data-day={day.isoDate} className={cn(
      "h-8 w-8 p-0 font-normal aria-selected:opacity-100",
      modifiers.range_middle && "bg-accent text-accent-foreground hover:bg-accent",
      modifiers.selected && !modifiers.range_middle && "bg-primary-strong text-primary-foreground hover:bg-primary-strong hover:text-primary-foreground focus:bg-primary-strong focus:text-primary-foreground",
      modifiers.today && !modifiers.selected && "bg-accent text-accent-foreground",
      modifiers.outside && "text-muted-foreground",
      modifiers.disabled && "text-muted-foreground opacity-50",
      className,
    )} {...props} />
  );
}

function NavButton({ className, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return <Button type="button" variant="outline" className={cn("h-7 w-7 bg-transparent p-0 opacity-50 hover:opacity-100", className)} {...props} />;
}

function Chevron({ orientation }: ChevronProps) {
  return orientation === "left" ? <ChevronLeftIcon className="h-4 w-4 rtl:rotate-180" /> : <ChevronRightIcon className="h-4 w-4 rtl:rotate-180" />;
}

function Calendar({ className, classNames, showOutsideDays = true, ...props }: CalendarProps) {
  const { language, dir } = useT();
  return (
    <DayPicker
      locale={language === "ar" ? arEG : undefined}
      dir={dir}
      numerals="latn"
      formatters={language === "ar" ? { formatWeekdayName: formatWeekdayNarrowAr } : undefined}
      showOutsideDays={showOutsideDays}
      captionLayout="dropdown"
      startMonth={new Date(1960, 0)}
      endMonth={new Date(2050, 11)}
      className={cn("p-3 relative", className)}
      classNames={{
        months: "flex flex-col sm:flex-row space-y-4 sm:space-x-4 sm:space-y-0",
        month: "space-y-4",
        month_caption: "flex justify-center pt-1 relative items-center",
        caption_label: "text-sm font-medium",
        dropdowns: "flex justify-center gap-1 dropdowns",
        nav: "space-x-1 flex items-center absolute left-4 right-4 top-[18px] justify-between z-10 pointer-events-none [&>*]:pointer-events-auto",
        button_previous: "",
        button_next: "",
        month_grid: "w-full border-collapse space-y-1",
        weekdays: "flex",
        weekday: "text-muted-foreground rounded-md w-8 font-normal text-[0.8rem]",
        week: "flex w-full mt-2",
        day: "relative p-0 text-center text-sm focus-within:relative focus-within:z-20 [&:has([aria-selected])]:bg-accent [&:has([aria-selected])]:rounded-md",
        outside: "day-outside",
        hidden: "invisible",
        ...classNames,
      }}
      components={{
        Dropdown: CalendarDropdown,
        DayButton: CalendarDayButton,
        PreviousMonthButton: NavButton,
        NextMonthButton: NavButton,
        Chevron,
      }}
      {...props}
    />
  );
}
Calendar.displayName = "Calendar";

export { Calendar };
