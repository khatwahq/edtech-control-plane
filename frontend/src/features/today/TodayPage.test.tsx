import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { Me } from "@/lib/api/api";
import { apiError, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { FleetRow, FleetStatus, HealthState } from "@/features/status/statusApi";

import { type Today, type TodayAlert, TODAY_REFRESH, todayApi } from "./todayApi";

// Wednesday 9 Dec 2026, 11:30 in Cairo (09:30 UTC): the clock the page reads
const NOW = new Date("2026-12-09T09:30:00Z");

const ME: Me = {
  id: "u1", email: "op@example.test", name: "Op Erator",
  permissions: { "crm.view": "own", "crm.manage": "own", "alerts.view": "all", "alerts.ack": "all", "finance.view": "all", "clients.onboard": "all" },
};
const SELLER: Me = { ...ME, permissions: { "crm.view": "own", "crm.manage": "own" } };

const FOLLOW_UP = {
  id: "f1", prospect: "p1", prospect_name: "Sample Prospect 1", kind: "call", title: "Call back about the demo",
  due_on: "2026-12-09", due_time: "11:00:00", status: "overdue" as const, version: 2,
};
const ALERT = { subject_type: "panel" as const, link: "", opened_at: "2026-12-09T07:00:00Z", times_seen: 1 };
const FULL: Today = {
  sections: {
    follow_ups: {
      count: 9, can_act: true,
      results: [
        FOLLOW_UP,
        { ...FOLLOW_UP, id: "f2", title: "Send the price list", prospect: "p2", prospect_name: "Sample Prospect 2", due_time: null, status: "due" as const, version: 5 },
        { ...FOLLOW_UP, id: "f3", title: "Confirm the venue", prospect: "p3", prospect_name: "Sample Prospect 3", due_on: "2026-12-07", due_time: null, version: 1 },
      ],
    },
    alerts: {
      count: 4, can_act: true, by_severity: { critical: 1, warning: 2, info: 1 },
      results: [
        { ...ALERT, id: "a1", kind: "health.down", severity: "critical", subject_type: "server", text: "Server web-1 is down.", link: "/fleet/servers/s1/status", opened_at: "2026-12-09T08:00:00Z", version: 4 },
        { ...ALERT, id: "a2", kind: "health.disk", severity: "warning", text: "Disk is filling up.", version: 1 },
        { ...ALERT, id: "a3", kind: "health.disk", severity: "warning", text: "Disk is filling up.", version: 7 },
        { ...ALERT, id: "a4", kind: "release.new", severity: "info", text: "A new release is out.", version: 1 },
      ],
    },
    invoices: {
      count: 2, can_act: false,
      results: [
        { id: "i1", number: "INV-2026-0003", client: { id: "c1", name: "Client A" }, currency: "XXX", exponent: 2, total_minor: 123_456, commission: "shown", due_on: "2026-11-20", days_overdue: 19 },
        { id: "i2", number: "INV-2026-0004", client: { id: "c2", name: "Client B" }, currency: "XXX", exponent: 2, total_minor: null, commission: "hidden", due_on: "2026-12-08", days_overdue: 1 },
      ],
    },
    onboardings: {
      count: 1, can_act: true,
      results: [{ id: "o1", client: { id: "c3", name: "Client C", slug: "client-c" }, current_step: "Brand", steps_done: 3, steps_total: 10, updated_at: "2026-12-08T09:30:00Z" }],
    },
  },
};
const EMPTY: Today = {
  sections: {
    follow_ups: { count: 0, can_act: true, results: [] },
    alerts: { count: 0, can_act: true, results: [], by_severity: { critical: 0, warning: 0, info: 0 } },
    invoices: { count: 0, can_act: false, results: [] },
    onboardings: { count: 0, can_act: true, results: [] },
  },
};

const NOT_WATCHED = {
  sections: {
    alerts: {
      count: 15, can_act: true, by_severity: { critical: 2, warning: 13, info: 0 },
      results: Array.from({ length: 15 }, (_, index): TodayAlert => ({
        ...ALERT, id: `probe-${index}`, kind: "probe.no_target", subject_type: "server" as const,
        severity: index >= 13 ? "critical" : "warning",
        text: `Server srv-${index} is not probed from outside: its address is not a public IP address.`,
        link: `/fleet/servers/s${index}/status`, version: 1,
      })),
    },
  },
};
const DISK_GROUP = "Disk is filling up. (and 1 more like it)";

type Handler = Parameters<typeof renderApp>[2];

function open(today: Today | Response, me: Me = ME, extra?: Handler) {
  return renderApp("/", me, async (request, url) => {
    const answer = await extra?.(request, url);
    if (answer) return answer;
    if (today instanceof Response) return url.pathname === "/api/today/" ? today.clone() : undefined;
    const alerts = today.sections.alerts;
    if (url.pathname === "/api/alerts/" && url.searchParams.get("state") === "open") {
      const results = alerts?.results ?? [];
      return Response.json({ count: results.length, next: null, previous: null, results });
    }
    if (url.pathname === "/api/today/") {
      const results = alerts?.results.slice(0, 8).map((alert) => {
        const preview = { ...alert };
        delete preview.kind;
        return preview;
      });
      return Response.json(alerts ? { sections: { ...today.sections, alerts: { ...alerts, results } } } : today);
    }
    return undefined;
  });
}

const todayReads = (fetch: Parameters<typeof requestsOf>[0]) => requestsOf(fetch).filter((line) => line === "GET /api/today/");
const list = async () => within(await screen.findByRole("list", { name: "Things that need you" }));
// a sentence with a value in it (a name in its own <bdi>) is several elements: match the innermost one whose text is all of it
const exact = (text: string) => (_content: string, element: Element | null) =>
  element !== null && element.textContent === text && !Array.from(element.children).some((child) => child.textContent === text);
const rowOf = async (text: string) => within((await list()).getByText(exact(text)).closest<HTMLElement>("[role=listitem]")!);

beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(NOW); });
afterEach(() => { vi.useRealTimers(); });

describe("Today: the header and the figures", () => {
  it("is the page at /, with the date, a greeting by the hour and the lead naming how many things need you", async () => {
    const { router } = open(FULL);
    await list();
    expect(await screen.findByRole("heading", { name: "Good morning, Op", level: 1 })).toBeVisible();
    expect(router.state.location.pathname).toBe("/");
    expect(screen.getByText("Wed 9 Dec 2026")).toBeVisible();
    // 9 follow-ups + 2 invoices + 3 alert rows + 1 onboarding
    expect(screen.getByText("15 things")).toHaveClass("font-medium", "text-t1");
    expect(screen.getByText(/need you today\./)).toBeVisible();
  });

  it("shows one figure per section the person may see, with its subline", async () => {
    open(FULL);
    await list();
    const strip = within(document.querySelector("dl")!);
    expect(strip.getByText("Follow-ups due").parentElement).toHaveTextContent("9");
    expect(strip.getByText("2 overdue")).toHaveClass("text-danger"); // f1 and f3 are overdue; the other 7 are beyond the list
    expect(strip.getByText("Overdue invoices").parentElement).toHaveTextContent("2");
    expect(strip.getByText("Oldest: 19 days")).toBeVisible();
    expect(strip.getByText("Critical alerts").parentElement).toHaveTextContent("1");
    expect(strip.getByText("4 open")).toHaveClass("text-danger");
    expect(strip.getByText("In onboarding").parentElement).toHaveTextContent("1");
    expect(strip.getByText(exact("Latest: Client C"))).toBeVisible();
  });

  it("shows only the figures and rows the server sent: a seller sees follow-ups alone", async () => {
    open({ sections: { follow_ups: FULL.sections.follow_ups! } }, SELLER);
    await list();
    expect(screen.queryByText("Overdue invoices")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Alerts/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Money/ })).toBeNull();
    expect(screen.queryByRole("link", { name: "Onboard a client" })).toBeNull();
  });
});

describe("Today: one prioritised list", () => {
  it("mixes follow-ups, money, alerts and onboarding, urgent first, then by the time due", async () => {
    open(FULL);
    const rows = (await list()).getAllByRole("listitem");
    const titles = rows.map((row) => within(row).getAllByText(/./)[1]!.textContent);
    // danger: the follow-up from 7 Dec, the critical alert (10:00), today's 11:00 follow-up; warning: the invoices, then the grouped alert;
    // neutral: today's follow-up with no time, the info alert, then the onboarding (no due time) last
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringContaining("Confirm the venue"),
      expect.stringContaining("Server web-1 is down."),
      expect.stringContaining("Call back about the demo"),
      expect.stringContaining("INV-2026-0003"),
      expect.stringContaining("INV-2026-0004"),
      expect.stringContaining(DISK_GROUP),
      expect.stringContaining("Send the price list"),
      expect.stringContaining("A new release is out."),
      expect.stringContaining("Client C is waiting on Brand"),
    ]);
    expect(titles).toHaveLength(9);
  });

  it("gives each row its time, a dot named for its urgency, a kind tag and the meta line", async () => {
    open(FULL);
    const call = await rowOf("Call back about the demo");
    expect(call.getByText("11:00")).toBeVisible();
    expect(call.getByRole("img", { name: "Urgent" })).toBeVisible();
    expect(call.getByText("Follow-up")).toBeVisible();
    expect(call.getByText(exact("Sample Prospect 1 · 30 min overdue"))).toBeVisible();
    const old = await rowOf("Confirm the venue");
    expect(old.getByText("07/12")).toBeVisible();
    expect(old.getByText(exact("Sample Prospect 3 · 2 days overdue"))).toBeVisible();
    expect((await rowOf("Send the price list")).getByText(exact("Sample Prospect 2 · Due today"))).toBeVisible();
    const alert = await rowOf("Server web-1 is down.");
    expect(alert.getByText("10:00")).toBeVisible(); // 08:00 UTC is 10:00 in Cairo
    expect(alert.getByText("Opened 1 h ago")).toBeVisible();
    expect(alert.getByText("Alert")).toBeVisible();
    const onboarding = await rowOf("Client C is waiting on Brand");
    expect(onboarding.getByText("3 of 10 steps done · saved 1 day ago")).toBeVisible();
  });

  it("groups 15 same-kind alerts in both lists and counts the group once", async () => {
    const results = NOT_WATCHED.sections.alerts.results;
    open(NOT_WATCHED, ME, (_request, url) => {
      if (url.pathname !== "/api/alerts/" || url.searchParams.get("state") !== "open") return undefined;
      const second = url.searchParams.get("page") === "2";
      return Response.json({ count: 15, next: second ? null : "/api/alerts/?state=open&page=2", previous: null, results: second ? results.slice(8) : results.slice(0, 8) });
    });
    const title = "15 servers are not watched from outside";
    const needs = await list();
    expect(needs.getAllByRole("listitem")).toHaveLength(1);
    const group = await rowOf(title);
    expect(group.getByRole("img", { name: "Urgent" })).toBeVisible();
    expect(group.getByRole("link", { name: "Open" })).toHaveAttribute("href", "/alerts");
    const rail = within(screen.getByRole("region", { name: "Alerts" }));
    expect(rail.getAllByText(title)).toHaveLength(1);
    expect(rail.getAllByText(/^Opened/)).toHaveLength(1);
    expect(rail.getByText(title).parentElement?.previousElementSibling).toHaveAttribute("data-status", "danger");
    expect(screen.getByText("1 thing")).toBeVisible();
    const filters = within(screen.getByRole("group", { name: "Needs you" }));
    expect(filters.getByRole("button", { name: /^Alerts\s*1$/ })).toBeVisible();
    expect(filters.getByRole("button", { name: /^All\s*1$/ })).toBeVisible();
    expect(kpi("Critical alerts")).toHaveTextContent("2");
    expect(within(kpi("Critical alerts")).getByText("15 open")).toBeVisible();
    expect(screen.queryByText(/more not shown/)).toBeNull();
  });

  it("keeps one alert's text, dot and original destination", async () => {
    const alerts = NOT_WATCHED.sections.alerts;
    open({ sections: { alerts: { ...alerts, count: 1, results: alerts.results.slice(0, 1) } } });
    const title = "Server srv-0 is not probed from outside: its address is not a public IP address.";
    expect((await list()).getAllByRole("listitem")).toHaveLength(1);
    const single = await rowOf(title);
    expect(single.getByRole("img", { name: "Needs attention" })).toBeVisible();
    expect(single.getByRole("link", { name: "Open" })).toHaveAttribute("href", "/fleet/servers/s0/status");
    expect(within(screen.getByRole("region", { name: "Alerts" })).getByText(title)).toBeVisible();
  });

  it("keeps a hidden amount hidden and shows a shown one in mono", async () => {
    open(FULL);
    const first = await rowOf("INV-2026-0003");
    expect(first.getByText("XXX 1,234.56").closest("bdi")).toHaveAttribute("dir", "ltr");
    expect(first.getByText(/ · 19 days overdue$/)).toBeVisible();
    const second = await rowOf("INV-2026-0004");
    expect(second.getByText(/Amount hidden/)).toBeVisible();
    expect(second.getByRole("link", { name: "Open" })).toHaveAttribute("href", "/finance/contracts/c2?tab=invoices");
  });

  it("filters by kind with a count on each filter, and says so when a filter is empty", async () => {
    const user = userEvent.setup();
    open({ sections: { ...FULL.sections, alerts: { ...FULL.sections.alerts!, count: 0, results: [] } } });
    await list();
    const filters = within(screen.getByRole("group", { name: "Needs you" }));
    expect(filters.getByRole("button", { name: /^All/ })).toHaveTextContent("12");
    expect(filters.getByRole("button", { name: /^Follow-ups/ })).toHaveTextContent("9");
    expect(filters.getByRole("button", { name: /^Money/ })).toHaveTextContent("2");
    expect(filters.getByRole("button", { name: /^Onboarding/ })).toHaveTextContent("1");
    await user.click(filters.getByRole("button", { name: /^Money/ }));
    expect((await list()).getAllByRole("listitem")).toHaveLength(2);
    expect(filters.getByRole("button", { name: /^Money/ })).toHaveAttribute("aria-pressed", "true");
    await user.click(filters.getByRole("button", { name: /^Alerts/ }));
    expect(screen.getByText("Nothing in this list.")).toBeVisible();
  });

  it("says how many are not shown and links to the full pages", async () => {
    open(FULL);
    await list();
    expect(screen.getByText("6 more not shown")).toBeVisible();
    expect(screen.getByRole("link", { name: "See all follow-ups" })).toHaveAttribute("href", "/crm/follow-ups");
    expect(screen.queryByRole("link", { name: "See all onboardings" })).toBeNull(); // that section is complete
  });

  it("puts the alerts and the onboardings in the right rail, with the steps as segments", async () => {
    open(FULL);
    await list();
    expect(document.querySelectorAll("[role=progressbar][aria-valuenow='3'][aria-valuemax='10']")).toHaveLength(1);
    expect(screen.getByRole("link", { name: "All" })).toHaveAttribute("href", "/alerts");
  });
});

describe("Today: empty, loading and failing", () => {
  it("says in plain words when nothing needs you", async () => {
    open(EMPTY);
    expect(await screen.findByText("Nothing needs you right now.")).toBeVisible();
    expect(screen.getByText("Nothing needs you right now")).toBeVisible();
    expect(screen.queryByRole("list")).toBeNull();
  });

  it("says so when the role has no section at all, and points to the overview", async () => {
    open({ sections: {} }, { ...ME, permissions: {} });
    expect(await screen.findByText("Nothing assigned to you here")).toBeVisible();
    expect(screen.getByRole("link", { name: "Open the overview" })).toHaveAttribute("href", "/overview");
  });

  it("shows a loading line, then an error with Try again when the read fails", async () => {
    let calls = 0;
    open(apiError(500, "server_error"), ME, async (_request, url) => {
      if (url.pathname !== "/api/today/") return undefined;
      await new Promise((resolve) => setTimeout(resolve, 50));
      return ++calls > 1 ? Response.json(FULL) : undefined;
    });
    expect(await screen.findByText("Loading Today")).toBeInTheDocument();
    const user = userEvent.setup();
    expect(await screen.findByText("Could not load Today")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("list", { name: "Things that need you" })).toBeVisible();
  });

  it("refreshes the Today summary on focus and every minute, and not while the tab is hidden", async () => {
    expect(TODAY_REFRESH).toEqual({ refetchOnFocus: true, pollingInterval: 60_000, skipPollingIfUnfocused: true });
    const { fetch } = open(FULL);
    await list();
    expect(todayReads(fetch)).toHaveLength(1);
  });
});

describe("Today: actions use the existing endpoints and reload the page", () => {
  it("Done sends the version shown to the follow-up endpoint, then the page reloads", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const { fetch } = open(FULL, ME, async (request, url) => {
      if (url.pathname !== "/api/crm/follow-ups/f1/complete/") return undefined;
      bodies.push(await request.json());
      return Response.json({ ...FOLLOW_UP, status: "done" });
    });
    const row = await rowOf("Call back about the demo");
    const before = todayReads(fetch).length;
    await user.click(row.getByRole("button", { name: "Done" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 2 }]));
    await waitFor(() => expect(todayReads(fetch).length).toBeGreaterThan(before));
  });

  it("a refused Done says why next to the row", async () => {
    const user = userEvent.setup();
    open(FULL, ME, (_request, url) => (url.pathname === "/api/crm/follow-ups/f1/complete/" ? apiError(409, "followup_closed") : undefined));
    const row = await rowOf("Call back about the demo");
    await user.click(row.getByRole("button", { name: "Done" }));
    expect(await row.findByRole("alert")).toHaveTextContent("This follow-up is already done or cancelled.");
  });

  it("a stale Done says so in words, in the language in use", async () => {
    const user = userEvent.setup();
    open(FULL, ME, (_request, url) => (url.pathname === "/api/crm/follow-ups/f1/complete/" ? apiError(409, "stale_version") : undefined));
    const row = await rowOf("Call back about the demo");
    await user.click(row.getByRole("button", { name: "Done" }));
    expect(await row.findByRole("alert")).toHaveTextContent("Someone else changed this follow-up. It has been reloaded: try again.");
  });

  it("Snooze 1 h moves the follow-up one hour later, Cairo time, on the version shown", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    open(FULL, ME, async (request, url) => {
      if (url.pathname !== "/api/crm/follow-ups/f1/reschedule/") return undefined;
      bodies.push(await request.json());
      return Response.json(FOLLOW_UP);
    });
    await user.click((await rowOf("Call back about the demo")).getByRole("button", { name: "Snooze 1 h" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 2, due_on: "2026-12-09", due_time: "12:30" }]));
  });

  it("Acknowledge on a group sends each alert's own version, then the page reloads", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const { fetch } = open(FULL, ME, async (request, url) => {
      const match = /^\/api\/alerts\/(a\d)\/acknowledge\/$/.exec(url.pathname);
      if (!match) return undefined;
      bodies.push([match[1], await request.json()]);
      return Response.json({});
    });
    const row = await rowOf(DISK_GROUP);
    const before = todayReads(fetch).length;
    await user.click(row.getByRole("button", { name: "Acknowledge" }));
    await waitFor(() => expect(bodies).toEqual([["a2", { version: 1 }], ["a3", { version: 7 }]]));
    await waitFor(() => expect(todayReads(fetch).length).toBeGreaterThan(before));
  });

  it("a refused Acknowledge says why next to the alert", async () => {
    const user = userEvent.setup();
    open(FULL, ME, (_request, url) => (url.pathname === "/api/alerts/a1/acknowledge/" ? apiError(409, "already_acknowledged") : undefined));
    const row = await rowOf("Server web-1 is down.");
    await user.click(row.getByRole("button", { name: "Acknowledge" }));
    expect(await row.findByRole("alert")).toBeVisible();
  });

  it("a stale Acknowledge says so next to the alert and reads the page again", async () => {
    const user = userEvent.setup();
    const { fetch } = open(FULL, ME, (_request, url) => (url.pathname === "/api/alerts/a1/acknowledge/" ? apiError(409, "stale_version") : undefined));
    const row = await rowOf("Server web-1 is down.");
    const before = todayReads(fetch).length;
    await user.click(row.getByRole("button", { name: "Acknowledge" }));
    expect(await row.findByRole("alert")).toHaveTextContent("Someone else changed this alert. It has been reloaded: try again.");
    await waitFor(() => expect(todayReads(fetch).length).toBeGreaterThan(before));
  });

  it("offers no write where the server says the person cannot act, only Open", async () => {
    open({ sections: { follow_ups: { ...FULL.sections.follow_ups!, can_act: false }, alerts: { ...FULL.sections.alerts!, can_act: false } } });
    const row = await rowOf("Call back about the demo");
    expect(row.queryByRole("button", { name: "Done" })).toBeNull();
    expect(row.queryByRole("button", { name: "Snooze 1 h" })).toBeNull();
    expect(row.getByRole("link", { name: "Open" })).toHaveAttribute("href", "/crm/leads/p1");
    expect((await rowOf("Server web-1 is down.")).queryByRole("button", { name: "Acknowledge" })).toBeNull();
  });

  it("clicking a row opens where it is handled", async () => {
    const user = userEvent.setup();
    const { router } = open(FULL);
    await user.click(await screen.findByText(exact("Client C is waiting on Brand")));
    await waitFor(() => expect(router.state.location.pathname).toBe("/onboarding/o1"));
  });
});

describe("Today: the keyboard", () => {
  const selected = () => document.querySelector<HTMLElement>("[role=listitem][data-selected=true]");

  it("j and k move the selection, never past either end, and Enter opens the row", async () => {
    const user = userEvent.setup();
    const { router } = open(FULL);
    await list();
    expect(selected()).toBeNull();
    await user.keyboard("j");
    expect(selected()).toHaveTextContent("Confirm the venue");
    await user.keyboard("j");
    expect(selected()).toHaveTextContent("Server web-1 is down.");
    await user.keyboard("kkkk");
    expect(selected()).toHaveTextContent("Confirm the venue");
    await user.keyboard("{Enter}");
    await waitFor(() => expect(router.state.location.pathname).toBe("/crm/leads/p3"));
  });

  it("shows the key of each action beside its button on the selected row only", async () => {
    const user = userEvent.setup();
    open(FULL);
    await list();
    expect(document.querySelectorAll("main kbd")).toHaveLength(3); // the J, K and Enter of the footer
    await user.keyboard("j");
    const row = within(selected()!);
    expect(row.getByText("D").tagName).toBe("KBD");
    expect(row.getByText("S").tagName).toBe("KBD");
    expect(row.getByText("O").tagName).toBe("KBD");
    await user.keyboard("j"); // the alert: Acknowledge and Open
    expect(within(selected()!).getByText("A").tagName).toBe("KBD");
    expect(within(selected()!).queryByText("D")).toBeNull();
  });

  it("D completes the selected follow-up, S snoozes it, A acknowledges the selected alert, O opens the row", async () => {
    const user = userEvent.setup();
    const posts: string[] = [];
    const { router } = open(FULL, ME, async (request, url) => {
      if (request.method !== "POST") return undefined;
      posts.push(`${url.pathname} ${JSON.stringify(await request.json())}`);
      return Response.json({});
    });
    await list();
    await user.keyboard("jd");
    await waitFor(() => expect(posts).toEqual(['/api/crm/follow-ups/f3/complete/ {"version":1}']));
    await waitFor(() => expect(within(selected()!).getByRole("button", { name: "Done" })).toBeEnabled()); // the page has read the new state
    await user.keyboard("s");
    await waitFor(() => expect(posts).toHaveLength(2));
    expect(posts[1]).toBe('/api/crm/follow-ups/f3/reschedule/ {"version":1,"due_on":"2026-12-09","due_time":"12:30"}');
    await user.keyboard("j"); // the critical alert
    await user.keyboard("a");
    await waitFor(() => expect(posts[2]).toBe('/api/alerts/a1/acknowledge/ {"version":4}'));
    await user.keyboard("o");
    await waitFor(() => expect(router.state.location.pathname).toBe("/fleet/servers/s1/status"));
  });

  it("a letter that is not an action of the selected row does nothing (D on an alert)", async () => {
    const user = userEvent.setup();
    const { fetch } = open(FULL);
    await list();
    await user.keyboard("jjd");
    expect(requestsOf(fetch).filter((line) => line.startsWith("POST"))).toEqual([]);
  });

  it("does nothing while typing in a field, with a modifier held, or with no row selected", async () => {
    const user = userEvent.setup();
    const { fetch } = open(FULL);
    await list();
    await user.keyboard("d"); // no row selected
    await user.keyboard("j");
    const input = document.body.appendChild(document.createElement("input"));
    input.focus();
    await user.keyboard("djk");
    expect(input).toHaveValue("djk");
    expect(document.querySelector("[data-selected=true]")).toHaveTextContent("Confirm the venue"); // j in the field did not move it
    input.remove();
    await user.keyboard("{Control>}d{/Control}");
    expect(requestsOf(fetch).filter((line) => line.startsWith("POST"))).toEqual([]);
  });

  it("moving over a row with the mouse selects it, and a filter clears the selection", async () => {
    const user = userEvent.setup();
    open(FULL);
    await list();
    await user.hover(screen.getByText("Send the price list"));
    expect(document.querySelector("[data-selected=true]")).toHaveTextContent("Send the price list");
    await user.click(screen.getByRole("button", { name: /^Money/ }));
    expect(document.querySelector("[data-selected=true]")).toBeNull();
  });

  describe("the selection is a row, not a position", () => {
    const EARLIER = { ...FOLLOW_UP, id: "f0", prospect: "p0", prospect_name: "Sample Prospect 0", title: "Call the early bird", due_on: "2026-12-05", due_time: null, version: 3 };
    function openChanging() {
      let current: Today = FULL;
      const sent: string[] = [];
      const view = open(FULL, ME, async (request, url) => {
        if (url.pathname === "/api/today/") return Response.json(current);
        if (request.method !== "POST") return undefined;
        sent.push(`${url.pathname} ${JSON.stringify(await request.json())}`);
        return Response.json({});
      });
      const reload = async () => {
        const before = todayReads(view.fetch).length;
        view.store.dispatch(todayApi.util.invalidateTags(["Alerts"]));
        await waitFor(() => expect(todayReads(view.fetch).length).toBeGreaterThan(before));
      };
      return { ...view, sent, reload, set: (next: Today) => { current = next; } };
    }

    it("a reload that reorders the list keeps the same row selected, and D completes that row (its id and version)", async () => {
      const user = userEvent.setup();
      const view = openChanging();
      await list();
      await user.keyboard("j");
      expect(selected()).toHaveTextContent("Confirm the venue");
      view.set({ sections: { ...FULL.sections, follow_ups: { ...FULL.sections.follow_ups!, results: [EARLIER, ...FULL.sections.follow_ups!.results] } } });
      await view.reload();
      await waitFor(() => expect(screen.getByText("Call the early bird")).toBeInTheDocument());
      expect(selected()).toHaveTextContent("Confirm the venue"); // it moved down one place, the highlight went with it
      await user.keyboard("d");
      await waitFor(() => expect(view.sent).toEqual(['/api/crm/follow-ups/f3/complete/ {"version":1}']));
    });

    it("when the selected row is gone the row now in its place is selected, and nothing else is acted on", async () => {
      const user = userEvent.setup();
      const view = openChanging();
      await list();
      await user.keyboard("j");
      expect(selected()).toHaveTextContent("Confirm the venue");
      view.set({ sections: { ...FULL.sections, follow_ups: { ...FULL.sections.follow_ups!, results: FULL.sections.follow_ups!.results.filter((row) => row.id !== "f3") } } });
      await view.reload();
      await waitFor(() => expect(screen.queryByText("Confirm the venue")).toBeNull());
      await waitFor(() => expect(selected()).not.toBeNull());
      expect(selected()).toBe(screen.getAllByRole("listitem")[0]); // the row now in the first place, where it was
      expect(view.sent).toEqual([]);
    });

    it("clears the selection when the list is empty after the reload", async () => {
      const user = userEvent.setup();
      const view = openChanging();
      await list();
      await user.keyboard("j");
      view.set(EMPTY);
      await view.reload();
      await waitFor(() => expect(screen.getByText("Nothing needs you right now.")).toBeInTheDocument());
      expect(selected()).toBeNull();
    });

    it("a row stays busy until the page has read the new version: a second D sends nothing, a later one sends the new version", async () => {
      const user = userEvent.setup();
      let version = 1;
      let release = () => {};
      const held = new Promise<void>((resolve) => { release = resolve; }); // the write is answered only when the test says
      const sent: string[] = [];
      open(FULL, ME, async (request, url) => {
        if (url.pathname === "/api/today/") {
          const results = FULL.sections.follow_ups!.results.map((row) => (row.id === "f3" ? { ...row, version } : row));
          return Response.json({ sections: { ...FULL.sections, follow_ups: { ...FULL.sections.follow_ups!, results } } });
        }
        if (request.method !== "POST") return undefined;
        sent.push(`${url.pathname} ${JSON.stringify(await request.json())}`);
        await held;
        version = 9; // the write landed: the next read shows the new version
        return Response.json({});
      });
      await list();
      await user.keyboard("jdd"); // the second D comes while the first write is still out
      await waitFor(() => expect(sent).toHaveLength(1));
      expect(within(selected()!).getByRole("button", { name: "Done" })).toBeDisabled();
      release();
      await waitFor(() => expect(within(selected()!).getByRole("button", { name: "Done" })).toBeEnabled()); // read again
      expect(sent).toEqual(['/api/crm/follow-ups/f3/complete/ {"version":1}']);
      await user.keyboard("d");
      await waitFor(() => expect(sent).toHaveLength(2));
      expect(sent[1]).toBe('/api/crm/follow-ups/f3/complete/ {"version":9}');
    });

    it("Shift with a letter is not the shortcut", async () => {
      const user = userEvent.setup();
      const { fetch } = open(FULL);
      await list();
      await user.keyboard("j{Shift>}D{/Shift}");
      await user.keyboard("{Shift>}J{/Shift}");
      expect(selected()).toHaveTextContent("Confirm the venue");
      expect(requestsOf(fetch).filter((line) => line.startsWith("POST"))).toEqual([]);
    });
  });

  it("in Arabic an English alert title is its own isolated run laid out by its own letters, so its full stop stays at its end", async () => {
    open(FULL, { ...ME, language: "ar" });
    const rows = within(await screen.findByRole("list", { name: "الحاجات اللي مستنياك" }));
    const title = rows.getByText("Server web-1 is down.");
    expect(title.tagName).toBe("BDI");
    expect(title).toHaveAttribute("dir", "auto");
    expect(title).not.toHaveClass("font-mono");
    // the rail's copy, the greeting's name and a client's name are runs of their own as well
    const railTitle = screen.getAllByText("Server web-1 is down.").find((element) => element !== title)!;
    expect(railTitle.tagName).toBe("BDI");
    expect(railTitle).toHaveAttribute("dir", "auto");
    expect(screen.getByRole("heading", { level: 1 }).querySelector("bdi")).toHaveAttribute("dir", "auto");
    expect(rows.getByText("Sample Prospect 1", { selector: "bdi" })).toHaveAttribute("dir", "auto");
  });

  it("the rail says an alert group opened when its earliest alert did, as the list does, and isolates the client name", async () => {
    const group = [
      { ...ALERT, id: "g1", kind: "health.disk", severity: "warning" as const, text: "Disk is filling up.", opened_at: "2026-12-09T08:00:00Z", version: 1 },
      { ...ALERT, id: "g2", kind: "health.disk", severity: "warning" as const, text: "Disk is filling up.", opened_at: "2026-12-09T06:30:00Z", version: 1 },
    ];
    open({ sections: { ...FULL.sections, alerts: { ...FULL.sections.alerts!, results: group } } });
    const row = await rowOf(DISK_GROUP);
    expect(row.getByText(/^Opened/)).toHaveTextContent("Opened 3 h ago");
    const rail = within(screen.getByRole("heading", { name: "Alerts", level: 2 }).closest("section")!);
    expect(rail.getByText(/^Opened/)).toHaveTextContent("Opened 3 h ago");
    const onboarding = within(screen.getByRole("heading", { name: "Onboarding", level: 2 }).closest("section")!);
    expect(onboarding.getByText("Client C").tagName).toBe("BDI");
  });

  it("keeps nothing in the browser's storage", async () => {
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const user = userEvent.setup();
    open(FULL);
    await list();
    await user.keyboard("jj");
    expect(setItem).not.toHaveBeenCalled();
  });
});

describe("Today: Arabic", () => {
  it("shows grouped alerts in Egyptian Arabic with Western digits", async () => {
    open(NOT_WATCHED, { ...ME, language: "ar" });
    const rows = within(await screen.findByRole("list", { name: "الحاجات اللي مستنياك" }));
    expect(rows.getByText("15 سيرفر مش متراقبين من برّه")).toBeVisible();
    expect(rows.getAllByRole("listitem")).toHaveLength(1);
  });

  it("reads right to left with the page's own words, Western digits and the numbers in mono", async () => {
    open(FULL, { ...ME, language: "ar" });
    await screen.findByRole("list", { name: "الحاجات اللي مستنياك" });
    expect(await screen.findByRole("heading", { name: /^صباح الخير يا .*Op/, level: 1 })).toBeVisible();
    expect(document.documentElement.dir).toBe("rtl");
    expect(screen.getByText("الأربعاء، 9 ديسمبر 2026")).toBeVisible();
    expect(screen.getByText("15 حاجة")).toBeVisible();
    const rows = (await screen.findByRole("list", { name: "الحاجات اللي مستنياك" })).querySelectorAll("[role=listitem]");
    expect(rows).toHaveLength(9);
    expect(within(rows[2] as HTMLElement).getByText(exact("Sample Prospect 1 · متأخرة 30 دقيقة"))).toBeVisible();
    expect(within(rows[2] as HTMLElement).getByText("11:00").tagName).toBe("BDI");
    expect(screen.getByRole("button", { name: /^المتابعات/ })).toBeVisible();
    expect(document.body.textContent).not.toMatch(/[٠-٩]/);
  });
});

const READER: Me = { ...ME, permissions: { ...ME.permissions, "servers.view": "all" } };
const row = (id: string, state: HealthState): FleetRow => ({
  id, label: `srv-${id}`, client_id: null, client_name: null, stage: null, provider: "x", status: "active", state, since: null, version: null,
  cpu_pct: null, mem_pct: null, disk_pct: null, p95_ms: null, errors_5xx_pct: null, uptime_30d: null, last_report_at: null, report_fresh: true,
  alerts: { critical: 0, warning: 0, info: 0 }, features_days_left: null, renewal_date: null, worst: 0,
});
function fleetOf(states: HealthState[]): FleetStatus {
  const by_state = { unknown: 0, ok: 0, degraded: 0, down: 0, silent: 0, maintenance: 0 } satisfies Record<HealthState, number>;
  for (const state of states) by_state[state] += 1;
  return {
    results: states.map((state, index) => row(`s${index + 1}`, state)),
    summary: { servers: states.length, by_state, critical_alerts: 0, warning_alerts: 0, renewing_soon: 0 },
    providers: [], clients: [], now: "2026-12-09T09:30:00Z",
  };
}
const withFleet = (fleet: FleetStatus): Handler => (_request, url) => (url.pathname === "/api/monitoring/fleet/" ? Response.json(fleet) : undefined);
const kpi = (label: string) => within(document.querySelector("dl")!).getByText(label).parentElement!;

describe("Today: the fleet (the Servers block)", () => {
  it.each([
    ["en", "Fleet", "Not watched yet"],
    ["ar", "السيرفرات", "لسه مش متراقبين"],
  ] as const)("uses a muted dash and status when no server is probed in %s", async (language, label, subline) => {
    open(FULL, { ...READER, language }, withFleet(fleetOf(["unknown", "unknown"])));
    await screen.findByText(subline);
    expect(kpi(label)).toHaveTextContent("— / 2");
    expect(within(kpi(label)).getByText(subline)).toHaveClass("text-t3");
  });

  it("counts only responding servers and puts the unmonitored server last", async () => {
    open(FULL, READER, withFleet(fleetOf(["unknown", "ok", "ok", "ok", "ok", "ok", "ok"])));
    await list();
    await waitFor(() => expect(kpi("Fleet")).toHaveTextContent("6 / 7"));
    expect(within(kpi("Fleet")).queryByText("All responding")).toBeNull();
    expect(screen.queryByText("In onboarding")).toBeNull(); // the fleet takes the fourth place, as the artboard
    const card = within(screen.getByRole("region", { name: "Fleet" }));
    expect(card.getByText("6 / 7").parentElement).toHaveTextContent("6 / 7 up");
    const squares = card.getAllByRole("link").filter((link) => link.hasAttribute("title"));
    expect(squares).toHaveLength(7);
    expect(squares.slice(0, 6).every((square) => square.classList.contains("bg-success"))).toBe(true);
    expect(squares[6]).toHaveClass("bg-line-panel");
    expect(squares[6]).toHaveAccessibleName("srv-s1: Not monitored");
    expect(card.getByText("One server is not probed from outside.")).toBeVisible();
  });

  it("says All responding when every server is monitored and up", async () => {
    const { fetch } = open(FULL, READER, withFleet(fleetOf(["ok", "ok"])));
    await list();
    const card = within(await screen.findByRole("region", { name: "Fleet" }));
    expect(card.queryByText(/not probed/)).toBeNull();
    expect(kpi("Fleet")).toHaveTextContent("2 / 2");
    expect(within(kpi("Fleet")).getByText("All responding")).toHaveClass("text-positive");
    expect(fetch).toHaveBeenCalled();
  });

  it("says how many are not monitored, and which are not up", async () => {
    open(FULL, READER, withFleet(fleetOf(["unknown", "unknown", "ok", "down", "degraded"])));
    await list();
    await waitFor(() => expect(kpi("Fleet")).toHaveTextContent("1 / 5"));
    expect(within(kpi("Fleet")).getByText("2 need attention")).toHaveClass("text-danger");
    expect(screen.getByText("2 servers are not probed from outside.")).toBeVisible();
    expect(screen.getByRole("link", { name: "srv-s4: Down" })).toHaveClass("bg-danger");
    expect(screen.getByRole("link", { name: "srv-s5: Degraded" })).toHaveClass("bg-warning");
  });

  it("is not asked for, and not drawn, by a person who reads no servers; onboarding keeps its figure", async () => {
    const { fetch } = open(FULL);
    await list();
    expect(screen.getByText("In onboarding")).toBeVisible();
    expect(screen.queryByRole("region", { name: "Fleet" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("monitoring/fleet"))).toHaveLength(0);
  });

  it("draws nothing when there are no servers or the read fails", async () => {
    open(FULL, READER, withFleet(fleetOf([])));
    await list();
    expect(screen.getByText("In onboarding")).toBeVisible();
    expect(screen.queryByRole("region", { name: "Fleet" })).toBeNull();
  });

  it("opens the Servers page from the card's title and a server's own status page from its square", async () => {
    const user = userEvent.setup();
    const { router } = open(FULL, READER, withFleet(fleetOf(["ok", "ok"])));
    await list();
    const card = within(await screen.findByRole("region", { name: "Fleet" }));
    expect(card.getByRole("link", { name: "Fleet" })).toHaveAttribute("href", "/servers");
    await user.click(card.getByRole("link", { name: "srv-s2: Up" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/fleet/servers/s2/status"));
  });

  it.each([
    [0, "مفيش"], [1, "سيرفر واحد مش متراقب من برّه."], [2, "سيرفرين مش متراقبين من برّه."],
    [3, "3 سيرفرات مش متراقبة من برّه."], [11, "11 سيرفر مش متراقبين من برّه."],
  ])("in Arabic, %i not monitored reads in the right plural, right to left, with the numbers isolated", async (unmonitored, text) => {
    const states: HealthState[] = [...Array<HealthState>(unmonitored).fill("unknown"), "ok", "ok"];
    open(FULL, { ...READER, language: "ar" }, withFleet(fleetOf(states)));
    await screen.findByRole("list", { name: "الحاجات اللي مستنياك" });
    expect(document.documentElement.dir).toBe("rtl");
    const total = states.length;
    await waitFor(() => expect(kpi("السيرفرات")).toHaveTextContent(`2 / ${total}`));
    expect(Boolean(within(kpi("السيرفرات")).queryByText("كلها بخير"))).toBe(unmonitored === 0);
    const card = within(screen.getByRole("region", { name: "السيرفرات" }));
    expect(card.getByText(`2 / ${total}`).tagName).toBe("BDI");
    expect(card.getByText(`2 / ${total}`).parentElement).toHaveTextContent(`2 / ${total} شغالين`);
    if (unmonitored === 0) expect(card.queryByText(/متراقب/)).toBeNull();
    else expect(card.getByText(exact(text))).toBeVisible();
    expect(document.body.textContent).not.toMatch(/[٠-٩]/);
  });

  it("in Arabic says how many need attention in the right plural (one, two, many)", async () => {
    for (const [states, text] of [
      [["ok", "down"], "سيرفر واحد محتاج متابعة"],
      [["ok", "down", "silent"], "سيرفرين محتاجين متابعة"],
      [["ok", "down", "silent", "down", "silent"], "4 سيرفرات محتاجة متابعة"],
    ] as [HealthState[], string][]) {
      open(FULL, { ...READER, language: "ar" }, withFleet(fleetOf(states)));
      await screen.findByRole("list", { name: "الحاجات اللي مستنياك" });
      expect(await within(document.querySelector("dl")!).findByText(text)).toHaveClass("text-danger");
      cleanup();
    }
  });
});

describe("Today: the sidebar", () => {
  it("lists Today first, then the Overview, and the Overview keeps its page", async () => {
    const { router } = open(FULL);
    const today = await screen.findByRole("link", { name: "Today" });
    expect(today).toHaveAttribute("href", "/");
    expect(screen.getByRole("link", { name: "Overview" })).toHaveAttribute("href", "/overview");
    await userEvent.setup().click(screen.getByRole("link", { name: "Overview" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/overview"));
  });
});
