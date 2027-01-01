import * as React from "react";
import { arEG } from "date-fns/locale/ar-EG";
import { ChevronLeftIcon, ChevronRightIcon } from "@radix-ui/react-icons";
import { format } from "date-fns";
import { type ChevronProps, type DayButtonProps, DayPicker, type DropdownProps, type Modifiers } from "react-day-picker";

import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useT } from "@/i18n";
import { formatLongDay } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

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
        className="h-7 w-fit gap-1 border-none px-1.5 text-sm font-medium shadow-none hover:bg-accent focus:bg-accent focus:ring-0">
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
      "size-9 p-0 font-normal aria-selected:opacity-100",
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
  // the library's arrows are for a page read from the left: in Arabic the month before is on the right
  return orientation === "left" ? <ChevronLeftIcon className="size-4 rtl:rotate-180" /> : <ChevronRightIcon className="size-4 rtl:rotate-180" />;
}

/** A weekday over its column, from Sunday: one letter in Arabic, as the full names do not fit. A screen reader hears the name. */
const AR_WEEKDAYS = ["ح", "ن", "ث", "ر", "خ", "ج", "س"];
const SATURDAY = 6;

function Calendar({ className, classNames, showOutsideDays = true, ...props }: CalendarProps) {
  const { language, dir } = useT();
  const tx = useBoardText();
  const arabic = language === "ar";
  return (
    <DayPicker
      dir={dir}
      numerals="latn"
      {...(arabic && {
        locale: arEG, weekStartsOn: SATURDAY, // the panel's weeks begin on Saturday
        formatters: { formatWeekdayName: (day: Date) => AR_WEEKDAYS[day.getDay()]! },
        labels: {
          labelPrevious: () => tx("Previous month"), labelNext: () => tx("Next month"),
          labelMonthDropdown: () => tx("Choose the month"), labelYearDropdown: () => tx("Choose the year"),
          labelDayButton: (day: Date, { today, selected }: Modifiers) => {
            const name = formatLongDay(format(day, "yyyy-MM-dd"), "ar");
            const said = today ? tx("Today, {day}").replace("{day}", name) : name;
            return selected ? tx("{day}, selected").replace("{day}", said) : said;
          },
        },
      })}
      showOutsideDays={showOutsideDays}
      captionLayout="dropdown"
      startMonth={new Date(1960, 0)}
      endMonth={new Date(2050, 11)}
      className={cn("p-3 relative", className)}
      classNames={{
        months: "flex flex-col gap-4 sm:flex-row",
        month: "space-y-4",
        month_caption: "flex h-7 items-center pe-[68px]",
        caption_label: "text-sm font-medium",
        dropdowns: "dropdowns flex items-center gap-0.5",
        nav: "absolute end-3 top-3 z-10 flex items-center gap-1",
        button_previous: "",
        button_next: "",
        month_grid: "w-full border-collapse space-y-1",
        weekdays: "flex",
        weekday: "text-muted-foreground rounded-md w-9 font-normal text-[0.8rem]",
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
