import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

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
  it("reads \"My follow-ups\" in sentence case in the title, like C3's Follow-ups tab", async () => {
    open();
    const title = await screen.findByRole("heading", { name: "My follow-ups", level: 1 });
    expect(title).toHaveTextContent(/^My follow-ups$/);
    expect(title).not.toHaveClass("capitalize"); // no CSS turns it into "My Follow-Ups"
    expect(screen.getByRole("link", { name: /^Leads/ })).not.toHaveClass("capitalize"); // v3: every entry is in sentence case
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
    expect(row.getByText("Call back about the demo")).toBeVisible();
    expect(row.getByRole("link", { name: "Sample Prospect 1" })).toHaveAttribute("href", "/crm/leads/p1");
    expect(row.getByText(/Call$/)).toBeVisible();
    const when = row.getByText(/^Overdue · 7 Dec, /);
    expect(when).toHaveClass("text-bad");
    expect(when.textContent).toMatch(/2:00|14:00/);
  });

  it("choosing a pill lists it and keeps it in the URL", async () => {
    const user = userEvent.setup();
    const { fetch, router } = open();
    await user.click(await screen.findByRole("button", { name: /^Done/ }));
    const row = await item("Send the price list");
    expect(row.getByText("Done on time · 1 Dec")).toBeVisible();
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
    expect(buttons[0]).toHaveAccessibleName("Today 9 Dec, open follow-ups: 2");
    expect(buttons[1]).toHaveAccessibleName("Thursday 10 Dec, open follow-ups: 1");
    expect(buttons[4]).toHaveTextContent("Sunday13 Dec3");
    expect(within(buttons[0]!).getByText("Today")).toBeVisible();
    await user.click(buttons[4]!);
    await waitFor(() => expect(lists(fetch)).toContain("GET /api/crm/follow-ups/?day=2026-12-13"));
    expect(buttons[4]).toHaveAttribute("aria-pressed", "true");
    expect(router.state.location.search).toBe("?day=2026-12-13");
    expect(screen.getByRole("button", { name: /^Today\s*2$/ })).toHaveAttribute("aria-pressed", "false");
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

  it("at scope all, the whole team or a person narrows the pills, the strip and the list, and names whose each is", async () => {
    const user = userEvent.setup();
    const { fetch } = open(LEAD);
    await item();
    await chooseOption(user, screen.getByRole("combobox", { name: "Whose follow-ups" }), "Whole team");
    await waitFor(() => expect(lists(fetch)).toContain("GET /api/crm/follow-ups/?tab=today&assignee=anyone"));
    expect(counts(fetch)).toContain("GET /api/crm/follow-ups/counts/?assignee=anyone");
    expect((await item()).getByText("Op Erator")).toBeVisible();
    await chooseOption(user, screen.getByRole("combobox", { name: "Whose follow-ups" }), "Sample Seller");
    await waitFor(() => expect(counts(fetch)).toContain("GET /api/crm/follow-ups/counts/?assignee=u2"));
  });
});

describe("My follow-ups: in Arabic", () => {
  it("the page, the days, a follow-up and its actions, with no English word left", async () => {
    open({ ...LEAD, language: "ar" }, undefined, "/crm/follow-ups?assignee=anyone");
    expect(await screen.findByRole("heading", { name: "المتابعات", level: 1 })).toBeVisible();
    const row = await item();
    expect(row.getByText(/مكالمة/)).toBeVisible();
    expect(row.getByText(/^متأخر.? · 7 ديسمبر، /)).toBeVisible();
    expect(row.getAllByRole("button").map((button) => button.textContent)).toEqual(["إلغاء", "أجّل", "خلصت، سجّل اللي حصل…", "خلصت"]);
    const days = within(screen.getByRole("list", { name: "الـ 7 أيام الجايين" }));
    expect(await days.findByText("الخميس")).toBeVisible();
    expect(days.getByText("النهارده")).toBeVisible();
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

  it("after a stale refusal the list is read again, and the next Done carries the new version", async () => {
    const user = userEvent.setup();
    let version = 2;
    const sent: unknown[] = [];
    open(SALES, async (request, url) => {
      if (url.pathname === "/api/crm/follow-ups/") return Response.json({ count: 1, next: null, previous: null, results: [{ ...FOLLOW_UPS[0], version, due_time: version === 3 ? "18:45:00" : "14:00:00" }] });
      if (url.pathname !== "/api/crm/follow-ups/f1/complete/") return undefined;
      sent.push(await request.json());
      version = 3;
      return sent.length === 1 ? apiError(409, "stale_version", { version: 3 }) : Response.json({ ...FOLLOW_UPS[0], status: "done" });
    });
    const row = await item();
    await user.click(row.getByRole("button", { name: "Done" }));
    expect(await row.findByText(/It has been reloaded/)).toBeVisible();
    await row.findByText(/18:45|6:45/); // the row as it is now
    await user.click(row.getByRole("button", { name: "Done" }));
    await waitFor(() => expect(sent).toEqual([{ version: 2 }, { version: 3 }]));
  });

  it("at own scope, a colleague's follow-up offers no action: the server would refuse it", async () => {
    open({ ...SALES, permissions: { "crm.view": "all", "crm.manage": "own" } }, (_request, url) => (url.pathname === "/api/crm/follow-ups/"
      ? Response.json({ count: 2, next: null, previous: null, results: [{ ...FOLLOW_UPS[0], prospect_assignee: SALES.id }, { ...FOLLOW_UPS[0], id: "other", title: "A colleague's step", assignee: SALES.id, prospect_assignee: "someone-else" }] })
      : undefined));
    expect((await item()).getByRole("button", { name: "Done" })).toBeVisible();
    expect((await item("A colleague's step")).queryByRole("button")).toBeNull();
  });

  it("says so when a colleague had already closed it, though the server answers that as stale", async () => {
    const user = userEvent.setup();
    const said = vi.spyOn(toast, "error");
    open(SALES, (_request, url) => (url.pathname === "/api/crm/follow-ups/f1/complete/"
      ? apiError(409, "stale_version", { version: 3, current: { ...FOLLOW_UPS[0], version: 3, done_at: "2026-12-08T10:00:00Z" } }) : undefined));
    await user.click((await item()).getByRole("button", { name: "Done" }));
    await waitFor(() => expect(said).toHaveBeenCalledWith("This follow-up is already done or cancelled."));
  });

  it("says so from the Snooze dialog too", async () => {
    const user = userEvent.setup();
    const said = vi.spyOn(toast, "error");
    open(SALES, (_request, url) => (url.pathname === "/api/crm/follow-ups/f1/reschedule/"
      ? apiError(409, "stale_version", { version: 3, current: { ...FOLLOW_UPS[0], version: 3, cancelled_at: "2026-12-08T10:00:00Z" } }) : undefined));
    await user.click((await item()).getByRole("button", { name: "Snooze" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Snooze" }));
    await waitFor(() => expect(said).toHaveBeenCalledWith("This follow-up is already done or cancelled."));
  });

  it.each([
    ["stale_version", "Someone else changed this follow-up meanwhile. It has been reloaded: try again."],
    ["prospect_lost", "This lead is lost. Reopen it first."],
    ["followup_closed", "This follow-up is already done or cancelled."],
  ])("Done refused with a 409 %s says why in words", async (code, words) => {
    const user = userEvent.setup();
    open(SALES, (_request, url) => (url.pathname === "/api/crm/follow-ups/f1/complete/" ? apiError(409, code, { version: 3 }) : undefined));
    const row = await item();
    await user.click(row.getByRole("button", { name: "Done" }));
    expect(await row.findByText(words)).toBeVisible();
  });

  it("Snooze sends the new time on the version shown, and a 409 is said in words", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    open(SALES, async (request, url) => {
      if (url.pathname !== "/api/crm/follow-ups/f1/reschedule/") return undefined;
      bodies.push(await request.json());
      return bodies.length === 1 ? apiError(409, "prospect_lost") : Response.json(FOLLOW_UPS[0]);
    });
    await user.click((await item()).getByRole("button", { name: "Snooze" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.clear(dialog.getByLabelText("Due time"));
    await user.type(dialog.getByLabelText("Due time"), "16:30");
    await user.click(dialog.getByRole("button", { name: "Snooze" }));
    expect(await dialog.findByText("This lead is lost. Reopen it first.")).toBeVisible();
    expect(bodies).toEqual([{ version: 2, due_on: "2026-12-07", due_time: "16:30" }]);
    await user.click(dialog.getByRole("button", { name: "Snooze" }));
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
  async function openSheet(user: ReturnType<typeof userEvent.setup>) {
    await user.click((await item()).getByRole("button", { name: "Done and log…" }));
    const sheet = await screen.findByRole("dialog", { name: /Log action/ });
    expect(await within(sheet).findByRole("checkbox", { name: /Close the follow-up: Call back about the demo/ })).toBeChecked();
    return sheet;
  }

  it("opens Log action on the prospect, set to close this follow-up, and logs both in one request", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/prospects/p1/activities/", () => Response.json({}, { status: 201 }));
    const { fetch } = open(SALES, handler);
    expect(requestsOf(fetch)).not.toContain("GET /api/crm/prospects/p1/"); // loaded only when asked
    const sheet = within(await openSheet(user));
    await user.click(sheet.getByRole("radio", { name: "Answered" }));
    await user.type(sheet.getByLabelText("What was said?"), "Booked the demo.");
    await user.click(sheet.getByRole("radio", { name: "No follow-up" }));
    await user.click(sheet.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(bodies).toEqual([
      { kind: "call", outcome: "answered", body: "Booked the demo.", completes: { id: "f1", version: 2 } },
    ]));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("keeps the footer in its own region below the scrolling body, so Save stays on screen", async () => {
    const user = userEvent.setup();
    open();
    const sheet = await openSheet(user);
    // jsdom has no layout: the structure and classes are what keep the footer in view
    expect(sheet).not.toHaveClass("overflow-y-auto");
    const body = within(sheet).getByTestId("log-body");
    const footer = within(sheet).getByTestId("log-footer");
    expect(body).toHaveClass("overflow-y-auto", "min-h-0", "flex-1");
    expect(footer).toHaveClass("shrink-0");
    expect(body.parentElement).toBe(footer.parentElement); // siblings in the form: the footer is outside the scroll
    expect(body.parentElement!.tagName).toBe("FORM");
    expect(within(footer).getByRole("button", { name: "Save" })).toHaveAttribute("type", "submit");
  });

  it("a lost prospect's refusal is said in words in the sheet", async () => {
    const user = userEvent.setup();
    open(SALES, (_request, url) => (url.pathname === "/api/crm/prospects/p1/activities/" ? apiError(409, "prospect_lost") : undefined));
    const sheet = within(await openSheet(user));
    await user.click(sheet.getByRole("radio", { name: "Answered" }));
    await user.click(sheet.getByRole("radio", { name: "No follow-up" }));
    await user.click(sheet.getByRole("button", { name: "Save" }));
    expect(await sheet.findByText("This lead is lost. Reopen it first.")).toBeVisible();
  });
});
