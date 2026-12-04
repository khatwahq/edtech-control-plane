import type { Me } from "@/lib/api/api";
import { screen } from "@testing-library/react";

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
