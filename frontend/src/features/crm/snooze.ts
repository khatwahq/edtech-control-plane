import { cairoWall } from "@/lib/datetime";

/** A snooze target on the panel's Cairo clock: the day (YYYY-MM-DD) and, for a timed one, the time (HH:MM). */
export interface SnoozeTarget { due_on: string; due_time: string | null }

/** One hour from `now`, as Cairo's wall clock (a reschedule's day and time are Cairo's). */
export function inOneHour(now: Date = new Date()): SnoozeTarget {
  const later = cairoWall(new Date(now.getTime() + 60 * 60 * 1000));
  return { due_on: later.day, due_time: later.time };
}

/** Tomorrow (Cairo), with no time: due from the start of that day. */
export function tomorrow(now: Date = new Date()): SnoozeTarget {
  const [year, month, day] = cairoWall(now).day.split("-").map(Number) as [number, number, number];
  return { due_on: new Date(Date.UTC(year, month - 1, day + 1)).toISOString().slice(0, 10), due_time: null };
}
