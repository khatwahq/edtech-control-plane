import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { Me } from "@/lib/api/api";
import { cairoDayStart, cairoToday, dayPlus } from "@/lib/datetime";
import { chooseDay, chooseOption } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { dayBoundary, detailEntries } from "./details";

const reader: Me = { id: "u1", email: "ann@example.test", name: "Ann", permissions: { "audit.view": "all" } };
const ownReader: Me = { ...reader, permissions: { "audit.view": "own" } };

const event = {
  seq: 7,
  created_at: "2026-12-03T10:15:30.000000Z",
  actor_id: "11111111-1111-4111-8111-111111111111",
  actor_label: "lee@example.test",
  action: "roles.updated",
  target_type: "role",
  target_id: "22222222-2222-4222-8222-222222222222",
  outcome: "refused",
  request_id: "abc123def456",
  ip: "203.0.113.9",
  details: { refusal: "escalation", permissions_after: ["users.view:all", "roles.manage:all"] },
  hash: "f".repeat(64),
};

const named = {
  ...event, seq: 9, created_at: "2026-12-03T10:20:00Z", actor_name: "Moataz", action: "clients.updated", action_label: "Client edited", target_type: "client",
  target_id: "33333333-3333-4333-8333-333333333333", target_name: "Bluebird Tutors", outcome: "success", details: { fields: ["name", "domain", "something_new"] },
};

it("goes to another Settings tab and back without breaking the page", async () => {
  const router = renderApp("/audit", { ...reader, permissions: { "audit.view": "all", "roles.manage": "all" } }, auditServer()).router;
  expect(await screen.findByRole("link", { name: "Audit log", current: "page" })).toBeVisible();
  await act(() => router.navigate("/roles"));
  expect(await screen.findByRole("link", { name: "Team and roles", current: "page" })).toBeVisible();
  await act(() => router.navigate("/audit"));
  expect(await screen.findByRole("link", { name: "Audit log", current: "page" })).toBeVisible();
  expect(screen.queryByText("Something went wrong on this page")).toBeNull();
});

function auditServer(page: unknown = { next: null, previous: null, results: [event] }) {
  return (_request: Request, url: URL) => (url.pathname === "/api/audit/" ? Response.json(page) : undefined);
}

function auditRequests(fetch: ReturnType<typeof vi.fn>): URL[] {
  return fetch.mock.calls.map(([request]) => new URL((request as Request).url)).filter((url) => url.pathname === "/api/audit/");
}

describe("Audit page", () => {
  it("is hidden from the nav and refused without audit.view, and never calls the API", async () => {
    const { fetch } = renderApp("/audit", { ...reader, permissions: { "users.view": "all" } }, auditServer());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Audit log" })).toBeNull();
    expect(auditRequests(fetch)).toHaveLength(0);
  });

  it("says each event as a sentence, by day, with the ids and codes closed behind Details", async () => {
    const user = userEvent.setup();
    renderApp("/audit", reader, auditServer({ next: null, previous: null, results: [named, event] }));
    const day = await screen.findByRole("list", { name: "3 Dec 2026" });
    const rows = within(day).getAllByRole("button");
    expect(rows[0]).toHaveTextContent("12:20"); // Cairo time
    expect(rows[0]).toHaveTextContent("Moataz");
    expect(rows[0]).toHaveTextContent("Edited the client Bluebird Tutors");
    expect(rows[0]).toHaveTextContent("Done");
    expect(rows[1]).toHaveTextContent("Tried, and was refused: Edited the role");
    expect(day).not.toHaveTextContent(/clients\.updated|abc123def456|roles\.updated/);
    // the first one is open beside the list
    const first = within(screen.getByRole("article", { name: "Edited the client Bluebird Tutors" }));
    expect(first.getByText("3 Dec 2026, 12:20")).toBeVisible();
    expect(first.getByText("Name, Domain")).toBeVisible();
    // a refused one says why, and its codes come when asked for
    await user.click(rows[1]!);
    const entry = within(await screen.findByRole("article", { name: /was refused/ }));
    expect(entry.getByText("It gives more than they have themselves.")).toBeVisible();
    expect(entry.queryByText("abc123def456")).toBeNull();
    await user.click(entry.getByRole("button", { name: "Details" }));
    for (const raw of ["roles.updated", "abc123def456", "203.0.113.9", "users.view:all, roles.manage:all"]) expect(entry.getByText(raw)).toBeVisible();
    // it is the last tab of Settings
    expect(within(screen.getByRole("navigation", { name: "Settings" })).getByRole("link", { name: "Audit log" })).toHaveAttribute("aria-current", "page");
  });

  it("is all in Arabic, a change of one's own preferences and the machine's own events included", async () => {
    const events = [{ ...named, seq: 3, action: "users.preferences_changed", target_name: null, details: {} }, { ...named, seq: 2, actor_id: null, actor_name: null, actor_label: "system", action: "features.file_renewed" }];
    renderApp("/audit", { ...reader, language: "ar" }, auditServer({ next: null, previous: null, results: events }));
    const day = await screen.findByRole("list", { name: "3 ديسمبر 2026" });
    const rows = within(day).getAllByRole("button");
    expect(rows[0]).toHaveTextContent("غيّر اللغة أو شكل اللوحة عنده");
    expect(rows[1]).toHaveTextContent("اللوحة");
    expect(rows[1]!.textContent).toContain("جدّد ملف المميزات بتاع \u2068Bluebird Tutors\u2069");
    expect(day).not.toHaveTextContent(/system|users\./);
  });

  it("tells an own-scope reader they see only their own events, and offers no choice of person", async () => {
    renderApp("/audit", ownReader, auditServer());
    expect(await screen.findByText(/You see only what you did yourself/)).toBeVisible();
    expect(screen.queryByRole("combobox", { name: "Person" })).toBeNull();
  });

  it("shows the last 7 days at first", async () => {
    const first = renderApp("/audit", reader, auditServer());
    await screen.findByRole("article");
    expect(auditRequests(first.fetch).at(-1)!.searchParams.get("since")).toBe(cairoDayStart(dayPlus(cairoToday(), -6)));
  });

  it("keeps the filters in the URL and sends them to the server", async () => {
    const { router, fetch } = renderApp("/audit?outcome=refused&target_id=t9&period=all", reader, auditServer());
    await screen.findByRole("article");
    const last = () => auditRequests(fetch).at(-1)!.searchParams;
    expect([last().get("outcome"), last().get("target_id"), last().get("since")]).toEqual(["refused", "t9", null]);
    const user = userEvent.setup();
    await chooseOption(user, screen.getByRole("combobox", { name: "Part of the panel" }), "Money");
    await waitFor(() => expect(last().get("area")).toBe("money"));
    await chooseOption(user, await screen.findByRole("combobox", { name: "Person" }), "lee@example.test"); // no team list for this reader: the people on the page
    await waitFor(() => expect(last().get("actor")).toBe(event.actor_id));
    expect(router.state.location.search).toContain("area=money");
    await user.click(await screen.findByRole("button", { name: "Remove filter: One thing only" }));
    await waitFor(() => expect(last().get("target_id")).toBeNull());
    await chooseOption(user, screen.getByRole("combobox", { name: "Period" }), "Choose the days");
    await user.click(await screen.findByRole("button", { name: "From day" }));
    await chooseDay(user, "2026-12-01");
    await waitFor(() => expect(last().get("since")).toBe(dayBoundary("2026-12-01", false)));
    expect(router.state.location.search).toContain("from=2026-12-01");
  });

  it("searches by the words of the reader's language, naming the matching actions the server knows", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/audit", { ...reader, language: "ar" }, (request, url) =>
      url.pathname === "/api/audit/actions/" ? Response.json({ results: [{ key: "finance.expense_recorded" }, { key: "roles.updated" }] }) : auditServer()(request, url));
    await user.type(await screen.findByRole("searchbox", { name: "دوّر في السجل" }), "مصروف");
    await waitFor(() => expect(auditRequests(fetch).at(-1)!.searchParams.get("search")).toBe("مصروف"));
    expect(auditRequests(fetch).at(-1)!.searchParams.get("search_action")).toBe("finance.expense_recorded");
    // never asked with the word alone first
    expect(auditRequests(fetch).filter((url) => url.searchParams.get("search") && !url.searchParams.get("search_action"))).toEqual([]);
  });

  it("on a phone the browser's Back leads from an entry to the list", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query === "(max-width: 1279px)", media: query, addEventListener() {}, removeEventListener() {} }));
    const user = userEvent.setup();
    const { router } = renderApp("/audit?period=all", reader, auditServer({ next: null, previous: null, results: [named, event] }));
    const day = await screen.findByRole("list", { name: "3 Dec 2026" });
    await user.click(within(day).getAllByRole("button")[1]!);
    await waitFor(() => expect(router.state.location.search).toContain("event="));
    await act(() => router.navigate(-1));
    expect(router.state.location.pathname + router.state.location.search).toBe("/audit?period=all");
    // the page's own way back does the same, and adds nothing to the history
    await user.click(within(await screen.findByRole("list", { name: "3 Dec 2026" })).getAllByRole("button")[1]!);
    await waitFor(() => expect(router.state.location.search).toContain("event="));
    await user.click(screen.getByRole("button", { name: "Back to the list" }));
    await waitFor(() => expect(router.state.location.search).toBe("?period=all"));
  });

  it("goes from an entry to everything about it, or to the person's own", async () => {
    const user = userEvent.setup();
    const { fetch, router } = renderApp("/audit?area=clients", reader, auditServer({ next: null, previous: null, results: [named] }));
    await user.click(await screen.findByRole("button", { name: "Everything about this" }));
    await waitFor(() => expect(auditRequests(fetch).at(-1)!.searchParams.get("target_id")).toBe(named.target_id));
    expect(router.state.location.search).not.toContain("area=");
    expect(await screen.findByRole("button", { name: "Remove filter: Bluebird Tutors" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Only this person" }));
    await waitFor(() => expect(auditRequests(fetch).at(-1)!.searchParams.get("actor")).toBe(named.actor_id));
    expect(auditRequests(fetch).at(-1)!.searchParams.get("target_id")).toBeNull();
  });

  it("pages with the server's cursors", async () => {
    const page = { next: "http://evil.example/api/audit/?cursor=older1", previous: null, results: [event] };
    const { router, fetch } = renderApp("/audit", reader, auditServer(page));
    const user = userEvent.setup();
    expect(await screen.findByRole("button", { name: "Newer" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Older" }));
    await waitFor(() => expect(router.state.location.search).toBe("?cursor=older1"));
    await waitFor(() => expect(auditRequests(fetch).at(-1)!.searchParams.get("cursor")).toBe("older1"));
    expect(auditRequests(fetch).every((url) => url.origin === window.location.origin)).toBe(true);
  });

  it("renders hostile values as text: no markup, no script, no raw JSON", async () => {
    const hostile = {
      ...event,
      actor_id: null,
      actor_label: "<img src=x onerror=alert(1)>",
      action: "<script>alert(2)</script>",
      details: {
        "<b>key</b>": "<img src=x onerror=alert(3)>",
        nested: { secret: "do-not-dump" },
        list: [{ a: 1 }],
        "javascript:alert(4)": "javascript:alert(5)",
      },
    };
    const user = userEvent.setup();
    renderApp("/audit", reader, auditServer({ next: null, previous: null, results: [hostile] }));
    await user.click(within(await screen.findByRole("article")).getByRole("button", { name: "Details" }));
    const main = screen.getByRole("main");
    expect(within(main).getAllByText("<img src=x onerror=alert(1)>").length).toBeGreaterThan(0);
    expect(within(main).getAllByText("<script>alert(2)</script>").length).toBeGreaterThan(0);
    expect(within(main).getByText("<b>key</b>")).toBeInTheDocument();
    expect(main.querySelector("img, script, b, a[href^='javascript']")).toBeNull();
    expect(document.body.textContent).not.toContain("do-not-dump");
    expect(within(main).getAllByText("(not shown)")).toHaveLength(2);
  });

  it("shows rows defensively when fields are missing or of the wrong type", async () => {
    renderApp("/audit", reader, auditServer({ next: null, previous: null, results: [{ seq: 1 }, null, { seq: 3, details: "text", outcome: 5 }] }));
    const list = await screen.findByRole("list", { name: "—" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(3); // every event shown, the malformed ones included
  });

  it("has no write or delete control, and Export waits", async () => {
    const { fetch } = renderApp("/audit", reader, auditServer());
    await screen.findByRole("article");
    const labels = screen.getAllByRole("button").filter((button) => !(button as HTMLButtonElement).disabled).map((button) => button.textContent ?? "");
    expect(labels.filter((label) => /delete|edit the|export|download|csv|save/i.test(label))).toEqual([]);
    expect(screen.getByRole("button", { name: "Export" })).toBeDisabled();
    expect(fetch.mock.calls.every(([request]) => (request as Request).method === "GET")).toBe(true);
  });

  it("an empty week offers any time; an empty filter offers to clear it", async () => {
    const user = userEvent.setup();
    const { fetch, router } = renderApp("/audit", reader, auditServer({ next: null, previous: null, results: [] }));
    expect(await screen.findByText("Nothing was recorded in the last 7 days.")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Any time" }));
    await waitFor(() => expect(auditRequests(fetch).at(-1)!.searchParams.get("since")).toBeNull());
    await user.click(await screen.findByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(router.state.location.search).toBe(""));
  });

  it("a filter the server refuses can be cleared; another failure can be tried again", async () => {
    renderApp("/audit?action=nope", reader, () =>
      Response.json({ code: "invalid", message: "Invalid.", fields: { action: ["Unknown action."] } }, { status: 400 }));
    expect(await screen.findByRole("alert")).toHaveTextContent("These filters do not work together");
    expect(screen.getByRole("button", { name: "Clear filters" })).toBeVisible();
  });

  it("offers a retry when the server fails", async () => {
    renderApp("/audit", reader, () => new Response("boom", { status: 500 }));
    expect(await screen.findByText("We could not load the audit log")).toBeVisible();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("audit details", () => {
  it("shows scalars and lists of scalars, hides structures and non-objects", () => {
    expect(detailEntries({ a: "x", b: 2, c: true, d: null, e: ["p", 1], f: [], g: { h: 1 } })).toEqual([
      ["a", "x"], ["b", "2"], ["c", "true"], ["d", "none"], ["e", "p, 1"], ["f", "none"], ["g", "(not shown)"],
    ]);
    expect(detailEntries(null)).toEqual([]);
    expect(detailEntries(["a"])).toEqual([]);
    expect(detailEntries("text")).toEqual([]);
    expect(detailEntries({ long: "x".repeat(500) })[0]![1]).toHaveLength(201);
  });

  it("turns a day into the start or end of that local day, and ignores anything else", () => {
    // Cairo's day, whatever the browser's zone: two hours ahead in winter, three in summer
    expect(dayBoundary("2026-12-01", false)).toBe("2026-11-30T22:00:00.000Z");
    expect(dayBoundary("2026-12-01", true)).toBe("2026-12-01T21:59:59.999Z");
    expect(dayBoundary("2026-07-01", false)).toBe("2026-06-30T21:00:00.000Z");
    // the days the clock changes: 23 hours long in April, 25 in October
    const hours = (day: string) => Math.round((new Date(dayBoundary(day, true)).getTime() - new Date(dayBoundary(day, false)).getTime()) / 3_600_000);
    expect([hours("2026-04-24"), hours("2026-10-29"), hours("2026-10-30")]).toEqual([23, 25, 24]);
    expect(dayBoundary("2026-02-31", false)).toBe("");
    expect(dayBoundary("2026-12-01T00:00", false)).toBe("");
    expect(dayBoundary("", true)).toBe("");
  });
});
