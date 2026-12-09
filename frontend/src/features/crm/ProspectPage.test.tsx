import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, chooseOption, requestsOf } from "@/test/api";
import { DETAIL, LEAD, MASKED, PHONE, READER, SALES, crmServer, crmUser } from "@/test/crm";
import { renderApp } from "@/test/renderApp";

type Handler = Parameters<typeof crmServer>[0];

function open(me = LEAD, handler?: Handler) {
  return renderApp("/crm/p1", me, crmServer(handler));
}

/** Captures the JSON bodies sent to one path and method, answering each with `answer`. */
function capture(path: string, answer: () => Response, method = "POST") {
  const bodies: unknown[] = [];
  const handler: Handler = async (request, url) => {
    if (url.pathname !== path || request.method !== method) return undefined;
    bodies.push(await request.json());
    return answer();
  };
  return { bodies, handler };
}

async function toolbar() {
  return within(await screen.findByRole("toolbar", { name: "Prospect actions" }));
}

describe("Prospect sheet: what each person may do", () => {
  it("a reader sees the header, the details, masked contacts and the tabs, but no action and no Show", async () => {
    open(READER);
    expect(await screen.findByRole("heading", { name: "Sample Prospect 1", level: 1 })).toBeVisible();
    expect(screen.getByText("Sample Brand")).toBeVisible();
    const details = within(screen.getByRole("list", { name: "Prospect details" }));
    expect(details.getByText(MASKED)).toBeVisible();
    expect(details.getByText("Not set")).toBeVisible(); // no WhatsApp
    expect(screen.queryByRole("toolbar", { name: "Prospect actions" })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Show the/ })).toBeNull();
    for (const name of ["History", "Follow-ups", "Notes"]) expect(screen.getByRole("tab", { name })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Done" })).toBeNull();
  });

  it("crm.manage without crm.assign: Log activity, Edit and Mark lost, no Assign; never Convert", async () => {
    open(SALES);
    const bar = await toolbar();
    expect(bar.getAllByRole("button").map((button) => button.textContent?.trim())).toEqual(["Log activity", "Edit", "Mark lost"]);
    expect(screen.queryByRole("button", { name: /convert/i })).toBeNull();
  });

  it("a lead gets Assign too", async () => {
    open(LEAD);
    const bar = await toolbar();
    expect(bar.getAllByRole("button").map((button) => button.textContent?.trim())).toEqual(["Log activity", "Edit", "Assign", "Mark lost"]);
  });

  it("crm.assign alone: Assign only", async () => {
    open(crmUser({ "crm.view": "all", "crm.assign": "all" }));
    const bar = await toolbar();
    expect(bar.getAllByRole("button").map((button) => button.textContent?.trim())).toEqual(["Assign"]);
  });
});

const LOST = { ...DETAIL, stage: "lost", lost_reason: "price", lost_at: "2026-12-08T10:00:00Z" };
const lostSheet: Handler = (request, url) => (url.pathname === "/api/crm/prospects/p1/" && request.method === "GET" ? Response.json(LOST) : undefined);

describe("Prospect sheet: a lost prospect allows only Reopen", () => {
  it("the action bar shows Reopen alone, even to a lead holding every CRM permission, and no Show", async () => {
    open(LEAD, lostSheet);
    const bar = await toolbar();
    expect(bar.getAllByRole("button").map((button) => button.textContent?.trim())).toEqual(["Reopen"]);
    expect(screen.getByText("Price")).toBeVisible();
    expect(screen.getByText(MASKED)).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Show the/ })).toBeNull();
  });

  it("the tabs are read-only: no Done, Reschedule or Cancel on follow-ups, and no new note", async () => {
    const user = userEvent.setup();
    open(LEAD, lostSheet);
    await user.click(await screen.findByRole("tab", { name: "Follow-ups" }));
    expect(await screen.findAllByRole("article")).not.toHaveLength(0);
    for (const name of ["Done", "Reschedule", "Cancel"]) expect(screen.queryByRole("button", { name })).toBeNull();
    await user.click(screen.getByRole("tab", { name: "Notes" }));
    expect(await screen.findByText("Prefers evenings.")).toBeVisible();
    expect(screen.queryByLabelText("New note")).toBeNull();
    expect(screen.queryByRole("button", { name: "Add note" })).toBeNull();
  });

  it("crm.assign alone: no action at all on a lost prospect", async () => {
    open(crmUser({ "crm.view": "all", "crm.assign": "all" }), lostSheet);
    expect(await screen.findByRole("heading", { name: "Sample Prospect 1", level: 1 })).toBeVisible();
    expect(screen.queryByRole("toolbar", { name: "Prospect actions" })).toBeNull();
  });

  it("a page opened before someone marked it lost: the server's 409 is said in words", async () => {
    const user = userEvent.setup();
    open(SALES, (request, url) => (url.pathname === "/api/crm/prospects/p1/" && request.method === "PATCH" ? apiError(409, "prospect_lost") : undefined));
    await user.click((await toolbar()).getByRole("button", { name: "Edit" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Edit Sample Prospect 1" }));
    await user.clear(dialog.getByLabelText("Subject"));
    await user.type(dialog.getByLabelText("Subject"), "Chemistry");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    expect(await dialog.findByText("This prospect is lost. Reopen it first.")).toBeVisible();
  });

  it("the same for a new note", async () => {
    const user = userEvent.setup();
    open(SALES, (_request, url) => (url.pathname === "/api/crm/prospects/p1/notes/" ? apiError(409, "prospect_lost") : undefined));
    await user.click(await screen.findByRole("tab", { name: "Notes" }));
    await user.type(await screen.findByLabelText("New note"), "Called back.");
    await user.click(screen.getByRole("button", { name: "Add note" }));
    expect(await screen.findByText("This prospect is lost. Reopen it first.")).toBeVisible();
  });
});

describe("Prospect sheet: states", () => {
  it("a prospect the caller may not see answers 404 and says so", async () => {
    open(SALES, (_request, url) => (url.pathname === "/api/crm/prospects/p1/" ? apiError(404, "not_found") : undefined));
    expect(await screen.findByText("This prospect does not exist, or it is not yours to see")).toBeVisible();
  });

  it("a failed load shows the error with Try again", async () => {
    open(SALES, (_request, url) => (url.pathname === "/api/crm/prospects/p1/" ? apiError(500, "server_error") : undefined));
    expect(await screen.findByText("Could not load this prospect")).toBeVisible();
    expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
  });
});

describe("Prospect sheet: revealing a contact", () => {
  it("Show reveals one field (audited on the server), keeps it out of the store, and Hide forgets it", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/prospects/p1/reveal/", () => Response.json({ field: "phone", value: PHONE }));
    const { store, fetch } = open(SALES, handler);
    await user.click(await screen.findByRole("button", { name: "Show the phone" }));
    expect(await screen.findByText(PHONE)).toBeVisible();
    expect(bodies).toEqual([{ field: "phone" }]);
    expect(JSON.stringify(store.getState())).not.toContain(PHONE);
    expect(requestsOf(fetch).join("\n")).not.toContain("1000000001");
    await user.click(screen.getByRole("button", { name: "Hide the phone" }));
    expect(screen.queryByText(PHONE)).toBeNull();
    expect(screen.getByText(MASKED)).toBeVisible();
  });

  it("a 429 is said in words, and the masked value stays", async () => {
    const user = userEvent.setup();
    open(SALES, (_request, url) => (url.pathname === "/api/crm/prospects/p1/reveal/" ? apiError(429, "throttled") : undefined));
    await user.click(await screen.findByRole("button", { name: "Show the phone" }));
    expect(await screen.findByText(/Too many contact requests for now/)).toBeVisible();
    expect(screen.getByText(MASKED)).toBeVisible();
  });
});

describe("Prospect sheet: tabs", () => {
  it("History shows what people logged, and system rows muted", async () => {
    open(READER);
    const call = (await screen.findByText("Interested in a demo.")).closest("article")!;
    expect(within(call).getByText("Answered")).toBeVisible();
    expect(within(call).getByText("12 min")).toBeVisible();
    expect(call).not.toHaveAttribute("data-system");
    const system = screen.getByText("New → Contacted.").closest("article")!;
    expect(system).toHaveAttribute("data-system", "true");
    expect(system).toHaveClass("text-gray-500");
  });

  it("Follow-ups lists the open ones first, with Done, Reschedule and Cancel on open ones only", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/follow-ups/f1/complete/", () => Response.json({}));
    open(SALES, handler);
    await user.click(await screen.findByRole("tab", { name: "Follow-ups" }));
    const cards = await screen.findAllByRole("article");
    const titles = cards.map((card) => within(card).getByRole("heading").textContent);
    expect(titles).toEqual(["Call back about the demo", "Send the price list"]);
    expect(within(cards[0]!).getByText("Overdue")).toBeVisible();
    expect(within(cards[1]!).queryByRole("button", { name: "Done" })).toBeNull();
    await user.click(within(cards[0]!).getByRole("button", { name: "Done" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 2 }]));
  });

  it("a follow-up that is already closed is refused in words", async () => {
    const user = userEvent.setup();
    open(SALES, (_request, url) => (url.pathname === "/api/crm/follow-ups/f1/cancel/" ? apiError(409, "followup_closed") : undefined));
    await user.click(await screen.findByRole("tab", { name: "Follow-ups" }));
    const card = (await screen.findByRole("heading", { name: "Call back about the demo" })).closest("article")!;
    await user.click(within(card).getByRole("button", { name: "Cancel" }));
    await user.click(await screen.findByRole("button", { name: "Cancel follow-up" }));
    expect(await screen.findByText("This follow-up is already done or cancelled.")).toBeVisible();
  });

  it("Reschedule sends the new day on the version shown", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/follow-ups/f1/reschedule/", () => Response.json({}));
    open(SALES, handler);
    await user.click(await screen.findByRole("tab", { name: "Follow-ups" }));
    const card = (await screen.findByRole("heading", { name: "Call back about the demo" })).closest("article")!;
    await user.click(within(card).getByRole("button", { name: "Reschedule" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.clear(dialog.getByLabelText("Due time"));
    await user.type(dialog.getByLabelText("Due time"), "16:30");
    await user.click(dialog.getByRole("button", { name: "Reschedule" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 2, due_on: "2026-12-07", due_time: "16:30" }]));
  });

  it("Notes shows the notes and adds one", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/prospects/p1/notes/", () => Response.json({}, { status: 201 }));
    const { fetch } = open(SALES, handler);
    await user.click(await screen.findByRole("tab", { name: "Notes" }));
    expect(await screen.findByText("Prefers evenings.")).toBeVisible();
    expect(requestsOf(fetch)).toContain("GET /api/crm/prospects/p1/timeline/?kind=note");
    await user.type(screen.getByLabelText("New note"), "Called from a new number.");
    await user.click(screen.getByRole("button", { name: "Add note" }));
    await waitFor(() => expect(bodies).toEqual([{ body: "Called from a new number." }]));
  });
});

describe("Prospect sheet: log activity", () => {
  async function openDialog(user: ReturnType<typeof userEvent.setup>) {
    await user.click((await toolbar()).getByRole("button", { name: "Log activity" }));
    return within(await screen.findByRole("dialog", { name: "Log activity" }));
  }

  it("logs a call that moves the stage, completes a follow-up and sets the next one, in one request", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/prospects/p1/activities/", () => Response.json({}, { status: 201 }));
    open(SALES, handler);
    const dialog = await openDialog(user);
    await chooseOption(user, dialog.getByRole("combobox", { name: "Outcome" }), "Answered");
    await user.type(dialog.getByLabelText("Duration (minutes)"), "15");
    await user.type(dialog.getByLabelText("What was said"), "Wants a demo next week.");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Move to stage" }), "Contacted");
    await chooseOption(user, await dialog.findByRole("combobox", { name: "Completes follow-up" }), /Call back about the demo/);
    await user.click(dialog.getByLabelText("Set the next follow-up"));
    await user.type(dialog.getByLabelText("Follow-up title"), "Book the demo");
    await user.type(dialog.getByLabelText("Due time"), "11:00");
    await user.click(dialog.getByRole("button", { name: "Due day" }));
    await user.click(document.querySelector<HTMLElement>("button[data-day]:not([disabled])")!);
    await user.click(dialog.getByRole("button", { name: "Log activity" }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toEqual({
      kind: "call", outcome: "answered", duration_minutes: 15, body: "Wants a demo next week.", stage: "contacted", version: 3,
      completes: { id: "f1", version: 2 },
      next_follow_up: { kind: "call", title: "Book the demo", due_on: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/), due_time: "11:00" },
    });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Log activity" })).toBeNull());
  });

  it("a note needs its text and has no outcome", async () => {
    const user = userEvent.setup();
    open(SALES);
    const dialog = await openDialog(user);
    await chooseOption(user, dialog.getByRole("combobox", { name: "Kind" }), "Note");
    expect(dialog.queryByRole("combobox", { name: "Outcome" })).toBeNull();
    expect(dialog.getByRole("button", { name: "Log activity" })).toBeDisabled();
  });

  it("a 409 version conflict says why and offers a reload, keeping what was typed", async () => {
    const user = userEvent.setup();
    const { fetch } = open(SALES, (_request, url) => (url.pathname === "/api/crm/prospects/p1/activities/"
      ? apiError(409, "stale_version", { version: 4, current: { ...DETAIL, version: 4 } }) : undefined));
    const dialog = await openDialog(user);
    await chooseOption(user, dialog.getByRole("combobox", { name: "Outcome" }), "Busy");
    await chooseOption(user, dialog.getByRole("combobox", { name: "Move to stage" }), "Qualified");
    await user.click(dialog.getByRole("button", { name: "Log activity" }));
    expect(await dialog.findByText(/Someone else changed this prospect meanwhile/)).toBeVisible();
    const before = requestsOf(fetch).filter((line) => line === "GET /api/crm/prospects/p1/").length;
    await user.click(dialog.getByRole("button", { name: "Reload" }));
    await waitFor(() => expect(requestsOf(fetch).filter((line) => line === "GET /api/crm/prospects/p1/").length).toBeGreaterThan(before));
    expect(dialog.getByRole("combobox", { name: "Move to stage" })).toHaveTextContent("Qualified");
  });

  it("a refusal is said in words", async () => {
    const user = userEvent.setup();
    open(SALES, (_request, url) => (url.pathname === "/api/crm/prospects/p1/activities/" ? apiError(409, "prospect_lost") : undefined));
    const dialog = await openDialog(user);
    await chooseOption(user, dialog.getByRole("combobox", { name: "Outcome" }), "Busy");
    await user.click(dialog.getByRole("button", { name: "Log activity" }));
    expect(await dialog.findByText("This prospect is lost. Reopen it first.")).toBeVisible();
  });
});

describe("Prospect sheet: mark lost, reopen, assign, edit", () => {
  it("mark lost asks for a description when the reason needs one", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/prospects/p1/lost/", () => Response.json(DETAIL));
    open(SALES, handler);
    await user.click((await toolbar()).getByRole("button", { name: "Mark lost" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Mark Sample Prospect 1 lost" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Reason" }), "Other");
    const confirm = dialog.getByRole("button", { name: "Mark lost" });
    expect(confirm).toBeDisabled();
    await user.type(dialog.getByLabelText("Description"), "Moved abroad.");
    await user.click(confirm);
    await waitFor(() => expect(bodies).toEqual([{ version: 3, reason: "other", description: "Moved abroad." }]));
  });

  it("mark lost on a stale version says so and retries on the current one", async () => {
    const user = userEvent.setup();
    const versions: number[] = [];
    open(SALES, async (request, url) => {
      if (url.pathname !== "/api/crm/prospects/p1/lost/") return undefined;
      const body = await request.json() as { version: number };
      versions.push(body.version);
      return versions.length === 1 ? apiError(409, "stale_version", { version: 5, current: { ...DETAIL, version: 5 } }) : Response.json(DETAIL);
    });
    await user.click((await toolbar()).getByRole("button", { name: "Mark lost" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Mark Sample Prospect 1 lost" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Reason" }), "Price");
    await user.click(dialog.getByRole("button", { name: "Mark lost" }));
    expect(await dialog.findByText(/Someone else changed this prospect meanwhile/)).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Mark lost" }));
    await waitFor(() => expect(versions).toEqual([3, 5]));
  });

  it("reopen confirms, and its refusal is said in words", async () => {
    const user = userEvent.setup();
    open(LEAD, (request, url) => {
      if (url.pathname === "/api/crm/prospects/p1/" && request.method === "GET") return Response.json({ ...DETAIL, stage: "lost", lost_reason: "price" });
      if (url.pathname === "/api/crm/prospects/p1/reopen/") return apiError(409, "not_lost");
      return undefined;
    });
    await user.click((await toolbar()).getByRole("button", { name: "Reopen" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Reopen" }));
    expect(await screen.findByText("Only a lost prospect can be reopened.")).toBeVisible();
  });

  it("assign one prospect, on its version", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/prospects/p1/assign/", () => Response.json({ ...DETAIL, assignee: "u2", assignee_name: "Sample Seller" }));
    open(LEAD, handler);
    await user.click((await toolbar()).getByRole("button", { name: "Assign" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Assign Sample Prospect 1" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Assign to" }), "Sample Seller");
    await user.click(dialog.getByRole("button", { name: "Assign" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 3, assignee: "u2" }]));
  });

  it("assign refused: the person cannot see the prospect", async () => {
    const user = userEvent.setup();
    open(LEAD, (_request, url) => (url.pathname === "/api/crm/prospects/p1/assign/" ? apiError(400, "assignee_cannot_see") : undefined));
    await user.click((await toolbar()).getByRole("button", { name: "Assign" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Assign Sample Prospect 1" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Assign to" }), "Nobody (unassigned)");
    await user.click(dialog.getByRole("button", { name: "Assign" }));
    expect(await dialog.findByText(/they can't see it/)).toBeVisible();
  });

  it("assigning away from an 'own' assigner (204) goes back to the list", async () => {
    const user = userEvent.setup();
    const { router } = open(crmUser({ "crm.view": "own", "crm.manage": "own", "crm.assign": "all" }),
      (_request, url) => (url.pathname === "/api/crm/prospects/p1/assign/" ? new Response(null, { status: 204 }) : undefined));
    await user.click((await toolbar()).getByRole("button", { name: "Assign" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Assign Sample Prospect 1" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Assign to" }), "Sample Seller");
    await user.click(dialog.getByRole("button", { name: "Assign" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/crm"));
  });

  it("Edit opens the same form, sends only what changed, and a new contact in the body", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/prospects/p1/", () => Response.json(DETAIL), "PATCH");
    open(SALES, handler);
    await user.click((await toolbar()).getByRole("button", { name: "Edit" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Edit Sample Prospect 1" }));
    expect(dialog.getByLabelText("Name")).toHaveValue("Sample Prospect 1");
    expect(dialog.getByLabelText("Phone")).toHaveValue(""); // never sent in clear: empty keeps it
    expect(dialog.getByText(`Leave empty to keep the current one (${MASKED}).`)).toBeVisible();
    await user.clear(dialog.getByLabelText("Subject"));
    await user.type(dialog.getByLabelText("Subject"), "Chemistry");
    await user.type(dialog.getByLabelText("WhatsApp"), "+201000000002");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 3, subject: "Chemistry", whatsapp: "+201000000002" }]));
  });

  it("Edit's duplicate refusal never repeats the value", async () => {
    const user = userEvent.setup();
    open(SALES, (request, url) => (url.pathname === "/api/crm/prospects/p1/" && request.method === "PATCH" ? apiError(409, "duplicate_contact") : undefined));
    await user.click((await toolbar()).getByRole("button", { name: "Edit" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Edit Sample Prospect 1" }));
    await user.type(dialog.getByLabelText("Email"), "taken@example.test");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    const alert = await dialog.findByText(/already exists/);
    expect(alert.textContent).not.toContain("taken@example.test");
  });
});
