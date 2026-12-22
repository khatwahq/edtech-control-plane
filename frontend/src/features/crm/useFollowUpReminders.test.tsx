import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { toast } from "sonner";

import { Toaster } from "@/components/ui/toaster";
import { api } from "@/lib/api/api";
import { apiError, meWith, requestsOf } from "@/test/api";
import { FOLLOW_UPS, SALES, crmServer } from "@/test/crm";
import { renderApp } from "@/test/renderApp";

import { REMINDERS_POLL } from "./followUpsApi";

type Handler = NonNullable<Parameters<typeof crmServer>[0]>;

const DUE = { ...FOLLOW_UPS[0]!, id: "f9", title: "Send the timetable", due_on: "2026-12-09", due_time: "15:00:00", status: "due" as const };

const polls = (fetch: Parameters<typeof requestsOf>[0]) => requestsOf(fetch).filter((line) => line.endsWith("/api/crm/follow-ups/reminders/"));

function reminders(attention: number, toRemind: unknown[] = []): Handler {
  return (request, url) => (url.pathname === "/api/crm/follow-ups/reminders/" && request.method === "GET"
    ? Response.json({ attention, to_remind: toRemind }) : undefined);
}

/** The server's side of the once-only mark: the first POST for a follow-up answers show, every later one not. */
function markServer(toRemind: unknown[]) {
  const marked = new Set<string>();
  const posts: string[] = [];
  const handler: Handler = (request, url) => {
    const mark = /^\/api\/crm\/follow-ups\/([^/]+)\/reminded\/$/.exec(url.pathname);
    if (mark && request.method === "POST") {
      posts.push(mark[1]!);
      const show = !marked.has(mark[1]!);
      marked.add(mark[1]!);
      return Response.json({ show });
    }
    return reminders(1, toRemind)(request, url);
  };
  return { handler, posts };
}

afterEach(() => {
  toast.dismiss();
  vi.useRealTimers();
});

describe("the sidebar's My follow-ups", () => {
  it("sits under Leads in Business with a badge counting my due and overdue follow-ups", async () => {
    renderApp("/crm/leads", SALES, crmServer(reminders(3)));
    const business = within(await screen.findByRole("region", { name: "Business" }));
    const link = await business.findByRole("link", { name: "My follow-ups, 3 due or overdue" });
    expect(link).toHaveAttribute("href", "/crm/follow-ups");
    expect(link).toHaveTextContent("3");
    const names = business.getAllByRole("link").map((item) => item.getAttribute("href")).filter((href, index, all) => !(index > all.indexOf("/crm/leads") && (href?.startsWith("/crm/leads") || href === "/crm/duplicates")));
    expect(names.indexOf("/crm/follow-ups")).toBe(names.indexOf("/crm/leads") + 1);
  });

  it("shows no badge at 0", async () => {
    renderApp("/crm/leads", SALES, crmServer(reminders(0)));
    expect(await screen.findByRole("link", { name: "My follow-ups" })).not.toHaveTextContent(/\d/);
  });

  it("is not shown, and nothing is polled, without a CRM reader permission", async () => {
    const { fetch } = renderApp("/", meWith("clients.view"), crmServer());
    await screen.findByRole("region", { name: "Operations" });
    expect(screen.queryByRole("link", { name: /My follow-ups/ })).toBeNull();
    expect(polls(fetch)).toEqual([]);
  });

  it("is the current page on /crm/follow-ups, and Leads is not", async () => {
    renderApp("/crm/follow-ups", SALES, crmServer());
    const business = within(await screen.findByRole("region", { name: "Business" }));
    expect(await business.findByRole("link", { name: "My follow-ups" })).toHaveAttribute("aria-current", "page");
    expect(business.getByRole("link", { name: "Leads" })).not.toHaveAttribute("aria-current", "page");
  });

  it("polls once a minute and stops while the tab is unfocused or hidden", async () => {
    expect(REMINDERS_POLL).toEqual({ pollingInterval: 60_000, skipPollingIfUnfocused: true });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { fetch, store } = renderApp("/crm/leads", SALES, crmServer(reminders(1)));
    await waitFor(() => expect(polls(fetch)).toHaveLength(1));
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    await waitFor(() => expect(polls(fetch)).toHaveLength(2));
    act(() => { store.dispatch(api.internalActions.onFocusLost()); });
    await act(() => vi.advanceTimersByTimeAsync(180_000));
    expect(polls(fetch)).toHaveLength(2);
    act(() => { store.dispatch(api.internalActions.onFocus()); });
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    await waitFor(() => expect(polls(fetch).length).toBeGreaterThanOrEqual(3));
  });
});

describe("the one-time due toast", () => {
  it("marks the follow-up reminded first, then shows one reminder toast with its title, the lead's name and the three buttons", async () => {
    const { handler, posts } = markServer([DUE]);
    render(<Toaster />);
    renderApp("/crm/leads", SALES, crmServer(handler));
    const toastCard = within((await screen.findByText("Send the timetable")).closest<HTMLElement>("[role=status]")!);
    expect(toastCard.getByText("Due now")).toBeVisible();
    expect(toastCard.getByText("15:00")).toBeVisible();
    expect(toastCard.getByText("Send the timetable")).toBeVisible();
    expect(toastCard.getByText("Sample Prospect 1")).toBeVisible();
    expect(toastCard.getByRole("button", { name: "Done" })).toBeVisible();
    expect(toastCard.getByRole("button", { name: "Snooze 1 h" })).toBeVisible();
    expect(toastCard.getByRole("button", { name: "Open lead" })).toBeVisible();
    expect(posts).toEqual(["f9"]);
  });

  it("Open lead goes to the prospect and closes the toast", async () => {
    const { handler } = markServer([DUE]);
    render(<Toaster />);
    const { router } = renderApp("/crm/leads", SALES, crmServer(handler));
    fireEvent.click(await screen.findByRole("button", { name: "Open lead" })); // a plain click: the toast's swipe handling needs pointer capture, which jsdom lacks
    await waitFor(() => expect(router.state.location.pathname).toBe("/crm/leads/p1"));
    await waitFor(() => expect(screen.queryByText("Send the timetable")).toBeNull());
  });

  it("Done completes the follow-up on the version shown and closes the toast; a refusal keeps it open and says why", async () => {
    const { handler } = markServer([DUE]);
    const bodies: unknown[] = [];
    let refuse = true;
    render(<Toaster />);
    renderApp("/crm/leads", SALES, crmServer(async (request, url) => {
      if (url.pathname === "/api/crm/follow-ups/f9/complete/") {
        bodies.push(await request.json());
        return refuse ? apiError(409, "followup_closed") : Response.json({ ...DUE, status: "done" });
      }
      return handler(request, url);
    }));
    fireEvent.click(await screen.findByRole("button", { name: "Done" }));
    expect(await screen.findByText("This follow-up is already done or cancelled.")).toBeVisible();
    expect(screen.getByText("Send the timetable")).toBeVisible();
    refuse = false;
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 2 }, { version: 2 }]));
    await waitFor(() => expect(screen.queryByText("Send the timetable")).toBeNull());
  });

  it("Snooze 1 h moves the follow-up one hour later, in Cairo time, and closes the toast", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-09T09:30:00Z")); // 11:30 in Cairo
    const { handler } = markServer([DUE]);
    const bodies: unknown[] = [];
    render(<Toaster />);
    renderApp("/crm/leads", SALES, crmServer(async (request, url) => {
      if (url.pathname === "/api/crm/follow-ups/f9/reschedule/") {
        bodies.push(await request.json());
        return Response.json(DUE);
      }
      return handler(request, url);
    }));
    fireEvent.click(await screen.findByRole("button", { name: "Snooze 1 h" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 2, due_on: "2026-12-09", due_time: "12:30" }]));
    await waitFor(() => expect(screen.queryByText("Send the timetable")).toBeNull());
  });

  it("two tabs both see it due, both ask, and only the first shows the toast", async () => {
    const { handler, posts } = markServer([DUE]);
    render(<Toaster />);
    renderApp("/crm/leads", SALES, crmServer(handler)); // the first tab
    renderApp("/crm/follow-ups", SALES, crmServer(handler)); // the second tab, same person
    await waitFor(() => expect(posts).toEqual(["f9", "f9"]));
    expect(await screen.findAllByText("Send the timetable")).toHaveLength(1);
  });

  it("shows nothing when the server answers that another tab or device already showed it", async () => {
    const posts: string[] = [];
    render(<Toaster />);
    renderApp("/crm/leads", SALES, crmServer((request, url) => {
      if (url.pathname === "/api/crm/follow-ups/f9/reminded/") { posts.push("f9"); return Response.json({ show: false }); }
      return reminders(1, [DUE])(request, url);
    }));
    await waitFor(() => expect(posts).toEqual(["f9"]));
    expect(screen.queryByText("Send the timetable")).toBeNull();
  });

  it("asks once per follow-up in a tab, even when the next poll still lists it, and keeps nothing in browser storage", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const { handler, posts } = markServer([DUE]);
    render(<Toaster />);
    const { fetch } = renderApp("/crm/leads", SALES, crmServer(handler));
    await waitFor(() => expect(posts).toEqual(["f9"]));
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    await waitFor(() => expect(polls(fetch)).toHaveLength(2));
    expect(posts).toEqual(["f9"]);
    expect(setItem).not.toHaveBeenCalled();
  });
});
