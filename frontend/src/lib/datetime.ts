/**
 * Dates and times as the panel shows them (owner, 2026-12-07): in Africa/Cairo, the panel's TIME_ZONE, whatever the
 * browser's own zone, and unambiguous: "7 Dec 2026, 14:55", never "12/7/2026". Pages show the relative form
 * ("5 min ago") with the exact one on hover and on keyboard focus (components/ui/when.tsx).
 */

export const PANEL_TIME_ZONE = "Africa/Cairo";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const CAIRO = new Intl.DateTimeFormat("en-US", {
  timeZone: PANEL_TIME_ZONE,
  year: "numeric",
  month: "numeric",
  day: "numeric",
  hour: "numeric",
  minute: "numeric",
  hourCycle: "h23",
});

interface Parts {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
}

/** The wall-clock fields of an instant in Cairo, or null for a value that is not a date. */
function cairoParts(value: string | Date): Parts | null {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  const parts = Object.fromEntries(CAIRO.formatToParts(date).map((part) => [part.type, part.value]));
  return {
    year: Number(parts.year),
    month: Number(parts.month),
    day: Number(parts.day),
    hour: Number(parts.hour) % 24,
    minute: Number(parts.minute),
  };
}

const two = (value: number) => String(value).padStart(2, "0");

/** "7 Dec 2026, 14:55": an instant as Cairo's wall clock, 24-hour. "—" for none or a value that is not a date. */
export function formatExact(value: string | null | undefined): string {
  const parts = value ? cairoParts(value) : null;
  if (!parts) return "—";
  return `${parts.day} ${MONTHS[parts.month - 1]} ${parts.year}, ${two(parts.hour)}:${two(parts.minute)}`;
}

/** "14:55": the time of an instant on Cairo's clock (a 24-hour chart's axis). */
export function formatClock(value: string): string {
  const parts = cairoParts(value);
  return parts ? `${two(parts.hour)}:${two(parts.minute)}` : "—";
}

/** "7 Dec 2026": an instant's Cairo calendar day (a list that shows the day only). "—" for none or not a date. */
export function formatInstantDay(value: string | null | undefined): string {
  const parts = value ? cairoParts(value) : null;
  return parts ? `${parts.day} ${MONTHS[parts.month - 1]} ${parts.year}` : "—";
}

/** "7 Dec": an instant's Cairo calendar day without the year (a chart's axis). */
export function formatInstantDayShort(value: string): string {
  const parts = cairoParts(value);
  return parts ? `${parts.day} ${MONTHS[parts.month - 1]}` : "—";
}

function dayParts(day: string): [number, number, number] | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day);
  if (!match) return null;
  const [year, month, date] = [Number(match[1]), Number(match[2]), Number(match[3])];
  return month >= 1 && month <= 12 && date >= 1 && date <= 31 ? [year, month, date] : null;
}

/** "7 Dec 2026": a calendar day the server sent as YYYY-MM-DD (already a Cairo day; no zone shift). */
export function formatDay(day: string | null | undefined): string {
  const parts = day ? dayParts(day) : null;
  return parts ? `${parts[2]} ${MONTHS[parts[1] - 1]} ${parts[0]}` : "—";
}

/** "7 Dec": a calendar day without the year (a chart's axis). */
export function formatDayShort(day: string): string {
  const parts = dayParts(day);
  return parts ? `${parts[2]} ${MONTHS[parts[1] - 1]}` : "—";
}

const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

/** "Wednesday": the weekday of a calendar day the server sent as YYYY-MM-DD (a Cairo day; no zone shift). */
export function formatWeekday(day: string): string {
  const parts = dayParts(day);
  return parts ? WEEKDAYS[new Date(Date.UTC(parts[0], parts[1] - 1, parts[2])).getUTCDay()]! : "—";
}

/** "Dec 2026": a month the server sent as YYYY-MM. */
export function formatMonth(month: string): string {
  const match = /^(\d{4})-(\d{2})$/.exec(month);
  const index = match ? Number(match[2]) - 1 : -1;
  return match && index >= 0 && index < 12 ? `${MONTHS[index]} ${match[1]}` : "—";
}

/** Today's Cairo calendar day as YYYY-MM-DD. */
export function cairoToday(now: Date = new Date()): string {
  const parts = cairoParts(now)!;
  return `${parts.year}-${two(parts.month)}-${two(parts.day)}`;
}

/** One hour after `now`, as Cairo's day and "HH:MM" (what "Snooze 1 h" sends to the reschedule endpoint). */
export function cairoPlusHour(now: Date = new Date()): { due_on: string; due_time: string } {
  const later = new Date(now.getTime() + 3_600_000);
  return { due_on: cairoToday(later), due_time: formatClock(later.toISOString()) };
}

/**
 * "5 min ago" or "in 5 min", measured against `now` (the server's clock where the answer carries one, so a wrong
 * browser clock cannot skew it). "never" for no value.
 */
export function formatRelative(value: string | null | undefined, now: string | Date): string {
  if (!value) return "never";
  const at = new Date(value).getTime();
  const reference = (now instanceof Date ? now : new Date(now)).getTime();
  if (Number.isNaN(at) || Number.isNaN(reference)) return "—";
  const seconds = Math.abs(reference - at) / 1000;
  const future = at > reference;
  let text: string;
  if (seconds < 60) return "just now";
  if (seconds < 5400) text = `${Math.round(seconds / 60)} min`;
  else if (seconds < 172_800) text = `${Math.round(seconds / 3600)} h`;
  else text = `${Math.round(seconds / 86400)} days`;
  return future ? `in ${text}` : `${text} ago`;
}

/** "today", "yesterday", "tomorrow", "3 days ago" or "in 3 days": a calendar day against Cairo's today. */
export function formatRelativeDay(day: string | null | undefined, today: string = cairoToday()): string {
  const a = day ? dayParts(day) : null;
  const b = dayParts(today);
  if (!a || !b) return "—";
  const days = Math.round((Date.UTC(a[0], a[1] - 1, a[2]) - Date.UTC(b[0], b[1] - 1, b[2])) / 86_400_000);
  if (days === 0) return "today";
  if (days === -1) return "yesterday";
  if (days === 1) return "tomorrow";
  return days < 0 ? `${-days} days ago` : `in ${days} days`;
}

const AR_LONG_DAY = new Intl.DateTimeFormat("ar-EG-u-nu-latn", { timeZone: "UTC", weekday: "long", day: "numeric", month: "long", year: "numeric" });
const EN_PARTS = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", weekday: "short", day: "numeric", month: "short", year: "numeric" });

/**
 * A page's date line for a Cairo calendar day (YYYY-MM-DD): "Thu 17 Dec 2026" (the page's CSS makes it upper case) or
 * "الخميس، 17 ديسمبر 2026", Western digits in both. Null for a value that is not a day.
 */
export function formatLongDay(day: string, language: "en" | "ar"): string {
  const parts = dayParts(day);
  if (!parts) return "—";
  const at = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
  if (language === "ar") return AR_LONG_DAY.format(at);
  const named = Object.fromEntries(EN_PARTS.formatToParts(at).map((part) => [part.type, part.value]));
  return `${named.weekday} ${named.day} ${named.month} ${named.year}`;
}

/** The days a period covers, as the Finance boards write them: "1 to 24 Dec 2026", "3 Jul to 24 Dec 2026"; "من 1 لـ 24 ديسمبر 2026". */
export function formatDayRange(from: string, to: string, language: "en" | "ar"): string {
  const locale = language === "ar" ? "ar-EG-u-nu-latn" : "en-GB";
  const written = (day: string, month: boolean, year: boolean) =>
    new Intl.DateTimeFormat(locale, { day: "numeric", ...(month && { month: language === "ar" ? "long" : "short" }), ...(year && { year: "numeric" }), timeZone: "UTC" })
      .format(new Date(`${day}T12:00:00Z`)).replace("Sept", "Sep");
  const end = written(to, true, true);
  if (from === to) return end;
  const sameYear = from.slice(0, 4) === to.slice(0, 4);
  const start = written(from, from.slice(0, 7) !== to.slice(0, 7), !sameYear);
  return language === "ar" ? `من ${start} لـ ${end}` : `${start} to ${end}`;
}
