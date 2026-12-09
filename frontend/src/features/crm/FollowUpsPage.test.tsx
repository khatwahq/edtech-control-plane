import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, chooseOption, requestsOf } from "@/test/api";
import { FOLLOW_UPS, LEAD, READER, SALES, crmServer } from "@/test/crm";
import { renderApp } from "@/test/renderApp";

type Handler = Parameters<typeof crmServer>[0];

function open(me = SALES, handler?: Handler, path = "/crm/follow-ups") {
  return renderApp(path, me, crmServer(handler));
}

function capture(path: string, answer: () => Response) {
  const bodies: unknown[] = [];
  const handler: Handler = async (request, url) => {
    if (url.pathname !== path || request.method !== "POST") return undefined;
    bodies.push(await request.json());
    return answer();
  };
  return { bodies, handler };
}

const lists = (fetch: Parameters<typeof requestsOf>[0]) => requestsOf(fetch).filter((line) => /\/api\/crm\/follow-ups\/(\?|$)/.test(line));
const counts = (fetch: Parameters<typeof requestsOf>[0]) => requestsOf(fetch).filter((line) => line.includes("/api/crm/follow-ups/counts/"));

async function item(title = "Call back about the demo") {
  return within(await screen.findByRole("listitem", { name: title }));
}

describe("My follow-ups: the label", () => {
  it("reads \"My follow-ups\" in sentence case in the title and the sidebar, like C3's Follow-ups tab", async () => {
    open();
    const title = await screen.findByRole("heading", { name: "My follow-ups", level: 2 });
    expect(title).toHaveTextContent(/^My follow-ups$/);
    expect(title).not.toHaveClass("capitalize"); // no CSS turns it into "My Follow-Ups"
    const link = await screen.findByRole("link", { name: /^My follow-ups/ });
    expect(link).toHaveAttribute("href", "/crm/follow-ups");
    expect(link).toHaveTextContent(/^My follow-ups/);
    expect(link).not.toHaveClass("capitalize");
    expect(screen.getByRole("link", { name: "Prospects" })).toHaveClass("capitalize"); // the other entries are unchanged
  });
});

describe("My follow-ups: pills, counts and the list", () => {
  it("shows Overdue, Today, Upcoming and Done with the server's counts, Today first, and lists that tab", async () => {
    const { fetch } = open();
    const pills = within(await screen.findByRole("group", { name: "Follow-up views" }));
    await waitFor(() => expect(pills.getByRole("button", { name: /Overdue/ })).toHaveTextContent("Overdue1"));
    expect(pills.getAllByRole("button").map((button) => button.textContent)).toEqual(["Overdue1", "Today2", "Upcoming4", "Done7"]);
    expect(pills.getByRole("button", { name: /Today/ })).toHaveAttribute("aria-pressed", "true");
    expect(lists(fetch)).toEqual(["GET /api/crm/follow-ups/?tab=today"]);
    expect(counts(fetch)).toEqual(["GET /api/crm/follow-ups/counts/"]); // own scope: no assignee is ever sent
  });

  it("an item names the prospect (a link to the sheet), the kind, the title, the due day and time and the status", async () => {
    open();
    const row = await item();
    expect(row.getByRole("heading", { name: "Call back about the demo" })).toBeVisible();
    expect(row.getByRole("link", { name: "Sample Prospect 1" })).toHaveAttribute("href", "/crm/p1");
    expect(row.getByText("Call")).toBeVisible();
    expect(row.getByText("7 Dec 2026, 14:00")).toBeVisible();
    expect(row.getByText("Overdue")).toBeVisible();
    expect(screen.getByRole("listitem", { name: "Call back about the demo" })).toHaveClass("border-red-200");
  });

  it("choosing a pill lists it and keeps it in the URL", async () => {
    const user = userEvent.setup();
    const { fetch, router } = open();
    await user.click(await screen.findByRole("button", { name: /^Done/ }));
    const row = await item("Send the price list");
    expect(row.getByText("Done")).toBeVisible();
    expect(row.queryByRole("button", { name: "Done" })).toBeNull(); // a closed one has no actions
    expect(lists(fetch)).toContain("GET /api/crm/follow-ups/?tab=done");
    expect(router.state.location.search).toBe("?tab=done");
  });

  it("shows the empty state of a tab with nothing in it", async () => {
    open(SALES, (_request, url) => (url.pathname === "/api/crm/follow-ups/" ? Response.json({ count: 0, next: null, previous: null, results: [] }) : undefined));
    expect(await screen.findByRole("heading", { name: "Nothing due today." })).toBeVisible();
  });

  it("a reader sees the list without any action", async () => {
    open(READER);
    const row = await item();
    expect(row.queryByRole("button")).toBeNull();
  });
});

describe("My follow-ups: the next 7 days", () => {
  it("lists seven days from today with their counts, today marked; choosing one lists that day", async () => {
    const user = userEvent.setup();
    const { fetch, router } = open();
    const days = within(await screen.findByRole("list", { name: "Next 7 days" }));
    const buttons = await days.findAllByRole("button");
    expect(buttons).toHaveLength(7);
    expect(buttons[0]).toHaveAccessibleName("Wednesday 9 Dec (today): 2 open follow-ups");
    expect(buttons[1]).toHaveAccessibleName("Thursday 10 Dec: 1 open follow-up");
    expect(buttons[4]).toHaveTextContent("3 follow-ups");
    expect(within(buttons[0]!).getByText("Today")).toBeVisible();
    await user.click(buttons[4]!);
    await waitFor(() => expect(lists(fetch)).toContain("GET /api/crm/follow-ups/?day=2026-12-13"));
    expect(buttons[4]).toHaveAttribute("aria-pressed", "true");
    expect(router.state.location.search).toBe("?day=2026-12-13");
    expect(screen.getByRole("button", { name: /^Today/ })).toHaveAttribute("aria-pressed", "false");
    await user.click(screen.getByRole("button", { name: /^Overdue/ })); // a pill leaves the day
    await waitFor(() => expect(router.state.location.search).toBe("?tab=overdue"));
  });

  it("a day with nothing due says so", async () => {
    open(SALES, (_request, url) => (url.pathname === "/api/crm/follow-ups/" && url.searchParams.has("day")
      ? Response.json({ count: 0, next: null, previous: null, results: [] }) : undefined), "/crm/follow-ups?day=2026-12-11");
    expect(await screen.findByRole("heading", { name: "Nothing due on Friday 11 Dec." })).toBeVisible();
  });
});

describe("My follow-ups: whose", () => {
  it("at own scope there is no person filter, and no assignee is sent", async () => {
    const { fetch } = open(SALES, undefined, "/crm/follow-ups?assignee=anyone");
    await item();
    expect(screen.queryByRole("combobox", { name: "Whose follow-ups" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("assignee"))).toEqual([]);
    expect(requestsOf(fetch).filter((line) => line.includes("/api/crm/assignees/"))).toEqual([]);
  });

  it("at scope all, Everyone or a person narrows the pills, the strip and the list, and names whose each is", async () => {
    const user = userEvent.setup();
    const { fetch } = open(LEAD);
    await item();
    await chooseOption(user, screen.getByRole("combobox", { name: "Whose follow-ups" }), "Everyone");
    await waitFor(() => expect(lists(fetch)).toContain("GET /api/crm/follow-ups/?tab=today&assignee=anyone"));
    expect(counts(fetch)).toContain("GET /api/crm/follow-ups/counts/?assignee=anyone");
    expect((await item()).getByText("Op Erator")).toBeVisible();
    await chooseOption(user, screen.getByRole("combobox", { name: "Whose follow-ups" }), "Sample Seller");
    await waitFor(() => expect(counts(fetch)).toContain("GET /api/crm/follow-ups/counts/?assignee=u2"));
  });
});

describe("My follow-ups: Done, Reschedule and Cancel", () => {
  it("Done sends the version shown", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/follow-ups/f1/complete/", () => Response.json({ ...FOLLOW_UPS[0], status: "done" }));
    open(SALES, handler);
    await user.click((await item()).getByRole("button", { name: "Done" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 2 }]));
  });

  it.each([
    ["stale_version", "Someone else changed this follow-up meanwhile. It has been reloaded: try again."],
    ["prospect_lost", "This prospect is lost. Reopen it first."],
    ["followup_closed", "This follow-up is already done or cancelled."],
  ])("Done refused with a 409 %s says why in words", async (code, words) => {
    const user = userEvent.setup();
    open(SALES, (_request, url) => (url.pathname === "/api/crm/follow-ups/f1/complete/" ? apiError(409, code, { version: 3 }) : undefined));
    const row = await item();
    await user.click(row.getByRole("button", { name: "Done" }));
    expect(await row.findByText(words)).toBeVisible();
  });

  it("Reschedule sends the new time on the version shown, and a 409 is said in words", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    open(SALES, async (request, url) => {
      if (url.pathname !== "/api/crm/follow-ups/f1/reschedule/") return undefined;
      bodies.push(await request.json());
      return bodies.length === 1 ? apiError(409, "prospect_lost") : Response.json(FOLLOW_UPS[0]);
    });
    await user.click((await item()).getByRole("button", { name: "Reschedule" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.clear(dialog.getByLabelText("Due time"));
    await user.type(dialog.getByLabelText("Due time"), "16:30");
    await user.click(dialog.getByRole("button", { name: "Reschedule" }));
    expect(await dialog.findByText("This prospect is lost. Reopen it first.")).toBeVisible();
    expect(bodies).toEqual([{ version: 2, due_on: "2026-12-07", due_time: "16:30" }]);
    await user.click(dialog.getByRole("button", { name: "Reschedule" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("Cancel asks first, sends the version, and a 409 is said in words", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    open(SALES, async (request, url) => {
      if (url.pathname !== "/api/crm/follow-ups/f1/cancel/") return undefined;
      bodies.push(await request.json());
      return apiError(409, "followup_closed");
    });
    await user.click((await item()).getByRole("button", { name: "Cancel" }));
    await user.click(await screen.findByRole("button", { name: "Cancel follow-up" }));
    expect(await screen.findByText("This follow-up is already done or cancelled.")).toBeVisible();
    expect(bodies).toEqual([{ version: 2 }]);
  });
});

describe("My follow-ups: Done and log", () => {
  it("opens C3's Log activity on the prospect with this follow-up to complete, and logs both in one request", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/prospects/p1/activities/", () => Response.json({}, { status: 201 }));
    const { fetch } = open(SALES, handler);
    expect(requestsOf(fetch)).not.toContain("GET /api/crm/prospects/p1/"); // loaded only when asked
    await user.click((await item()).getByRole("button", { name: "Done and log…" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Log activity" }));
    expect(await dialog.findByRole("combobox", { name: "Completes follow-up" })).toHaveTextContent("Call back about the demo");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Outcome" }), "Answered");
    await user.type(dialog.getByLabelText("What was said"), "Booked the demo.");
    await user.click(dialog.getByRole("button", { name: "Log activity" }));
    await waitFor(() => expect(bodies).toEqual([
      { kind: "call", outcome: "answered", body: "Booked the demo.", completes: { id: "f1", version: 2 } },
    ]));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Log activity" })).toBeNull());
  });

  it("keeps the footer in its own region below the scrolling body, so Log activity stays on screen", async () => {
    const user = userEvent.setup();
    open();
    await user.click((await item()).getByRole("button", { name: "Done and log…" }));
    const dialog = await screen.findByRole("dialog", { name: "Log activity" });
    await within(dialog).findByRole("combobox", { name: "Completes follow-up" });
    // jsdom has no layout: the structure and classes are what keep the footer in view
    expect(dialog).toHaveClass("max-h-[90vh]", "flex", "flex-col");
    expect(dialog).not.toHaveClass("overflow-y-auto"); // the dialog itself never scrolls the footer away
    const body = within(dialog).getByTestId("log-activity-body");
    const footer = within(dialog).getByTestId("log-activity-footer");
    expect(body).toHaveClass("overflow-y-auto", "min-h-0", "flex-1");
    expect(footer).toHaveClass("shrink-0");
    expect(footer).not.toHaveClass("overflow-y-auto");
    expect(body).not.toContainElement(footer);
    expect(body.parentElement).toBe(footer.parentElement); // siblings in the form: the footer is outside the scroll
    expect(body.parentElement!.tagName).toBe("FORM");
    expect(within(body).getByRole("combobox", { name: "Completes follow-up" })).toBeVisible();
    expect(within(footer).getByRole("button", { name: "Log activity" })).toHaveAttribute("type", "submit");
  });

  it("a lost prospect's refusal is said in words in the dialog", async () => {
    const user = userEvent.setup();
    open(SALES, (_request, url) => (url.pathname === "/api/crm/prospects/p1/activities/" ? apiError(409, "prospect_lost") : undefined));
    await user.click((await item()).getByRole("button", { name: "Done and log…" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Log activity" }));
    await dialog.findByRole("combobox", { name: "Completes follow-up" });
    await chooseOption(user, dialog.getByRole("combobox", { name: "Outcome" }), "Answered");
    await user.click(dialog.getByRole("button", { name: "Log activity" }));
    expect(await dialog.findByText("This prospect is lost. Reopen it first.")).toBeVisible();
  });
});
