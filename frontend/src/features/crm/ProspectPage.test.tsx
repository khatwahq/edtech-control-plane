import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, chooseOption, requestsOf } from "@/test/api";
import { DETAIL, LEAD, MASKED, NOTE, PHONE, READER, SALES, crmServer, crmUser } from "@/test/crm";
import { renderApp } from "@/test/renderApp";

type Handler = Parameters<typeof crmServer>[0];

function open(me = LEAD, handler?: Handler) {
  return renderApp("/crm/leads/p1", me, crmServer(handler));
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
  return within(await screen.findByRole("toolbar", { name: "Lead actions" }));
}

const names = (bar: Awaited<ReturnType<typeof toolbar>>) => bar.getAllByRole("button").map((button) => button.textContent?.trim());

describe("Lead page: what each person may do", () => {
  it("a reader sees who it is, the masked contacts and the story, but no action and no Show", async () => {
    open(READER);
    expect(await screen.findByRole("heading", { name: "Sample Prospect 1", level: 1 })).toBeVisible();
    expect(screen.getByText("Sample Brand")).toBeVisible();
    expect(screen.getByText(MASKED)).toBeVisible();
    expect(screen.getByText("Not set")).toBeVisible(); // no WhatsApp
    expect(screen.queryByRole("toolbar", { name: "Lead actions" })).toBeNull();
    expect(screen.queryByRole("button", { name: /^(Show the|Mark as lost|Edit|Done)/ })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Log action" })).toBeNull();
    for (const name of ["Follow-ups", "Timeline", "Contact"]) expect(screen.getByRole("heading", { name })).toBeVisible();
    for (const step of within(screen.getByRole("list", { name: "Stage" })).getAllByRole("button")) expect(step).toBeDisabled();
  });

  it("crm.manage without crm.assign: the contacts, Log action, Edit and Mark as lost; the owner is only said; never Convert", async () => {
    open(SALES);
    expect(names(await toolbar())).toEqual(["Call", "Email", "Log action"]); // no WhatsApp number to show
    expect(await screen.findByRole("button", { name: "Mark as lost" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Edit" })).toBeVisible();
    expect(screen.queryByRole("combobox", { name: "Owner" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Convert to client" })).toBeNull();
  });

  it("crm.assign alone: the owner only", async () => {
    open(crmUser({ "crm.view": "all", "crm.assign": "all" }));
    expect(await screen.findByRole("combobox", { name: "Owner" })).toBeVisible();
    expect(screen.queryByRole("toolbar", { name: "Lead actions" })).toBeNull();
  });
});

const LOST = { ...DETAIL, stage: "lost", lost_reason: "price", lost_at: "2026-12-08T10:00:00Z" };
const lostSheet: Handler = (request, url) => (url.pathname === "/api/crm/prospects/p1/" && request.method === "GET" ? Response.json(LOST) : undefined);

describe("Lead page: a lost lead allows only Reopen", () => {
  it("shows Reopen alone, even to a person holding every CRM permission, why it was lost, and no Show", async () => {
    open(LEAD, lostSheet);
    expect(names(await toolbar())).toEqual(["Reopen"]);
    expect(await screen.findByText("Price")).toBeVisible();
    expect(screen.getByRole("note")).toHaveTextContent(/^Lost on 8 Dec 2026/);
    expect(screen.getByText(MASKED)).toBeVisible();
    expect(await screen.findByText("Call back about the demo")).toBeVisible();
    for (const name of [/^Show the/, "Done", "Snooze", "Cancel", "Edit", "Mark as lost"]) expect(screen.queryByRole("button", { name })).toBeNull();
    expect(screen.queryByRole("combobox", { name: "Owner" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Log action" })).toBeNull();
  });

  it("crm.assign alone: no action at all on a lost lead", async () => {
    open(crmUser({ "crm.view": "all", "crm.assign": "all" }), lostSheet);
    expect(await screen.findByRole("heading", { name: "Sample Prospect 1", level: 1 })).toBeVisible();
    expect(screen.queryByRole("toolbar", { name: "Lead actions" })).toBeNull();
    expect(screen.queryByRole("combobox", { name: "Owner" })).toBeNull();
  });

  it("a page opened before someone marked it lost: the server's 409 is said in words", async () => {
    const user = userEvent.setup();
    open(SALES, (request, url) => (url.pathname === "/api/crm/prospects/p1/" && request.method === "PATCH" ? apiError(409, "prospect_lost") : undefined));
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Edit Sample Prospect 1" }));
    await user.clear(dialog.getByLabelText("Subject"));
    await user.type(dialog.getByLabelText("Subject"), "Chemistry");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    expect(await dialog.findByText("This lead is lost. Reopen it first.")).toBeVisible();
  });
});

describe("Lead page: states", () => {
  it("a lead the caller may not see answers 404 and says so", async () => {
    open(SALES, (_request, url) => (url.pathname === "/api/crm/prospects/p1/" ? apiError(404, "not_found") : undefined));
    expect(await screen.findByText("This lead does not exist, or it is not yours to see")).toBeVisible();
    expect(screen.queryByText(/connection problem/)).toBeNull();
  });

  it("a failed load shows the error with Try again", async () => {
    open(SALES, (_request, url) => (url.pathname === "/api/crm/prospects/p1/" ? apiError(500, "server_error") : undefined));
    expect(await screen.findByText("Could not load this lead")).toBeVisible();
    expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
  });
});

describe("Lead page: revealing a contact", () => {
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
    expect(await screen.findByText("Too many contact requests. Try again later.")).toBeVisible();
    expect(screen.getByText(MASKED)).toBeVisible();
  });
});

describe("Lead page: the header's contact buttons", () => {
  it("Call shows the number under the name and in the contacts, with one recorded request however often it is pressed", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/prospects/p1/reveal/", () => Response.json({ field: "phone", value: PHONE }));
    const { store } = open(SALES, handler);
    const call = (await toolbar()).getByRole("button", { name: "Call" });
    await user.dblClick(call);
    expect(await screen.findAllByText(PHONE)).toHaveLength(2);
    await user.click(call);
    expect(bodies).toEqual([{ field: "phone" }]);
    expect(JSON.stringify(store.getState())).not.toContain(PHONE);
  });
});

describe("Lead page: the timeline", () => {
  it("shows what people logged under its day, and what was recorded with the stages before and after", async () => {
    open(READER);
    const call = (await screen.findByText("Interested in a demo.")).closest("article")!;
    expect(within(call).getByText("Answered")).toBeVisible();
    expect(within(call).getByText("12 min")).toBeVisible();
    expect(call).not.toHaveAttribute("data-system");
    const moved = screen.getByRole("heading", { name: "Stage changed" }).closest("article")!;
    expect(moved).toHaveAttribute("data-system", "true");
    expect(moved).toHaveTextContent(/New.*Contacted/);
    expect(screen.getAllByRole("heading", { level: 3 }).map((day) => day.textContent)).toEqual(["8 Dec 2026", "2 Dec 2026"]);
  });

  it("narrows to one kind, asked of the server", async () => {
    const user = userEvent.setup();
    const { fetch } = open(READER);
    await user.click(within(await screen.findByRole("group", { name: "Show in the timeline" })).getByRole("button", { name: "Notes" }));
    expect(await screen.findByText("Prefers evenings.")).toBeVisible();
    expect(requestsOf(fetch)).toContain("GET /api/crm/prospects/p1/timeline/?kind=note");
  });

  it("older rows come when asked, and a day that goes on is not named again", async () => {
    const user = userEvent.setup();
    open(READER, (_request, url) => {
      if (url.pathname !== "/api/crm/prospects/p1/timeline/") return undefined;
      const second = url.searchParams.get("page") === "2";
      return Response.json({ count: 2, next: second ? null : "http://testserver/?page=2", previous: null, results: [{ ...NOTE, id: second ? "n2" : "n1", body: second ? "The older one." : "The newer one." }] });
    });
    expect(await screen.findByText("The newer one.")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Show the older ones" }));
    expect(await screen.findByText("The older one.")).toBeVisible();
    expect(screen.getAllByRole("heading", { level: 3 })).toHaveLength(1);
  });
});

describe("Lead page: follow-ups", () => {
  const rowOf = async (title: string) => within((await screen.findByText(title)).closest("li")!);

  it("lists the open ones first, with Done, Snooze and Cancel on open ones only", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/follow-ups/f1/complete/", () => Response.json({}));
    open(SALES, handler);
    const late = await rowOf("Call back about the demo");
    expect(late.getByText(/^Overdue · 7 Dec, 2:00 PM$/)).toBeVisible();
    const done = await rowOf("Send the price list");
    expect(done.getByText("Done on time · 1 Dec")).toBeVisible();
    expect(done.queryByRole("button")).toBeNull();
    await user.click(late.getByRole("button", { name: "Done" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 2 }]));
  });

  it("one that is already closed is refused in words", async () => {
    const user = userEvent.setup();
    open(SALES, (_request, url) => (url.pathname === "/api/crm/follow-ups/f1/cancel/" ? apiError(409, "followup_closed") : undefined));
    await user.click((await rowOf("Call back about the demo")).getByRole("button", { name: "Cancel" }));
    await user.click(await screen.findByRole("button", { name: "Cancel follow-up" }));
    expect(await screen.findByText("This follow-up is already done or cancelled.")).toBeVisible();
  });

  it("Snooze sends the new day on the version shown", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/follow-ups/f1/reschedule/", () => Response.json({}));
    open(SALES, handler);
    await user.click((await rowOf("Call back about the demo")).getByRole("button", { name: "Snooze" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.clear(dialog.getByLabelText("Due time"));
    await user.type(dialog.getByLabelText("Due time"), "16:30");
    await user.click(dialog.getByRole("button", { name: "Snooze" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 2, due_on: "2026-12-07", due_time: "16:30" }]));
  });
});

describe("Lead page: the stages", () => {
  it("one press moves the lead, on its version; the last stage is only for the conversion", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/prospects/p1/stage/", () => Response.json({ ...DETAIL, stage: "qualified" }));
    open(SALES, handler);
    const steps = within(await screen.findByRole("list", { name: "Stage" }));
    expect((await steps.findByRole("button", { name: "New" })).closest("li")).toHaveAttribute("aria-current", "step");
    expect(steps.getByRole("button", { name: "Converted" })).toBeDisabled();
    await user.click(steps.getByRole("button", { name: "Qualified" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 3, stage: "qualified" }]));
  });

  it("a stale version is said in words, with a reload", async () => {
    const user = userEvent.setup();
    open(SALES, (_request, url) => (url.pathname === "/api/crm/prospects/p1/stage/" ? apiError(409, "stale_version", { version: 4 }) : undefined));
    await user.click(await within(await screen.findByRole("list", { name: "Stage" })).findByRole("button", { name: "Contacted" }));
    expect(await screen.findByText(/Someone else changed this lead meanwhile/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Reload" }));
    await waitFor(() => expect(screen.queryByText(/Someone else changed this lead meanwhile/)).toBeNull());
  });
});

describe("Lead page: the action's card", () => {
  it("logs from the page itself, then starts clean", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/prospects/p1/activities/", () => Response.json({}, { status: 201 }));
    open(SALES, handler);
    const card = () => within(screen.getByRole("heading", { name: "Log action" }).closest("section")!);
    await screen.findByRole("heading", { name: "Log action" });
    await card().findByRole("checkbox");
    await user.click(card().getByRole("radio", { name: "Busy" }));
    await user.click(card().getByRole("radio", { name: "No follow-up" }));
    await user.click(card().getByRole("button", { name: "Save" }));
    await waitFor(() => expect(bodies).toEqual([{ kind: "call", outcome: "busy", completes: { id: "f1", version: 2 } }]));
    await waitFor(() => expect(card().getByRole("radio", { name: "Busy" })).not.toBeChecked());
  });
});

describe("Lead page: log action", () => {
  async function openSheet(user: ReturnType<typeof userEvent.setup>) {
    await user.click((await toolbar()).getByRole("button", { name: "Log action" }));
    const sheet = within(await screen.findByRole("dialog", { name: /Log action/ }));
    await sheet.findByRole("checkbox"); // the lead's follow-ups are loaded
    return sheet;
  }
  const pick = (user: ReturnType<typeof userEvent.setup>, sheet: ReturnType<typeof within>, group: string, name: RegExp | string) =>
    user.click(within(sheet.getByRole("radiogroup", { name: group })).getByRole("radio", { name }));

  it("logs a call that moves the stage, closes the due follow-up and sets the next one, in one request", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/prospects/p1/activities/", () => Response.json({}, { status: 201 }));
    open(SALES, handler);
    const sheet = await openSheet(user);
    expect(sheet.getByText("Interested in a demo.")).toBeVisible(); // the last time
    const save = sheet.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    await pick(user, sheet, "Result", "Answered");
    expect(save).toBeDisabled(); // a lead being worked says its next step
    expect(sheet.getByText("Choose the next step.")).toBeVisible();
    await user.type(sheet.getByLabelText("What was said?"), "Wants a demo next week.");
    await pick(user, sheet, "Stage", "Contacted");
    expect(sheet.getByText("Was: New")).toBeVisible();
    await pick(user, sheet, "Next step", "Tomorrow");
    await user.type(sheet.getByLabelText("What for?"), "Book the demo");
    await user.click(save);
    await waitFor(() => expect(bodies).toEqual([{
      kind: "call", outcome: "answered", body: "Wants a demo next week.", stage: "contacted", version: 3, completes: { id: "f1", version: 2 },
      next_follow_up: { kind: "call", title: "Book the demo", due_on: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/), due_time: "11:00" },
    }]));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("a note needs its text, has no result, and leaves the follow-up open", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/prospects/p1/activities/", () => Response.json({}, { status: 201 }));
    open(SALES, handler);
    const sheet = await openSheet(user);
    await user.keyboard("4");
    expect(sheet.queryByRole("radiogroup", { name: "Result" })).toBeNull();
    expect(sheet.getByRole("checkbox")).not.toBeChecked();
    expect(sheet.getByRole("button", { name: "Save" })).toBeDisabled();
    await user.type(sheet.getByLabelText("The note"), "Prefers 4 pm."); // a digit typed in the note stays text
    await user.keyboard("{Control>}{Enter}{/Control}");
    await waitFor(() => expect(bodies).toEqual([{ kind: "note", body: "Prefers 4 pm." }]));
  });

  it("links the stages and the lost reasons to the lists they are kept in", async () => {
    const user = userEvent.setup();
    open(SALES);
    const sheet = await openSheet(user);
    const link = (name: RegExp) => sheet.queryByRole("link", { name });
    expect(link(/^Manage this list: Sales stages/)).toHaveAttribute("href", "/pipeline");
    expect(link(/^Manage this list: Sales stages/)).toHaveAttribute("target", "_blank"); // what was typed stays
    expect(link(/Lost reasons/)).toBeNull();
    await pick(user, sheet, "Stage", "Lost");
    expect(link(/^Manage this list: Lost reasons/)).toHaveAttribute("href", "/pipeline?tab=lost-reasons");
  });

  it("marks the lead lost in the same request, with a reason and no next step", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/prospects/p1/activities/", () => Response.json({}, { status: 201 }));
    open(SALES, handler);
    const sheet = await openSheet(user);
    await pick(user, sheet, "Result", "Not interested");
    await pick(user, sheet, "Stage", "Lost");
    expect(sheet.queryByRole("radiogroup", { name: "Next step" })).toBeNull();
    await pick(user, sheet, "Why was the lead lost?", "Other");
    expect(sheet.getByRole("button", { name: "Save" })).toBeDisabled(); // this reason needs its description
    await user.type(sheet.getByLabelText("More about the reason"), "Moved abroad.");
    await user.click(sheet.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(bodies).toEqual([{
      kind: "call", outcome: "not_interested", version: 3, completes: { id: "f1", version: 2 }, lost: { reason: "other", description: "Moved abroad." },
    }]));
  });

  it("offers Won only to a person who may make clients", async () => {
    const user = userEvent.setup();
    open(SALES);
    const sheet = await openSheet(user);
    expect(within(sheet.getByRole("radiogroup", { name: "Stage" })).getAllByRole("radio").map((chip) => chip.textContent)).toEqual(["New", "Contacted", "Qualified", "Lost"]);
  });

  it("asks before it closes on something typed", async () => {
    const user = userEvent.setup();
    open(SALES);
    const sheet = await openSheet(user);
    await user.type(sheet.getByLabelText("What was said?"), "Half a sentence");
    await user.keyboard("{Escape}");
    expect(sheet.getByText("Close without saving what you wrote?")).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Go on" }));
    expect(sheet.getByLabelText("What was said?")).toHaveValue("Half a sentence");
    await user.click(sheet.getByRole("button", { name: "Cancel" }));
    await user.click(sheet.getByRole("button", { name: "Close without saving" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("a 409 version conflict says why and offers a reload, keeping what was typed", async () => {
    const user = userEvent.setup();
    const { fetch } = open(SALES, (_request, url) => (url.pathname === "/api/crm/prospects/p1/activities/"
      ? apiError(409, "stale_version", { version: 4, current: { ...DETAIL, version: 4 } }) : undefined));
    const sheet = await openSheet(user);
    await pick(user, sheet, "Result", "Busy");
    await pick(user, sheet, "Stage", "Qualified");
    await pick(user, sheet, "Next step", "No follow-up");
    await user.click(sheet.getByRole("button", { name: "Save" }));
    expect(await sheet.findByText(/Someone else changed this lead meanwhile/)).toBeVisible();
    const before = requestsOf(fetch).filter((line) => line === "GET /api/crm/prospects/p1/").length;
    await user.click(sheet.getByRole("button", { name: "Reload" }));
    await waitFor(() => expect(requestsOf(fetch).filter((line) => line === "GET /api/crm/prospects/p1/").length).toBeGreaterThan(before));
    expect(sheet.getByRole("radio", { name: "Qualified" })).toBeChecked();
  });

  it("a refusal is said in words", async () => {
    const user = userEvent.setup();
    open(SALES, (_request, url) => (url.pathname === "/api/crm/prospects/p1/activities/" ? apiError(409, "prospect_lost") : undefined));
    const sheet = await openSheet(user);
    await pick(user, sheet, "Result", "Busy");
    await pick(user, sheet, "Next step", "In 2 hours");
    await user.click(sheet.getByRole("button", { name: "Save" }));
    expect(await sheet.findByText("This lead is lost. Reopen it first.")).toBeVisible();
  });
});

describe("Lead page: mark lost, reopen, assign, edit", () => {
  it("mark lost asks for a description when the reason needs one", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/prospects/p1/lost/", () => Response.json(DETAIL));
    open(SALES, handler);
    await user.click(await screen.findByRole("button", { name: "Mark as lost" }));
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
    await user.click(await screen.findByRole("button", { name: "Mark as lost" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Mark Sample Prospect 1 lost" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Reason" }), "Price");
    await user.click(dialog.getByRole("button", { name: "Mark lost" }));
    expect(await dialog.findByText(/Someone else changed this lead meanwhile/)).toBeVisible();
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
    expect(await screen.findByText("Only a lost lead can be reopened.")).toBeVisible();
  });

  const give = async (user: ReturnType<typeof userEvent.setup>, name: string) => {
    const owner = await screen.findByRole("combobox", { name: "Owner" });
    await waitFor(() => expect(owner).toHaveTextContent("Op Erator"));
    await chooseOption(user, owner, name);
  };

  it("choosing an owner assigns the lead, on its version", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/prospects/p1/assign/", () => Response.json({ ...DETAIL, assignee: "u2", assignee_name: "Sample Seller" }));
    open(LEAD, handler);
    await give(user, "Sample Seller");
    await waitFor(() => expect(bodies).toEqual([{ version: 3, assignee: "u2" }]));
  });

  it("assign refused: the person cannot see the lead", async () => {
    const user = userEvent.setup();
    open(LEAD, (_request, url) => (url.pathname === "/api/crm/prospects/p1/assign/" ? apiError(400, "assignee_cannot_see") : undefined));
    await give(user, "Unassigned");
    expect(await screen.findByText(/they can't see it/)).toBeVisible();
  });

  it("assigning away from an 'own' assigner (204) goes back to the list", async () => {
    const user = userEvent.setup();
    const { router } = open(crmUser({ "crm.view": "own", "crm.manage": "own", "crm.assign": "all" }),
      (_request, url) => (url.pathname === "/api/crm/prospects/p1/assign/" ? new Response(null, { status: 204 }) : undefined));
    await give(user, "Sample Seller");
    await waitFor(() => expect(router.state.location.pathname).toBe("/crm/leads"));
  });

  it("Edit opens the same form, sends only what changed, and a new contact in the body", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture("/api/crm/prospects/p1/", () => Response.json(DETAIL), "PATCH");
    open(SALES, handler);
    await user.click(await screen.findByRole("button", { name: "Edit" }));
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
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Edit Sample Prospect 1" }));
    await user.type(dialog.getByLabelText("Email"), "taken@example.test");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    const alert = await dialog.findByText(/already exists/);
    expect(alert.textContent).not.toContain("taken@example.test");
  });
});
