import { useState } from "react";
import { useSearchParams } from "react-router";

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

/** A real calendar day written YYYY-MM-DD ("2026-02-30" is not one). */
function realDay(day: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return false;
  const parsed = new Date(`${day}T00:00:00Z`);
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().startsWith(day);
}

/** True for two days (YYYY-MM-DD) the API takes: the first not after the second, neither after today (Cairo). */
export function validRange(from: string, to: string, today: string = cairoToday()): boolean {
  return realDay(from) && realDay(to) && from <= to && from <= today;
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

/** The choice a URL holds (`?period=`, `from`, `to`): anything invalid is ignored (the page's default). */
export function choiceFromSearch(search: URLSearchParams): PeriodChoice {
  const name = search.get("period");
  if (!name || !(PERIOD_NAMES as readonly string[]).includes(name)) return DEFAULT_CHOICE;
  const choice: PeriodChoice = { name: name as PeriodName, from: "", to: "" };
  if (name !== "custom") return choice;
  const from = search.get("from") ?? "";
  const to = search.get("to") ?? "";
  return validRange(from, to) ? { ...choice, from, to } : DEFAULT_CHOICE;
}

/**
 * The period a page asks for, kept in the URL (`?period=7d`, `?period=custom&from=…&to=…`) so a reload or a shared link
 * keeps it; the default stores nothing and the page's other parameters stay. `params` are the API's query parameters of
 * the choice in the URL: a custom range half chosen is held in `choice` only (nothing is sent or stored until it is
 * valid). `initial` is the page's own choice while the URL holds none. Hubs use this with <PeriodFilter value={choice} onChange={setChoice} /> and pass `params` to their query.
 */
export function usePeriodParams(initial: PeriodChoice = DEFAULT_CHOICE) {
  const [search, setSearch] = useSearchParams();
  const stored = choiceFromSearch(search);
  const fromUrl = stored.name === "default" ? initial : stored;
  const [draft, setDraft] = useState<PeriodChoice | null>(null);
  const choice = draft && periodParams(draft) === null ? draft : fromUrl;
  const params = periodParams(fromUrl) ?? {};
  function setChoice(value: PeriodChoice) {
    const applied = periodParams(value);
    setDraft(applied ? null : value);
    if (!applied) return;
    setSearch((current) => {
      const next = new URLSearchParams(current);
      for (const key of ["period", "from", "to"]) next.delete(key);
      if (applied.period) next.set("period", applied.period);
      if (applied.from) next.set("from", applied.from);
      if (applied.to) next.set("to", applied.to);
      return next;
    }, { replace: true });
  }
  return { choice, setChoice, params, valid: periodParams(choice) !== null };
}

export const usePeriod = usePeriodParams;
