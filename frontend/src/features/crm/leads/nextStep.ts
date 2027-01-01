import { cairoDayOf, cairoToday, formatClock } from "@/lib/datetime";

export type NextStep = "2h" | "tomorrow" | "2d" | "week" | "date" | "none";
export const NEXT_STEPS: { value: NextStep; name: string }[] = [
  { value: "2h", name: "In 2 hours" }, { value: "tomorrow", name: "Tomorrow" }, { value: "2d", name: "In 2 days" },
  { value: "week", name: "Next week" }, { value: "date", name: "Pick a date" },
];
/** The time a chosen day starts with; "Change time" moves it. */
const MORNING = "11:00";
const DAYS: Partial<Record<NextStep, number>> = { tomorrow: 1, "2d": 2, week: 7, date: 1 };
const MINUTES_5 = 5 * 60_000;

/** The Cairo day and time a choice means now. Two hours from now is rounded up to five minutes, over midnight too. */
export function dueOf(step: NextStep, now: Date = new Date()): { day: string; time: string } {
  if (step === "2h") {
    const at = new Date(Math.ceil((now.getTime() + 2 * 3_600_000) / MINUTES_5) * MINUTES_5).toISOString();
    return { day: cairoDayOf(at), time: formatClock(at) };
  }
  const [year, month, date] = cairoToday(now).split("-").map(Number) as [number, number, number];
  return { day: new Date(Date.UTC(year, month - 1, date + (DAYS[step] ?? 0))).toISOString().slice(0, 10), time: MORNING };
}
