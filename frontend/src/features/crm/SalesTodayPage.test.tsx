import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith, requestsOf } from "@/test/api";
import { DETAIL, LEAD, PHONE, PROSPECT, READER, SALES, SALES_TODAY, crmServer } from "@/test/crm";
import { renderApp } from "@/test/renderApp";

type Answer = Parameters<typeof crmServer>[0];
const open = (me = LEAD, answer?: Answer, path = "/crm/today") => renderApp(path, me, crmServer(answer));
const asked = (fetch: Parameters<typeof requestsOf>[0]) => requestsOf(fetch).filter((line) => line.startsWith("GET /api/crm/today/"));
const rowOf = async (name: string) => (await screen.findByRole("link", { name })).closest("li")!;
const button = (row: HTMLElement, name: string | RegExp) => within(row).getByRole("button", { name });
/** Answers the sheet's own request for any lead of the page. */
const leads: Answer = (request, url) => {
  const id = /^\/api\/crm\/prospects\/(p\d)\/$/.exec(url.pathname)?.[1];
  if (id && request.method === "GET") return Response.json({ ...DETAIL, id, name: `Sample Prospect ${id[1]}` });
  return /^\/api\/crm\/prospects\/p\d\/follow-ups\/$/.test(url.pathname) ? Response.json({ results: [] }) : undefined;
};

describe("Sales Today", () => {
  it("without a CRM permission: no access and no data", async () => {
    const { fetch } = open(meWith("clients.view"));
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/crm"))).toEqual([]);
  });

  it("shows the server's groups in order, with what is to be done and what was said last", async () => {
    open();
    await rowOf("Sample Prospect 1");
    expect(screen.getAllByRole("listitem").filter((row) => row.dataset.lead).map((row) => row.dataset.lead)).toEqual(["p1", "p2", "p3", "p4"]);
    expect(within(screen.getByRole("region", { name: "Overdue" })).getByText("5 Dec")).toBeVisible();
    const due = await rowOf("Sample Prospect 3");
    expect(within(due).getByText("5:30 PM")).toBeVisible();
    expect(within(due).getByText("Demo with his partner")).toBeVisible();
    expect(within(due).getByText("Interested in a demo.")).toBeVisible();
    const fresh = await rowOf("Sample Prospect 4");
    expect(within(fresh).getByText("Referral")).toBeVisible();
    expect(within(fresh).queryByRole("button", { name: "Snooze" })).toBeNull();
  });

  it("counts the work as the server does", async () => {
    open();
    expect(await screen.findByText("1 of 5 done")).toBeVisible();
    expect(screen.getByText("4 to go")).toBeVisible();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "1");
  });

  it("starts with my own leads, and the whole team is asked for by choice", async () => {
    const user = userEvent.setup();
    const { fetch, router } = open();
    await rowOf("Sample Prospect 1");
    expect(asked(fetch)).toEqual(["GET /api/crm/today/"]);
    expect(screen.getByRole("heading", { name: "Team today" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Whole team" }));
    await waitFor(() => expect(asked(fetch).at(-1)).toBe("GET /api/crm/today/?assignee=anyone"));
    expect(router.state.location.search).toBe("?assignee=anyone");
    expect(await screen.findByRole("link", { name: "Show 6 more" })).toHaveAttribute("href", "/crm/follow-ups?tab=upcoming&assignee=anyone");
  });

  it("a salesperson with their own leads only has no such choice, whatever the address says", async () => {
    const { fetch } = open(SALES, undefined, "/crm/today?assignee=anyone");
    await rowOf("Sample Prospect 1");
    expect(screen.queryByRole("button", { name: "Whole team" })).toBeNull();
    expect(screen.getByRole("heading", { name: "Your leads today" })).toBeVisible();
    expect(asked(fetch)).toEqual(["GET /api/crm/today/"]);
  });

  it("a reader sees the work but does none of it", async () => {
    open(READER);
    const row = await rowOf("Sample Prospect 1");
    expect(within(row).queryByRole("button")).toBeNull();
    expect(screen.queryByRole("button", { name: "Start with the first" })).toBeNull();
  });

  it("Call shows the number on the row, once, and keeps it out of the store", async () => {
    const user = userEvent.setup();
    const { fetch, store } = open(LEAD, (_request, url) => (url.pathname === "/api/crm/prospects/p1/reveal/" ? Response.json({ field: "phone", value: PHONE }) : undefined));
    const call = button(await rowOf("Sample Prospect 1"), "Show the phone of Sample Prospect 1");
    await user.dblClick(call);
    expect(await screen.findByText(PHONE)).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/reveal/"))).toHaveLength(1);
    expect(JSON.stringify(store.getState())).not.toContain(PHONE);
  });

  it("Start with the first opens the sheet on the first lead, with the next one ready", async () => {
    const user = userEvent.setup();
    open(LEAD, leads);
    await user.click(await screen.findByRole("button", { name: "Start with the first" }));
    const sheet = within(await screen.findByRole("dialog"));
    expect(sheet.getByText("Sample Prospect 1")).toBeVisible();
    expect(sheet.getByRole("button", { name: /Save and next/ })).toBeVisible();
  });

  it("the arrows move the marked row and L logs on it", async () => {
    const user = userEvent.setup();
    open(LEAD, leads);
    expect(await rowOf("Sample Prospect 1")).toHaveAttribute("data-active", "true");
    await user.keyboard("{ArrowDown}{ArrowDown}");
    expect(await rowOf("Sample Prospect 3")).toHaveAttribute("data-active", "true");
    await user.keyboard("l");
    expect(within(await screen.findByRole("dialog")).getByText("Sample Prospect 3")).toBeVisible();
  });

  it("Snooze moves the follow-up that put the lead there, on its version", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    open(LEAD, async (request, url) => {
      if (url.pathname !== "/api/crm/follow-ups/f3/reschedule/") return undefined;
      bodies.push(await request.json());
      return Response.json({});
    });
    await user.click(button(await rowOf("Sample Prospect 3"), "Snooze"));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Snooze" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 2, due_on: "2026-12-08", due_time: "17:30" }]));
  });

  it("a long group shows its first rows, then the rest; past what the server sends it links to the list", async () => {
    const user = userEvent.setup();
    const many = Array.from({ length: 5 }, (_, index) => ({ ...PROSPECT, id: `m${index}`, name: `Many ${index}` }));
    open(LEAD, (_request, url) => (url.pathname === "/api/crm/today/" ? Response.json({ ...SALES_TODAY, groups: { ...SALES_TODAY.groups, overdue: { count: 120, results: many } } }) : undefined));
    await rowOf("Many 2");
    expect(screen.queryByText("Many 3")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Show 2 more" }));
    expect(screen.getByText("Many 4")).toBeVisible();
    expect(screen.getByRole("link", { name: "See them all in the list of leads" })).toHaveAttribute("href", "/crm/leads?next=overdue");
  });

  it("when the work is done it says so; a failed load can be tried again", async () => {
    const user = userEvent.setup();
    let broken = true;
    const empty = { count: 0, results: [] };
    open(LEAD, (_request, url) => {
      if (url.pathname !== "/api/crm/today/") return undefined;
      return broken ? apiError(500, "server_error") : Response.json({ ...SALES_TODAY, done: 3, to_go: 0, groups: { overdue: empty, today: empty, never_contacted: empty } });
    });
    expect(await screen.findByText("We could not load today's leads")).toBeVisible();
    broken = false;
    await user.click(screen.getByRole("button", { name: /try again/i }));
    expect(await screen.findByText("That is all for today")).toBeVisible();
    expect(screen.getByText("3 of 3 done")).toBeVisible();
  });
});
