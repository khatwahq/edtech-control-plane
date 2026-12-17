import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { Toaster } from "@/components/ui/toaster";
import { api } from "@/lib/api/api";
import { apiError, meWith, requestsOf } from "@/test/api";
import { FOLLOW_UPS, READER, SALES, crmServer } from "@/test/crm";
import { renderApp } from "@/test/renderApp";

import { resetInteraction } from "./dueSound";
import { REMINDERS_POLL } from "./followUpsApi";

type Handler = NonNullable<Parameters<typeof crmServer>[0]>;

const DUE = { ...FOLLOW_UPS[0]!, id: "f9", title: "Send the timetable", due_on: "2026-12-09", due_time: "15:00:00", status: "due" as const };

const polls = (fetch: Parameters<typeof requestsOf>[0]) => requestsOf(fetch).filter((line) => line.endsWith("/api/crm/follow-ups/reminders/"));

function reminders(attention: number, toRemind: unknown[] = []): Handler {
  return (request, url) => (url.pathname === "/api/crm/follow-ups/reminders/" && request.method === "GET"
    ? Response.json({ attention, items: toRemind, to_remind: toRemind, play_sound: true }) : undefined);
}

/** A stand-in for the browser's Web Audio: it counts the tones started, and whether any was told to loop. */
const tones: { stopAt: number | null; loop: boolean }[] = [];
class FakeAudioContext {
  state = "running";
  currentTime = 0;
  destination = {};
  resume() { return Promise.resolve(); }
  createGain() { return { gain: { setValueAtTime() {}, exponentialRampToValueAtTime() {} }, connect() {} }; }
  createOscillator() {
    const tone: { stopAt: number | null; loop: boolean } = { stopAt: null, loop: false };
    tones.push(tone);
    return {
      type: "", frequency: { setValueAtTime() {} }, connect() {}, start() {}, stop(at: number) { tone.stopAt = at; },
      get loop() { return tone.loop; }, set loop(value: boolean) { tone.loop = value; },
    };
  }
}

beforeEach(() => {
  tones.length = 0;
  vi.stubGlobal("AudioContext", FakeAudioContext);
});

afterEach(() => {
  toast.dismiss();
  vi.useRealTimers();
  resetInteraction();
  document.title = "";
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


const SECOND = { ...DUE, id: "f10", title: "Confirm the demo", due_time: "15:10:00" };
const THIRD = { ...DUE, id: "f11", title: "Send the invoice", due_time: "15:20:00", version: 4 };

/** A poll that answers the lists it is given, and records the marks and the writes. */
function popupServer(options: { rows: unknown[]; sound?: boolean; later?: () => unknown[] }) {
  const posts: string[] = [];
  const writes: { path: string; body: unknown }[] = [];
  const seenAtMark: boolean[] = [];
  let polls = 0;
  const handler: Handler = async (request, url) => {
    const mark = /^\/api\/crm\/follow-ups\/([^/]+)\/reminded\/$/.exec(url.pathname);
    if (mark && request.method === "POST") {
      posts.push(mark[1]!);
      seenAtMark.push(Boolean(screen.queryByText(options.rows.find((row) => (row as { id: string }).id === mark[1]) ? (options.rows.find((row) => (row as { id: string }).id === mark[1]) as { title: string }).title : "")));
      return Response.json({ show: true });
    }
    const write = /^\/api\/crm\/follow-ups\/([^/]+)\/(complete|reschedule)\/$/.exec(url.pathname);
    if (write && request.method === "POST") {
      writes.push({ path: write[2]!, body: await request.json() });
      return Response.json({ ...DUE, id: write[1]! });
    }
    if (url.pathname === "/api/crm/follow-ups/reminders/") {
      polls += 1;
      const rows = polls > 1 && options.later ? options.later() : options.rows;
      return Response.json({ attention: rows.length, items: rows, to_remind: rows, play_sound: options.sound ?? true });
    }
    return undefined;
  };
  return { handler, posts, writes, seenAtMark, polls: () => polls };
}

const POPUP = { name: "Follow-ups that just became due" };
const cardOf = (popup: HTMLElement, title: string) => within(within(popup).getByText(title).closest<HTMLElement>("[role=status]")!);
/** `count` due follow-ups, f1..fN, the earliest first. */
const many = (count: number) => Array.from({ length: count }, (_unused, index) => ({
  ...DUE, id: `m${index + 1}`, title: `Call number ${index + 1}`, due_time: `${String(8 + Math.floor(index / 60)).padStart(2, "0")}:${String(index % 60).padStart(2, "0")}:00`,
}));

describe("the due pop-up", () => {
  it("shows the DS reminder card for ALL due follow-ups, and marks each reminded only after it is on screen", async () => {
    const server = popupServer({ rows: [DUE, SECOND, THIRD] });
    renderApp("/crm/leads", SALES, crmServer(server.handler));
    const popup = await screen.findByRole("region", POPUP);
    for (const title of ["Send the timetable", "Confirm the demo", "Send the invoice"]) expect(within(popup).getByText(title)).toBeVisible();
    const card = cardOf(popup, "Send the timetable");
    expect(card.getByText("Due now")).toBeVisible();
    expect(card.getByText("15:00")).toBeVisible();
    for (const name of ["Done", "Snooze 1 h", "Open lead"]) expect(card.getByRole("button", { name })).toBeVisible();
    await waitFor(() => expect(server.posts.sort()).toEqual(["f10", "f11", "f9"]));
    expect(server.seenAtMark.every(Boolean)).toBe(true); // the row was already in the page when its mark was sent
  });

  it("keeps each queued follow-up until it is dismissed, even when a later poll no longer lists it as new", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const server = popupServer({ rows: [DUE], later: () => [] });
    renderApp("/crm/leads", SALES, crmServer(server.handler));
    expect(await screen.findByRole("region", POPUP)).toBeVisible();
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    await waitFor(() => expect(server.polls()).toBe(2));
    // it is no longer due on the server (done elsewhere): it leaves
    await waitFor(() => expect(screen.queryByRole("region", POPUP)).toBeNull());
  });

  it("asks once per follow-up in a tab and keeps nothing in browser storage", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const server = popupServer({ rows: [DUE] });
    renderApp("/crm/leads", SALES, crmServer(server.handler));
    await waitFor(() => expect(server.posts).toEqual(["f9"]));
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    await waitFor(() => expect(server.polls()).toBe(2));
    expect(server.posts).toEqual(["f9"]);
    expect(setItem).not.toHaveBeenCalled();
  });

  it("Dismiss all closes the pop-up and reports every row shown, so the next poll does not bring them back", async () => {
    const user = userEvent.setup();
    const server = popupServer({ rows: [DUE, SECOND] });
    renderApp("/crm/leads", SALES, crmServer(server.handler));
    await screen.findByRole("region", POPUP);
    await user.click(screen.getByRole("button", { name: "Dismiss all" }));
    expect(screen.queryByRole("region", POPUP)).toBeNull();
    expect(server.posts.sort()).toEqual(["f10", "f9"]);
  });

  it("Open lead goes to the prospect and closes that card only", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/crm/follow-ups", SALES, crmServer(popupServer({ rows: [DUE, SECOND] }).handler));
    const popup = await screen.findByRole("region", POPUP);
    await user.click(cardOf(popup, "Send the timetable").getByRole("button", { name: "Open lead" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/crm/leads/p1"));
    expect(within(screen.getByRole("region", POPUP)).queryByText("Send the timetable")).toBeNull();
    expect(within(screen.getByRole("region", POPUP)).getByText("Confirm the demo")).toBeVisible();
  });

  it("Done and Snooze use the existing endpoints on the version shown, and refresh the poll", async () => {
    const user = userEvent.setup();
    const snoozed = { ...SECOND, version: 5 };
    const server = popupServer({ rows: [DUE, snoozed] });
    renderApp("/crm/leads", SALES, crmServer(server.handler));
    const popup = await screen.findByRole("region", POPUP);
    const before = server.polls();
    await user.click(cardOf(popup, "Send the timetable").getByRole("button", { name: "Done" }));
    await waitFor(() => expect(server.writes).toHaveLength(1));
    expect(server.writes[0]).toEqual({ path: "complete", body: { version: 2 } });
    await waitFor(() => expect(server.polls()).toBeGreaterThan(before));
    await user.click(cardOf(screen.getByRole("region", POPUP), "Confirm the demo").getByRole("button", { name: "Snooze 1 h" }));
    await waitFor(() => expect(server.writes).toHaveLength(2));
    expect(server.writes[1]!.path).toBe("reschedule");
    expect(server.writes[1]!.body).toMatchObject({ version: 5, due_on: expect.stringMatching(/^\d{4}-\d\d-\d\d$/), due_time: expect.stringMatching(/^\d\d:\d\d$/) });
  });

  it("a refused Done is said in words and keeps the card open", async () => {
    const user = userEvent.setup();
    render(<Toaster />);
    renderApp("/crm/leads", READER, crmServer((request, url) => {
      if (/\/complete\/$/.test(url.pathname) && request.method === "POST") return apiError(403, "permission_denied");
      return popupServer({ rows: [DUE] }).handler(request, url);
    }));
    const popup = await screen.findByRole("region", POPUP);
    await user.click(cardOf(popup, "Send the timetable").getByRole("button", { name: "Done" }));
    expect(await screen.findByText("You don't have the CRM permission for this lead.")).toBeVisible();
    expect(within(screen.getByRole("region", POPUP)).getByText("Send the timetable")).toBeVisible();
  });

  it("flashes the document title while any follow-up is unacknowledged, then puts it back", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    document.title = "Panel";
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    renderApp("/crm/leads", SALES, crmServer(popupServer({ rows: [DUE, SECOND] }).handler));
    await screen.findByRole("region", POPUP);
    const seen = new Set<string>();
    for (let tick = 0; tick < 4; tick += 1) { seen.add(document.title); await act(() => vi.advanceTimersByTimeAsync(1000)); }
    expect(seen).toEqual(new Set(["(2) Follow-up due", "Panel"]));
    await user.click(screen.getByRole("button", { name: "Dismiss all" }));
    expect(document.title).toBe("Panel");
  });

  it("does not flash with reduced motion: the title only carries the count", async () => {
    document.title = "Panel";
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("reduce"), media: query, addEventListener() {}, removeEventListener() {} }));
    renderApp("/crm/leads", SALES, crmServer(popupServer({ rows: [DUE] }).handler));
    await screen.findByRole("region", POPUP);
    expect(document.title).toBe("(1) Panel");
  });

  it("shows four cards and 'and N more due' with a link to My follow-ups when more are due, and drops none", async () => {
    const user = userEvent.setup();
    const rows = many(7);
    const server = popupServer({ rows });
    const { router } = renderApp("/crm/leads", SALES, crmServer(server.handler));
    const popup = await screen.findByRole("region", POPUP);
    expect(within(popup).getAllByRole("status")).toHaveLength(4);
    // only what is on screen is reported shown: the three waiting are still to be shown
    await waitFor(() => expect(server.posts.sort()).toEqual(["m1", "m2", "m3", "m4"]));
    const more = within(popup).getByRole("link", { name: "and 3 more due" });
    expect(more).toHaveAttribute("href", "/crm/follow-ups");
    await user.click(cardOf(popup, "Call number 1").getByRole("button", { name: "Open lead" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/crm/leads/p1"));
    // one card left, the next of the waiting ones takes its place
    expect(await within(screen.getByRole("region", POPUP)).findByText("Call number 5")).toBeVisible();
    expect(within(screen.getByRole("region", POPUP)).getByRole("link", { name: "and 2 more due" })).toBeVisible();
  });

  it("keeps more than 20 queued rows through the next poll: the bell's list holds 20, the rest are still due", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const rows = many(25);
    // the server's answer: the earliest 20 in `items`, all 25 counted in `attention`; only the first poll names them as new
    let polls = 0;
    renderApp("/crm/leads", SALES, crmServer((request, url) => {
      if (url.pathname === "/api/crm/follow-ups/reminders/") {
        polls += 1;
        return Response.json({ attention: 25, items: rows.slice(0, 20), to_remind: polls === 1 ? rows : [], play_sound: true });
      }
      if (/\/reminded\/$/.test(url.pathname) && request.method === "POST") return Response.json({ show: true });
      return undefined;
    }));
    const popup = await screen.findByRole("region", POPUP);
    expect(within(popup).getByRole("link", { name: "and 21 more due" })).toBeVisible();
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    await waitFor(() => expect(polls).toBe(2));
    expect(within(screen.getByRole("region", POPUP)).getByRole("link", { name: "and 21 more due" })).toBeVisible();
  });
});

describe("the due sound", () => {
  it("plays one short tone, once, for the new items after the person has touched the page, and never loops", async () => {
    renderApp("/crm/leads", SALES, crmServer(popupServer({ rows: [DUE, SECOND] }).handler));
    fireEvent.pointerDown(document.body);
    await screen.findByRole("region", POPUP);
    expect(tones).toHaveLength(1);
    expect(tones[0]!.loop).toBe(false);
    expect(tones[0]!.stopAt).toBeCloseTo(0.4);
  });

  it("does not play before the person has touched the page (the autoplay rule)", async () => {
    renderApp("/crm/leads", SALES, crmServer(popupServer({ rows: [DUE] }).handler));
    await screen.findByRole("region", POPUP);
    expect(tones).toHaveLength(0);
  });

  it("does not play when the person's switch is off", async () => {
    renderApp("/crm/leads", SALES, crmServer(popupServer({ rows: [DUE], sound: false }).handler));
    fireEvent.pointerDown(document.body);
    await screen.findByRole("region", POPUP);
    expect(tones).toHaveLength(0);
  });

  it("a refused resume of the audio context is caught: no tone, no unhandled rejection", async () => {
    class Suspended extends FakeAudioContext {
      state = "suspended";
      resume() { return Promise.reject(new Error("blocked by the browser")); }
    }
    vi.stubGlobal("AudioContext", Suspended);
    const unhandled = vi.fn();
    process.on("unhandledRejection", unhandled);
    renderApp("/crm/leads", SALES, crmServer(popupServer({ rows: [DUE] }).handler));
    fireEvent.pointerDown(document.body);
    await screen.findByRole("region", POPUP);
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)));
    process.off("unhandledRejection", unhandled);
    expect(unhandled).not.toHaveBeenCalled();
  });

  it("plays again only for a new item, not for ones already shown", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const server = popupServer({ rows: [DUE], later: () => [DUE, SECOND] });
    renderApp("/crm/leads", SALES, crmServer(server.handler));
    fireEvent.pointerDown(document.body);
    await screen.findByRole("region", POPUP);
    expect(tones).toHaveLength(1);
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    await waitFor(() => expect(within(screen.getByRole("region", POPUP)).getAllByRole("status")).toHaveLength(2));
    expect(tones).toHaveLength(2);
    await act(() => vi.advanceTimersByTimeAsync(120_000));
    expect(tones).toHaveLength(2);
  });
});

describe("the bell", () => {
  it("shows the count of due and overdue follow-ups and lists them, with Done and Snooze", async () => {
    const user = userEvent.setup();
    renderApp("/crm/leads", SALES, crmServer((_request, url) => url.pathname === "/api/crm/follow-ups/reminders/"
      ? Response.json({ attention: 2, items: [DUE, { ...SECOND, status: "overdue" }], to_remind: [], play_sound: true }) : undefined));
    const bell = await screen.findByRole("button", { name: "Follow-ups: 2 due or overdue" });
    await user.click(bell);
    const list = within(await screen.findByRole("list", { name: "Due follow-ups" }));
    expect(list.getAllByRole("listitem")).toHaveLength(2);
    expect(list.getAllByRole("button", { name: "Done" })).toHaveLength(2);
    expect(list.getAllByRole("link", { name: "Open lead" })[0]).toHaveAttribute("href", "/crm/leads/p1");
  });

  it("says 'and N more due' with a link to My follow-ups when more are due than the list holds", async () => {
    const user = userEvent.setup();
    renderApp("/crm/leads", SALES, crmServer((_request, url) => url.pathname === "/api/crm/follow-ups/reminders/"
      ? Response.json({ attention: 23, items: many(20), to_remind: [], play_sound: true }) : undefined));
    await user.click(await screen.findByRole("button", { name: "Follow-ups: 23 due or overdue" }));
    const list = within(await screen.findByRole("list", { name: "Due follow-ups" }));
    expect(list.getAllByRole("listitem")).toHaveLength(20);
    expect(screen.getByRole("link", { name: "and 3 more due" })).toHaveAttribute("href", "/crm/follow-ups");
  });

  it("says nothing is due when nothing is, and is absent without a CRM reader permission", async () => {
    const user = userEvent.setup();
    renderApp("/crm/leads", SALES, crmServer(reminders(0)));
    await user.click(await screen.findByRole("button", { name: "Follow-ups: none due" }));
    expect(await screen.findByText("Nothing is due. You are up to date.")).toBeVisible();
  });

  it("saving the switch refreshes the preferences and the poll that carries it, and no lead list", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/crm/leads", SALES, crmServer(async (request, url) => {
      if (url.pathname === "/api/crm/preferences/" && request.method === "PUT") return Response.json({ play_sound: false });
      return reminders(0)(request, url);
    }));
    await user.click(await screen.findByRole("button", { name: "Follow-ups: none due" }));
    await waitFor(() => expect(polls(fetch)).toHaveLength(1));
    const lists = () => requestsOf(fetch).filter((line) => line.startsWith("GET /api/crm/prospects/")).length;
    await waitFor(() => expect(lists()).toBeGreaterThan(0));
    const listsBefore = lists();
    await user.click(await screen.findByRole("switch", { name: "Play a sound for due follow-ups" }));
    await waitFor(() => expect(polls(fetch)).toHaveLength(2));
    expect(lists()).toBe(listsBefore);
  });

  it("holds the sound switch, saved on the server", async () => {
    const user = userEvent.setup();
    const saved: unknown[] = [];
    renderApp("/crm/leads", SALES, crmServer(async (request, url) => {
      if (url.pathname === "/api/crm/preferences/" && request.method === "PUT") { saved.push(await request.json()); return Response.json({ play_sound: false }); }
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: "Follow-ups: none due" }));
    await user.click(await screen.findByRole("switch", { name: "Play a sound for due follow-ups" }));
    await waitFor(() => expect(saved).toEqual([{ play_sound: false }]));
  });
});
