import type { Me } from "@/lib/api/api";
import { screen, within } from "@testing-library/react";

/** Signs out through the header's user menu (where the Sign out item lives). */
export async function signOutFromMenu(user: { click: (element: Element) => Promise<void> }) {
  await user.click(await screen.findByRole("button", { name: /^User menu/ }));
  await user.click(await screen.findByRole("menuitem", { name: "Sign out" }));
}

/** A staff user with exactly these permissions (all scope). */
export function meWith(...keys: string[]): Me {
  return { id: "u1", email: "op@example.test", name: "Op Erator", permissions: Object.fromEntries(keys.map((key) => [key, "all"])) };
}

/** The API's error shape (ARCHITECTURE.md §8), with any extra fields the endpoint adds. */
export function apiError(status: number, code: string, extra: Record<string, unknown> = {}) {
  return Response.json({ status, code, message: `${code} from the server`, fields: {}, ...extra }, { status });
}

export function page<T>(results: T[], more: { next?: string | null; previous?: string | null } = {}) {
  return { count: results.length, next: more.next ?? null, previous: more.previous ?? null, results };
}

/** Every request the stubbed fetch saw, as "METHOD /path?query". */
export function requestsOf(fetch: { mock: { calls: unknown[][] } }): string[] {
  return fetch.mock.calls.map(([request]) => {
    const { method, url } = request as Request;
    const { pathname, search } = new URL(url);
    return `${method} ${pathname}${search}`;
  });
}

type Clicker = { click: (element: Element) => Promise<void>; keyboard: (keys: string) => Promise<void> };

/** Picks an option in a select (a Radix combobox): opens it, then chooses the option with this name. */
export async function chooseOption(user: Clicker, combobox: HTMLElement, name: string | RegExp) {
  await user.click(combobox);
  await user.click(await screen.findByRole("option", { name }));
}

/** The options a select offers, as their names and whether each is disabled; the select is closed again afterwards. */
export async function optionsOf(user: Clicker, combobox: HTMLElement) {
  await user.click(combobox);
  const listbox = await screen.findByRole("listbox");
  const options = within(listbox).getAllByRole("option").map((option) => ({
    name: option.textContent ?? "",
    disabled: option.getAttribute("aria-disabled") === "true" || option.hasAttribute("data-disabled"),
  }));
  await user.keyboard("{Escape}");
  return options;
}

/** Choose a day in the open date picker or range picker (its first month), in either language: pick its month and year, then click the day. */
export async function chooseDay(user: Clicker, day: string) {
  const [year, month] = day.split("-").map(Number) as [number, number];
  const monthIn = (locale: string, length: "short" | "long") => new Date(year, month - 1, 1).toLocaleString(locale, { month: length });
  // a range calendar shows two months: steer the first one
  await chooseOption(user, (await screen.findAllByRole("combobox", { name: /month|الشهر/i }))[0]!, new RegExp(`^(${monthIn("en-US", "short")}|${monthIn("ar-EG", "long")})`));
  await chooseOption(user, screen.getAllByRole("combobox", { name: /year|السنة/i })[0]!, String(year));
  const button = document.querySelector<HTMLElement>(`button[data-day="${day}"]`); // the first match: the first month
  if (!button) throw new Error(`no day ${day} in the calendar`);
  await user.click(button);
}

/** `GET /api/clients/c1/suspension/` of a client that is not suspended and has nothing waiting. */
export const NOT_SUSPENDED = {
  client: "c1", status: "active", version: 1, state: "none", request: null, file: null, confirmed_version: null, servers: 0, servers_installed: 0,
  servers_reporting: 0, servers_disagreeing: [], waiting: false, has_set: true, support_link_set: false, suspend_hold_minutes: 15,
};
