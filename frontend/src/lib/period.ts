import { useState } from "react";

import { cairoToday } from "@/lib/datetime";

/** The reporting periods of the aggregate endpoints (backend core/periods.py, `?period=`). */
export const PERIOD_NAMES = ["7d", "30d", "this_month", "last_month", "this_year", "custom", "lifetime"] as const;
export type PeriodName = (typeof PERIOD_NAMES)[number];

/**
 * What the person chose. "default" is the page's own window (no `period` sent): a page that has one offers it as the
 * first option under its own name.
 */
export interface PeriodChoice {
  name: PeriodName | "default";
  /** YYYY-MM-DD, used with "custom" only. */
  from: string;
  to: string;
}

export const DEFAULT_CHOICE: PeriodChoice = { name: "default", from: "", to: "" };

/** The query parameters of the choice: `period`, with `from` and `to` for "custom". */
export type PeriodParams = { period?: PeriodName; from?: string; to?: string };

/** True for two days (YYYY-MM-DD) the API takes: the first not after the second, neither after today (Cairo). */
export function validRange(from: string, to: string, today: string = cairoToday()): boolean {
  return /^\d{4}-\d{2}-\d{2}$/.test(from) && /^\d{4}-\d{2}-\d{2}$/.test(to) && from <= to && from <= today;
}

/**
 * The parameters to send for a choice: {} for the page's default window, `{period}` for a named one, and
 * `{period: "custom", from, to}` for a range. null when a custom range is not complete or not valid yet.
 */
export function periodParams(choice: PeriodChoice, today?: string): PeriodParams | null {
  if (choice.name === "default") return {};
  if (choice.name !== "custom") return { period: choice.name };
  return validRange(choice.from, choice.to, today) ? { period: "custom", from: choice.from, to: choice.to } : null;
}

/**
 * The period a page asks for. `params` always holds the last valid choice, so a half-typed custom range never fires a
 * request (and never blanks the page); `valid` says whether the shown choice is the one in use.
 */
export function usePeriod(initial: PeriodChoice = DEFAULT_CHOICE) {
  const [choice, setChoiceState] = useState(initial);
  const [params, setParams] = useState<PeriodParams>(() => periodParams(initial) ?? {});
  const next = periodParams(choice);
  function setChoice(value: PeriodChoice) {
    setChoiceState(value);
    const applied = periodParams(value);
    if (applied) setParams(applied);
  }
  return { choice, setChoice, params, valid: next !== null };
}
