import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError } from "@/test/api";
import { DETAIL, LEAD, SALES, crmServer, crmUser } from "@/test/crm";
import { renderApp } from "@/test/renderApp";

type Handler = Parameters<typeof crmServer>[0];

const CONVERTER = crmUser({ "crm.view": "all", "crm.manage": "all", "crm.assign": "all", "clients.manage": "all" });
const CONVERTER_WITH_FINANCE = crmUser({ "crm.view": "all", "crm.manage": "all", "clients.manage": "all", "finance.view": "all" });
const PATH = "/api/crm/prospects/p1/convert/";
const CONVERTED = {
  ...DETAIL, stage: "converted", version: 4, converted_client: "c9", converted_client_name: "Sample Teacher Brand",
  converted_at: "2026-12-09T10:00:00Z",
};

/** Captures the convert requests' bodies, answering each with `answer`. */
function capture(answer: (count: number) => Response | Promise<Response>) {
  const bodies: Record<string, unknown>[] = [];
  const handler: Handler = async (request, url) => {
    if (url.pathname !== PATH || request.method !== "POST") return undefined;
    bodies.push(await request.json() as Record<string, unknown>);
    return answer(bodies.length);
  };
  return { bodies, handler };
}

function open(me = CONVERTER, handler?: Handler) {
  return renderApp("/crm/leads/p1", me, crmServer(handler));
}

async function openDialog(user: ReturnType<typeof userEvent.setup>) {
  const bar = within(await screen.findByRole("toolbar", { name: "Lead actions" }));
  await user.click(bar.getByRole("button", { name: "Convert to client" }));
  return within(await screen.findByRole("dialog", { name: "Convert Sample Prospect 1 to a client" }));
}

/** The slug is prefilled from the name: replace it with what this test types. */
async function typeSlug(user: ReturnType<typeof userEvent.setup>, dialog: ReturnType<typeof within>, slug: string) {
  await user.clear(dialog.getByLabelText("Slug"));
  await user.type(dialog.getByLabelText("Slug"), slug);
}

describe("Convert to client: who sees it", () => {
  it("crm.manage with clients.manage gets Convert to client on an open lead", async () => {
    open(CONVERTER);
    const bar = within(await screen.findByRole("toolbar", { name: "Lead actions" }));
    expect(bar.getAllByRole("button").map((button) => button.textContent?.trim()))
      .toEqual(["Log action", "Edit", "Assign", "Convert to client", "Mark lost"]);
  });

  it.each([
    ["crm.manage without clients.manage", LEAD],
    ["clients.manage without crm.manage", crmUser({ "crm.view": "all", "clients.manage": "all" })],
    ["own-scope sales without clients.manage", SALES],
  ])("%s: no Convert", async (_name, me) => {
    open(me);
    expect(await screen.findByRole("heading", { name: "Sample Prospect 1", level: 1 })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Convert to client" })).toBeNull();
  });

  it("a lost lead: no Convert", async () => {
    open(CONVERTER, (request, url) => (url.pathname === "/api/crm/prospects/p1/" && request.method === "GET"
      ? Response.json({ ...DETAIL, stage: "lost", lost_reason: "price", lost_at: "2026-12-08T10:00:00Z" }) : undefined));
    const bar = within(await screen.findByRole("toolbar", { name: "Lead actions" }));
    expect(bar.queryByRole("button", { name: "Convert to client" })).toBeNull();
  });
});

describe("Convert to client: the dialog", () => {
  it("prefills the brand as the client's name, copies the contact by default, and needs a valid typed slug", async () => {
    const user = userEvent.setup();
    open();
    const dialog = await openDialog(user);
    expect(dialog.getByLabelText("Client name")).toHaveValue("Sample Brand");
    expect(dialog.getByRole("checkbox", { name: "Copy the contact to the client" })).toBeChecked();
    expect(dialog.getByText(/customer client in UAT/)).toBeVisible();
    expect(dialog.getByText("What stays on the lead")).toBeVisible();
    const convert = dialog.getByRole("button", { name: "Convert" });
    expect(dialog.getByLabelText("Slug")).toHaveValue("sample-brand");
    await typeSlug(user, dialog, "Sample_Teacher");
    expect(dialog.getByText(/^Lower-case letters, digits and single hyphens only/)).toBeVisible();
    expect(convert).toBeDisabled();
    await user.clear(dialog.getByLabelText("Slug"));
    await typeSlug(user, dialog, "mirror");
    expect(dialog.getByText(/reserved for a service account/)).toBeVisible();
    expect(convert).toBeDisabled();
    await user.clear(dialog.getByLabelText("Slug"));
    await typeSlug(user, dialog, "sample-teacher");
    expect(convert).toBeEnabled();
  });

  it("prefills the slug from the client name, follows the name live, and stops once the slug is edited by hand", async () => {
    const user = userEvent.setup();
    open();
    const dialog = await openDialog(user);
    const name = dialog.getByLabelText("Client name");
    const slug = dialog.getByLabelText("Slug");
    expect(slug).toHaveValue("sample-brand"); // from the client name, not the contact's name
    await user.clear(name);
    await user.type(name, "Sample Brand 03");
    expect(slug).toHaveValue("sample-brand-03");
    await user.type(slug, "-x");
    expect(slug).toHaveValue("sample-brand-03-x");
    await user.type(name, " More");
    expect(slug).toHaveValue("sample-brand-03-x");
    expect(name).toHaveValue("Sample Brand 03 More");
  });

  it("the name falls back to the lead's name when there is no brand", async () => {
    const user = userEvent.setup();
    open(CONVERTER, (request, url) => (url.pathname === "/api/crm/prospects/p1/" && request.method === "GET"
      ? Response.json({ ...DETAIL, brand_name: "" }) : undefined));
    const dialog = await openDialog(user);
    expect(dialog.getByLabelText("Client name")).toHaveValue("Sample Prospect 1");
  });

  it("sends the slug, the name, copy_contact and the version; the success links to the client", async () => {
    const user = userEvent.setup();
    const { bodies, handler } = capture(() => Response.json({ prospect: CONVERTED, client: "c9" }, { status: 201 }));
    open(CONVERTER, handler);
    const dialog = await openDialog(user);
    await user.clear(dialog.getByLabelText("Client name"));
    await user.type(dialog.getByLabelText("Client name"), "  Sample Teacher Brand ");
    await user.click(dialog.getByRole("checkbox", { name: "Copy the contact to the client" }));
    await typeSlug(user, dialog, "sample-teacher");
    await user.click(dialog.getByRole("button", { name: "Convert" }));
    const done = within(await screen.findByRole("dialog", { name: "Sample Prospect 1 is now a client" }));
    expect(bodies).toEqual([{ version: 3, slug: "sample-teacher", name: "Sample Teacher Brand", copy_contact: false }]);
    expect(done.getByRole("link", { name: "Open Sample Teacher Brand" })).toHaveAttribute("href", "/clients/c9");
    expect(done.queryByRole("link", { name: "Record the contract" })).toBeNull(); // no finance permission
  });

  it("the success outlives the refetch that shows the lead converted; once closed, Convert is gone", async () => {
    const user = userEvent.setup();
    let convertedYet = false;
    const { handler: post } = capture(() => { convertedYet = true; return Response.json({ prospect: CONVERTED, client: "c9" }, { status: 201 }); });
    const handler: Handler = (request, url) => (url.pathname === "/api/crm/prospects/p1/" && request.method === "GET" && convertedYet
      ? Response.json(CONVERTED) : post(request, url));
    open(CONVERTER, handler);
    const dialog = await openDialog(user);
    await typeSlug(user, dialog, "sample-teacher");
    await user.click(dialog.getByRole("button", { name: "Convert" }));
    const done = within(await screen.findByRole("dialog", { name: "Sample Prospect 1 is now a client" }));
    expect(await screen.findByRole("note", { hidden: true })).toHaveTextContent(/Converted to Sample Teacher Brand/); // the refetch landed
    expect(done.getByRole("link", { name: "Open Sample Brand" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Convert to client", hidden: true })).toBeNull(); // no trigger behind it
    await user.click(done.getAllByRole("button", { name: "Close" }).at(-1)!); // the footer Close (the X is named Close too)
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.queryByRole("button", { name: "Convert to client" })).toBeNull();
  });

  it("for a finance reader, the success links to the client's finance page to record the contract", async () => {
    const user = userEvent.setup();
    const { handler } = capture(() => Response.json({ prospect: CONVERTED, client: "c9" }, { status: 201 }));
    open(CONVERTER_WITH_FINANCE, handler);
    const dialog = await openDialog(user);
    await typeSlug(user, dialog, "sample-teacher");
    await user.click(dialog.getByRole("button", { name: "Convert" }));
    const done = within(await screen.findByRole("dialog", { name: "Sample Prospect 1 is now a client" }));
    expect(done.getByRole("link", { name: "Record the contract" })).toHaveAttribute("href", "/finance/contracts/c9");
    expect(done.getByRole("link", { name: "Open Sample Brand" })).toHaveAttribute("href", "/clients/c9"); // the prefilled name
  });

  it("a double click sends one request: Convert is disabled while it runs", async () => {
    const user = userEvent.setup();
    let finish: (response: Response) => void = () => undefined;
    const { bodies, handler } = capture(() => new Promise<Response>((resolve) => { finish = resolve; }));
    open(CONVERTER, handler);
    const dialog = await openDialog(user);
    await typeSlug(user, dialog, "sample-teacher");
    const convert = dialog.getByRole("button", { name: "Convert" });
    await user.dblClick(convert);
    expect(await dialog.findByRole("button", { name: "Converting…" })).toBeDisabled();
    await user.click(dialog.getByRole("button", { name: "Converting…" }));
    finish(Response.json({ prospect: CONVERTED, client: "c9" }, { status: 201 }));
    expect(await screen.findByRole("dialog", { name: "Sample Prospect 1 is now a client" })).toBeVisible();
    expect(bodies).toHaveLength(1);
  });
});

describe("Convert to client: refusals in words", () => {
  async function refusedWith(response: (count: number) => Response, slug = "sample-teacher") {
    const user = userEvent.setup();
    const { bodies, handler } = capture(response);
    open(CONVERTER, handler);
    const dialog = await openDialog(user);
    await typeSlug(user, dialog, slug);
    await user.click(dialog.getByRole("button", { name: "Convert" }));
    return { user, dialog, bodies };
  }

  it("a taken slug: says so, keeps what was typed, and a new slug can be tried", async () => {
    const { user, dialog, bodies } = await refusedWith(() => apiError(409, "slug_taken"));
    expect(await dialog.findByText("Another client already has this slug. Nothing was created: choose another slug.")).toBeVisible();
    expect(dialog.getByLabelText("Slug")).toHaveValue("sample-teacher");
    await user.clear(dialog.getByLabelText("Slug"));
    await typeSlug(user, dialog, "sample-teacher-2");
    await user.click(dialog.getByRole("button", { name: "Convert" }));
    await waitFor(() => expect(bodies).toHaveLength(2));
    expect(bodies[1]).toMatchObject({ slug: "sample-teacher-2", version: 3 });
  });

  it("the server's field error on the slug shows under the field", async () => {
    const { dialog } = await refusedWith(() => Response.json(
      { status: 400, code: "invalid", message: "Invalid.", fields: { slug: ["This name is reserved for a service account."] } }, { status: 400 },
    ));
    expect(await dialog.findByText("This name is reserved for a service account.")).toBeVisible();
  });

  it("already converted: says so and links to the client it became; Convert is not offered again", async () => {
    const { dialog } = await refusedWith(() => apiError(409, "already_converted", { client_id: "c7" }));
    expect(await dialog.findByText("This lead is already converted, so nothing was created.")).toBeVisible();
    expect(dialog.getByRole("link", { name: "Open the client" })).toHaveAttribute("href", "/clients/c7");
    expect(dialog.getByRole("button", { name: "Convert" })).toBeDisabled();
  });

  it("a stale version: says so, and a second try names the version the server reported", async () => {
    const { user, dialog, bodies } = await refusedWith((count) => (count === 1
      ? apiError(409, "stale_version", { version: 5, current: { ...DETAIL, version: 5 } })
      : Response.json({ prospect: CONVERTED, client: "c9" }, { status: 201 })));
    expect(await dialog.findByText(/Someone else changed this lead meanwhile, so nothing was created/)).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Convert" }));
    expect(await screen.findByRole("dialog", { name: "Sample Prospect 1 is now a client" })).toBeVisible();
    expect(bodies.map((body) => body.version)).toEqual([3, 5]);
  });

  it.each([
    ["prospect_lost", "This lead is lost, so it can't be converted. Reopen it first."],
    ["prospect_erased", "This lead's personal data was erased, so it can't be converted."],
  ])("%s", async (code, text) => {
    const { dialog } = await refusedWith(() => apiError(409, code));
    expect(await dialog.findByText(text)).toBeVisible();
  });

  it("a 403: both permissions are needed", async () => {
    const { dialog } = await refusedWith(() => apiError(403, "permission_denied"));
    expect(await dialog.findByText(/needs both the permission to manage this lead and the permission to manage clients/)).toBeVisible();
  });
});

describe("A converted lead", () => {
  const converted: Handler = (request, url) => (url.pathname === "/api/crm/prospects/p1/" && request.method === "GET" ? Response.json(CONVERTED) : undefined);

  it("says what it became, with a link, and offers no Convert and no Mark lost", async () => {
    open(CONVERTER, converted);
    const note = await screen.findByRole("note");
    expect(note).toHaveTextContent(/^Converted to Sample Teacher Brand on .+\. Its stage is final\.$/);
    expect(within(note).getByRole("link", { name: "Sample Teacher Brand" })).toHaveAttribute("href", "/clients/c9");
    const details = within(screen.getByRole("list", { name: "Lead details" }));
    expect(details.getByRole("link", { name: "Sample Teacher Brand" })).toHaveAttribute("href", "/clients/c9");
    const bar = within(screen.getByRole("toolbar", { name: "Lead actions" }));
    expect(bar.getAllByRole("button").map((button) => button.textContent?.trim())).toEqual(["Log action", "Edit", "Assign"]);
  });

  it("its stage can no longer be moved from Log action", async () => {
    const user = userEvent.setup();
    open(CONVERTER, converted);
    await user.click(within(await screen.findByRole("toolbar", { name: "Lead actions" })).getByRole("button", { name: "Log action" }));
    const dialog = within(await screen.findByRole("dialog", { name: /Log action/ }));
    expect(await dialog.findByRole("radiogroup", { name: "Result" })).toBeVisible();
    expect(dialog.queryByRole("radiogroup", { name: "Stage" })).toBeNull();
  });

  it("to a reader who may not see clients: converted, without naming or linking the client", async () => {
    open(crmUser({ "crm.view": "all" }), (request, url) => (url.pathname === "/api/crm/prospects/p1/" && request.method === "GET"
      ? Response.json({ ...CONVERTED, converted_client: null, converted_client_name: null }) : undefined));
    const note = await screen.findByRole("note");
    expect(note).toHaveTextContent(/^Converted to a client on .+\. Its stage is final\.$/);
    expect(within(note).queryByRole("link")).toBeNull();
  });

  it("its timeline shows the conversion as a system row", async () => {
    open(CONVERTER, (request, url) => {
      if (url.pathname === "/api/crm/prospects/p1/" && request.method === "GET") return Response.json(CONVERTED);
      if (url.pathname === "/api/crm/prospects/p1/timeline/") {
        return Response.json({ count: 1, next: null, previous: null, results: [{
          id: "a9", kind: "converted", outcome: "", occurred_at: "2026-12-09T10:00:00Z", duration_minutes: null, body: "",
          author: "u1", author_name: "Op Erator", from_stage: "qualified", to_stage: "converted", assignee: null,
          assignee_name: null, previous_assignee: null, previous_assignee_name: null, created_at: "2026-12-09T10:00:00Z",
        }] });
      }
      return undefined;
    });
    expect(await screen.findByText("Converted to a client (from Qualified).")).toBeVisible();
  });
});
