import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { Me } from "@/lib/api/api";
import { apiError, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { type Today, TODAY_REFRESH } from "./todayApi";

const ME: Me = {
  id: "u1", email: "op@example.test", name: "Op Erator",
  permissions: { "crm.view": "own", "crm.manage": "own", "alerts.view": "all", "alerts.ack": "all", "finance.view": "all", "clients.onboard": "all" },
};
const SELLER: Me = { ...ME, permissions: { "crm.view": "own", "crm.manage": "own" } };

const FOLLOW_UP = {
  id: "f1", prospect: "p1", prospect_name: "Sample Prospect 1", kind: "call", title: "Call back about the demo",
  due_on: "2026-12-07", due_time: "14:00:00", status: "overdue" as const, version: 2,
};
const FULL: Today = {
  sections: {
    follow_ups: { count: 9, can_act: true, results: [FOLLOW_UP, { ...FOLLOW_UP, id: "f2", title: "Send the price list", prospect: "p2", prospect_name: "Sample Prospect 2", due_time: null, status: "due" as const }] },
    alerts: {
      count: 2, can_act: true, by_severity: { critical: 1, warning: 1, info: 0 },
      results: [
        { id: "a1", severity: "critical", subject_type: "server", text: "Server web-1 is down.", link: "/fleet/servers/s1/status", opened_at: "2026-12-09T08:00:00Z", times_seen: 2, version: 4 },
        { id: "a2", severity: "warning", subject_type: "panel", text: "Disk is filling up.", link: "", opened_at: "2026-12-09T07:00:00Z", times_seen: 1, version: 1 },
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
      results: [{ id: "o1", client: { id: "c3", name: "Client C", slug: "client-c" }, current_step: "Brand", steps_done: 0, steps_total: 10, updated_at: "2026-12-09T06:00:00Z" }],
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

type Handler = Parameters<typeof renderApp>[2];

function open(today: Today | Response, me: Me = ME, extra?: Handler) {
  return renderApp("/", me, async (request, url) => {
    const answer = await extra?.(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/today/") return today instanceof Response ? today.clone() : Response.json(today);
    return undefined;
  });
}

const todayReads = (fetch: Parameters<typeof requestsOf>[0]) => requestsOf(fetch).filter((line) => line === "GET /api/today/");
const section = async (name: string) => within(await screen.findByRole("region", { name: new RegExp(name) }));

describe("Today: the page and its sections", () => {
  it("is the page at / and shows each section with its count and its rows", async () => {
    const { router } = open(FULL);
    expect(await screen.findByRole("heading", { name: "Today", level: 1 })).toBeVisible();
    expect(router.state.location.pathname).toBe("/");
    expect((await section("My follow-ups")).getByLabelText("9 in total")).toBeVisible();
    expect((await section("Open alerts")).getByLabelText("2 in total")).toBeVisible();
    expect((await section("Overdue invoices")).getByLabelText("2 in total")).toBeVisible();
    expect((await section("Onboardings in progress")).getByLabelText("1 in total")).toBeVisible();
    expect((await section("My follow-ups")).getByText("Showing 2 of 9.")).toBeVisible();
  });

  it("shows only the sections the server sent: a seller sees follow-ups and no invoice section", async () => {
    open({ sections: { follow_ups: FULL.sections.follow_ups! } }, SELLER);
    await section("My follow-ups");
    expect(screen.queryByRole("region", { name: /Overdue invoices/ })).toBeNull();
    expect(screen.queryByRole("region", { name: /Open alerts/ })).toBeNull();
    expect(screen.queryByRole("region", { name: /Onboardings/ })).toBeNull();
  });

  it("says each empty section in plain words", async () => {
    open(EMPTY);
    expect((await section("My follow-ups")).getByText("Nothing due. Good.")).toBeVisible();
    expect((await section("Open alerts")).getByText("No open alerts. Good.")).toBeVisible();
    expect((await section("Overdue invoices")).getByText("Nothing overdue. Good.")).toBeVisible();
    expect((await section("Onboardings in progress")).getByText("No onboarding in progress.")).toBeVisible();
    expect(screen.queryByRole("link", { name: /See all/ })).toBeNull(); // no "see all" for nothing
  });

  it("says so when the role has no section at all, and points to the overview", async () => {
    open({ sections: {} }, { ...ME, permissions: {} });
    expect(await screen.findByText("Nothing assigned to you here")).toBeVisible();
    expect(screen.getByRole("link", { name: "Open the overview" })).toHaveAttribute("href", "/overview");
  });

  it("shows a loading state, then an error with Try again when the read fails", async () => {
    let calls = 0;
    open(apiError(500, "server_error"), ME, async (_request, url) => {
      if (url.pathname !== "/api/today/") return undefined;
      await new Promise((resolve) => setTimeout(resolve, 50));
      return ++calls > 1 ? Response.json(FULL) : undefined;
    });
    expect(await screen.findByLabelText("Loading")).toBeInTheDocument();
    const user = userEvent.setup();
    expect(await screen.findByText("Could not load Today")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("region", { name: /My follow-ups/ })).toBeVisible();
  });

  it("refreshes on focus and every minute, but not while the tab is hidden", () => {
    expect(TODAY_REFRESH).toEqual({ refetchOnFocus: true, pollingInterval: 60_000, skipPollingIfUnfocused: true });
  });

  it("links each row to where it is handled and each section to its full page", async () => {
    open(FULL);
    const followUps = await section("My follow-ups");
    expect(followUps.getByRole("link", { name: "Sample Prospect 1" })).toHaveAttribute("href", "/crm/leads/p1");
    expect(followUps.getByRole("link", { name: "See all follow-ups" })).toHaveAttribute("href", "/crm/follow-ups");
    const alerts = await section("Open alerts");
    expect(alerts.getByRole("link", { name: "Open where it is handled" })).toHaveAttribute("href", "/fleet/servers/s1/status");
    expect(alerts.getByRole("link", { name: "See all alerts" })).toHaveAttribute("href", "/alerts");
    const invoices = await section("Overdue invoices");
    expect(invoices.getAllByRole("link", { name: "Open invoice" })[0]).toHaveAttribute("href", "/finance/contracts/c1?tab=invoices");
    const onboardings = await section("Onboardings in progress");
    expect(onboardings.getByRole("link", { name: "Continue" })).toHaveAttribute("href", "/onboarding/o1");
    expect(onboardings.getByText(/Now: Brand · 0 of 10 steps done/)).toBeVisible();
  });
});

describe("Today: invoices are read-only and keep a hidden amount hidden", () => {
  it("shows number, client, amount and days overdue; a hidden total reads 'Amount hidden'", async () => {
    open(FULL);
    const invoices = await section("Overdue invoices");
    const first = within(invoices.getByRole("listitem", { name: "INV-2026-0003, Client A" }));
    expect(first.getByText("XXX 1,234.56")).toBeVisible();
    expect(first.getByText("19 days overdue")).toBeVisible();
    const second = within(invoices.getByRole("listitem", { name: "INV-2026-0004, Client B" }));
    expect(second.getByText("Amount hidden")).toBeVisible();
    expect(second.getByText("1 day overdue")).toBeVisible();
    expect(invoices.queryByRole("button")).toBeNull(); // nothing to press: it is read-only here
  });
});

describe("Today: inline actions use the existing endpoints and reload the page", () => {
  it("Done sends the version shown to the follow-up endpoint, then the page reloads", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const { fetch } = open(FULL, ME, async (request, url) => {
      if (url.pathname !== "/api/crm/follow-ups/f1/complete/") return undefined;
      bodies.push(await request.json());
      return Response.json({ ...FOLLOW_UP, status: "done" });
    });
    const row = within(await screen.findByRole("listitem", { name: /Call back about the demo/ }));
    const before = todayReads(fetch).length;
    await user.click(row.getByRole("button", { name: "Done" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 2 }]));
    await waitFor(() => expect(todayReads(fetch).length).toBeGreaterThan(before));
  });

  it("a refused Done says why next to the row", async () => {
    const user = userEvent.setup();
    open(FULL, ME, (_request, url) => (url.pathname === "/api/crm/follow-ups/f1/complete/" ? apiError(409, "followup_closed") : undefined));
    const row = within(await screen.findByRole("listitem", { name: /Call back about the demo/ }));
    await user.click(row.getByRole("button", { name: "Done" }));
    expect(await row.findByText("This follow-up is already done or cancelled.")).toBeVisible();
  });

  it("Reschedule opens the follow-up's own dialog and posts to the reschedule endpoint", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const { fetch } = open(FULL, ME, async (request, url) => {
      if (url.pathname !== "/api/crm/follow-ups/f1/reschedule/") return undefined;
      bodies.push(await request.json());
      return Response.json(FOLLOW_UP);
    });
    const row = within(await screen.findByRole("listitem", { name: /Call back about the demo/ }));
    const before = todayReads(fetch).length;
    await user.click(row.getByRole("button", { name: "Reschedule" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.clear(dialog.getByLabelText("Due time"));
    await user.type(dialog.getByLabelText("Due time"), "16:30");
    await user.click(dialog.getByRole("button", { name: "Reschedule" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 2, due_on: "2026-12-07", due_time: "16:30" }]));
    await waitFor(() => expect(todayReads(fetch).length).toBeGreaterThan(before));
  });

  it("Acknowledge sends the alert's version to its endpoint, then the page reloads", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const { fetch } = open(FULL, ME, async (request, url) => {
      if (url.pathname !== "/api/alerts/a1/acknowledge/") return undefined;
      bodies.push(await request.json());
      return Response.json({});
    });
    const row = within(await screen.findByRole("listitem", { name: "Server web-1 is down." }));
    const before = todayReads(fetch).length;
    await user.click(row.getByRole("button", { name: "Acknowledge" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 4 }]));
    await waitFor(() => expect(todayReads(fetch).length).toBeGreaterThan(before));
  });

  it("a stale Acknowledge says so in words next to the alert", async () => {
    const user = userEvent.setup();
    open(FULL, ME, (_request, url) => (url.pathname === "/api/alerts/a1/acknowledge/" ? apiError(409, "already_acknowledged") : undefined));
    const row = within(await screen.findByRole("listitem", { name: "Server web-1 is down." }));
    await user.click(row.getByRole("button", { name: "Acknowledge" }));
    expect(await row.findByRole("alert")).toBeVisible();
  });

  it("offers no action where the server says the person cannot act", async () => {
    open({ sections: { follow_ups: { ...FULL.sections.follow_ups!, can_act: false }, alerts: { ...FULL.sections.alerts!, can_act: false } } });
    const followUps = await section("My follow-ups");
    expect(followUps.queryByRole("button", { name: "Done" })).toBeNull();
    expect(followUps.queryByRole("button", { name: "Reschedule" })).toBeNull();
    expect((await section("Open alerts")).queryByRole("button", { name: "Acknowledge" })).toBeNull();
  });
});

describe("Today: the keyboard", () => {
  it("j and k move through the rows, in the order on screen, and Enter opens the row", async () => {
    const user = userEvent.setup();
    const { router } = open(FULL);
    await section("My follow-ups");
    const rows = screen.getAllByRole("listitem").filter((row) => row.hasAttribute("data-today-row"));
    expect(rows).toHaveLength(7);
    await user.keyboard("j");
    expect(rows[0]).toHaveFocus();
    await user.keyboard("jj");
    expect(rows[2]).toHaveFocus(); // the first alert: the next section
    await user.keyboard("k");
    expect(rows[1]).toHaveFocus();
    await user.keyboard("k");
    await user.keyboard("k");
    expect(rows[0]).toHaveFocus(); // never past the first
    await user.keyboard("{Enter}");
    await waitFor(() => expect(router.state.location.pathname).toBe("/crm/leads/p1"));
  });

  it("ignores j and k while typing in a field", async () => {
    const user = userEvent.setup();
    open(FULL);
    await user.click((await screen.findAllByRole("button", { name: "Reschedule" }))[0]!);
    const time = await screen.findByLabelText("Due time");
    await user.click(time);
    await user.keyboard("j");
    expect(time).toHaveFocus();
  });

  it("every row is in the tab order and the rows show the panel's focus ring", async () => {
    open(FULL);
    await section("My follow-ups");
    for (const row of screen.getAllByRole("listitem").filter((item) => item.hasAttribute("data-today-row"))) {
      expect(row).toHaveAttribute("tabindex", "0");
      expect(row.className).toContain("focus-visible:ring-2");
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
