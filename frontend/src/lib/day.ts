import { format } from "date-fns";

/** "2026-12-01" as that local day, or undefined for "" or anything that is not a real calendar day. */
export function parseDay(value: string): Date | undefined {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return undefined;
  const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  return format(date, "yyyy-MM-dd") === value ? date : undefined;
}

/**
 * A calendar popover's onOpenAutoFocus: focus the calendar's focus target (the chosen day, else today), as the CRM's
 * calendar does on open. Radix would focus the first button (the month arrow); doing it in the day's own effect is too
 * early inside a dialog, whose focus trap is still active then and takes the focus back.
 */
export function focusCalendarDay(event: Event) {
  event.preventDefault();
  (event.currentTarget as HTMLElement | null)?.querySelector<HTMLElement>('[data-focused="true"] button')?.focus();
}
