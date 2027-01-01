import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { apiError, meWith, requestsOf } from "@/test/api";
import { crmServer, crmUser, LEAD, OPTIONS, READER } from "@/test/crm";
import { renderApp } from "@/test/renderApp";

import { PIPELINE_REFUSAL_TEXT } from "./codes";
import type { CrmOptions, Stage } from "./crmApi";

/** Invented pipeline data (the seeded stage names); a configurer holds pipeline.configure and reads the CRM too. */
const CONFIGURER = crmUser({ "pipeline.configure": "all", "crm.view": "all" });
const ONLY_CONFIGURE = meWith("pipeline.configure");

type Body = Record<string, unknown>;

/**
 * The pipeline API over a copy of OPTIONS: an edit or a reorder checks versions as the server does; `refuse` answers a
 * write first. `sent` keeps every write's method, path and body.
 */
function pipelineServer(refuse: (request: Request, url: URL, body: Body) => Response | undefined = () => undefined) {
  const state: CrmOptions = structuredClone(OPTIONS);
  const sent: { method: string; path: string; body: Body }[] = [];
  const lists = { stages: state.stages, "lost-reasons": state.lost_reasons, sources: state.sources } as const;
  const server = crmServer(async (request, url) => {
    if (request.method === "GET" && url.pathname === "/api/crm/options/") return Response.json(structuredClone(state));
    const match = /^\/api\/crm\/pipeline\/(stages|lost-reasons|sources)\/(?:(order|[^/]+)\/)?$/.exec(url.pathname);
    if (!match) return undefined;
    const body = (await request.json()) as Body;
    sent.push({ method: request.method, path: url.pathname, body });
    const refused = refuse(request, url, body);
    if (refused) return refused;
    const rows = lists[match[1] as keyof typeof lists] as { id: string; version: number; order: number }[];
    if (match[2] === "order") {
      const items = body.items as { id: string; version: number }[];
      for (const item of items) {
        const row = rows.find((candidate) => candidate.id === item.id)!;
        if (row.version !== item.version) return apiError(409, "stale_version", { current: rows });
      }
      items.forEach((item, index) => {
        const row = rows.find((candidate) => candidate.id === item.id)!;
        if (row.order !== (index + 1) * 10) { row.order = (index + 1) * 10; row.version += 1; }
      });
      return Response.json({ results: rows });
    }
    if (request.method === "PATCH") {
      const row = rows.find((candidate) => candidate.id === match[2])!;
      if (row.version !== body.version) return apiError(409, "stale_version", { version: row.version, current: row });
      Object.assign(row, body, { version: row.version + 1 });
      return Response.json(row);
    }
    const created = { id: `new-${sent.length}`, slug: "trial_week", order: 99, version: 1, is_active: true, ...body };
    rows.push(created as never);
    return Response.json(created, { status: 201 });
  });
  return { server, sent, state };
}

const rowNames = (list: HTMLElement) => within(list).getAllByRole("heading", { level: 3 }).map((heading) => heading.textContent);
const rowOf = (name: string) => screen.getByRole("heading", { level: 3, name }).closest("li") as HTMLElement;

describe("Pipeline settings: the entry, the row of lists and who may change them", () => {
  it("is a Settings page for a configurer, with Stages, Lost reasons and Sources in the one row of lists, each at its own address", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/account", CONFIGURER, pipelineServer().server);
    const nav = within(await screen.findByRole("navigation", { name: "Main" }));
    await user.click(nav.getByRole("link", { name: "Settings" })); // Settings opens General; the Lists tab opens its first page this person may see
    await user.click(within(await screen.findByRole("navigation", { name: "Settings" })).getByRole("link", { name: "Lists" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/lists"));
    await user.click(await screen.findByRole("link", { name: /^Sales stages/ }));
    expect(router.state.location.pathname).toBe("/pipeline");
    const menu = within(await screen.findByRole("navigation", { name: "Settings" }));
    expect(menu.getByRole("link", { name: "Lists" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "All lists" })).toHaveAttribute("href", "/lists");
    expect(await screen.findByRole("heading", { level: 2, name: "Stages" })).toBeVisible();
    // the open stages in their order, then the system stages, last and marked
    expect(rowNames(await screen.findByRole("list", { name: "Stages" }))).toEqual(["New", "Contacted", "Qualified"]);
    const system = screen.getByRole("list", { name: "System stages" });
    expect(rowNames(system)).toEqual(["Converted", "Lost"]);
    expect(within(system).queryByRole("button", { name: /Move/ })).toBeNull();
    expect(within(system).queryByRole("switch")).toBeNull();
    await user.click(screen.getByRole("link", { name: "Lost reasons" }));
    expect(router.state.location.search).toBe("?tab=lost-reasons");
    expect(rowNames(await screen.findByRole("list", { name: "Lost reasons" }))).toEqual(["Price", "Other"]);
    expect(within(rowOf("Other")).getByText("Asks for a few words")).toBeVisible();
    await user.click(screen.getByRole("link", { name: "Lead sources" }));
    expect(router.state.location.search).toBe("?tab=sources");
    expect(rowNames(await screen.findByRole("list", { name: "Sources" }))).toEqual(["Referral", "Website"]);
  });

  it.each([
    ["/pipeline", "Stages", "Sales stages"], ["/pipeline?tab=stages", "Stages", "Sales stages"], ["/pipeline?tab=lost-reasons", "Lost reasons", "Lost reasons"],
    ["/pipeline?tab=sources", "Sources", "Lead sources"], ["/pipeline?tab=gone", "Stages", "Sales stages"],
  ])("the old link %s still opens %s, the only list marked in the row, and the page has no tabs of its own", async (path, list, link) => {
    renderApp(path, CONFIGURER, pipelineServer().server);
    expect(await screen.findByRole("list", { name: list })).toBeVisible();
    const row = within(screen.getByRole("navigation", { name: "Lists" }));
    expect(row.getAllByRole("link").filter((item) => item.getAttribute("aria-current") === "page").map((item) => item.textContent)).toEqual([link]);
    expect(screen.queryByRole("tab")).toBeNull();
  });

  it("every list is reached with the keyboard alone, and the row keeps the focus and marks the new one", async () => {
    const user = userEvent.setup();
    renderApp("/pipeline", CONFIGURER, pipelineServer().server);
    await screen.findByRole("list", { name: "Stages" });
    screen.getByRole("link", { name: "Sales stages" }).focus();
    for (const [link, list] of [["Lost reasons", "Lost reasons"], ["Lead sources", "Sources"]] as const) {
      await user.tab();
      expect(screen.getByRole("link", { name: link })).toHaveFocus();
      await user.keyboard("{Enter}");
      expect(await screen.findByRole("list", { name: list })).toBeVisible();
      expect(screen.getByRole("link", { name: link })).toHaveFocus();
      expect(screen.getByRole("link", { name: link })).toHaveAttribute("aria-current", "page");
    }
  });

  it("pipeline.configure alone opens it (the options are read for it)", async () => {
    renderApp("/pipeline", ONLY_CONFIGURE, pipelineServer().server);
    expect(await screen.findByRole("button", { name: "Add stage" })).toBeVisible();
  });

  it.each([["a reader", READER], ["a manager", LEAD]])("is read only for %s without pipeline.configure", async (_name, me) => {
    renderApp("/pipeline", me, pipelineServer().server);
    expect(rowNames(await screen.findByRole("list", { name: "Stages" }))).toEqual(["New", "Contacted", "Qualified"]);
    expect(screen.getByRole("note")).toHaveTextContent("Read only");
    expect(screen.queryByRole("button", { name: /Add|Edit|Move/ })).toBeNull();
    expect(screen.queryByRole("switch")).toBeNull();
  });

  it("is not offered to someone who cannot read the pipeline", async () => {
    renderApp("/account", meWith("users.view"), pipelineServer().server);
    const nav = within(await screen.findByRole("navigation", { name: "Main" }));
    expect(nav.queryByRole("link", { name: "Pipeline" })).toBeNull();
  });
});

describe("Pipeline settings: add, rename and recolour", () => {
  it("renames and recolours a stage on its version, sending only what changed", async () => {
    const user = userEvent.setup();
    const { server, sent } = pipelineServer();
    renderApp("/pipeline", CONFIGURER, server);
    await user.click(await screen.findByRole("button", { name: "Edit Contacted" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Edit Contacted" }));
    expect(dialog.getByText(/The new name shows everywhere/)).toBeVisible();
    const name = dialog.getByRole("textbox", { name: "Name" });
    await user.clear(name);
    await user.type(name, "Reached");
    await user.click(dialog.getByRole("radio", { name: "Red" }));
    await user.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(sent).toEqual([{ method: "PATCH", path: "/api/crm/pipeline/stages/r2/", body: { version: 1, name: "Reached", color: "danger" } }]);
    expect(await screen.findByRole("heading", { level: 3, name: "Reached" })).toBeVisible();
    expect(within(rowOf("Reached")).getByText("Red")).toBeVisible();
  });

  it("the colours are the closed list of the badge tones", async () => {
    const user = userEvent.setup();
    renderApp("/pipeline", CONFIGURER, pipelineServer().server);
    await user.click(await screen.findByRole("button", { name: "Add stage" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getAllByRole("radio").map((radio) => (radio as HTMLInputElement).value))
      .toEqual(["neutral", "info", "primary", "warning", "success", "danger"]);
    expect(dialog.queryByRole("textbox", { name: /colour|key|slug/i })).toBeNull();
  });

  it("adds a lost reason that needs a description; the key is the server's", async () => {
    const user = userEvent.setup();
    const { server, sent } = pipelineServer();
    renderApp("/pipeline?tab=lost-reasons", CONFIGURER, server);
    await user.click(await screen.findByRole("button", { name: "Add lost reason" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Add a lost reason" }));
    await user.type(dialog.getByRole("textbox", { name: "Name" }), "Moved away");
    await user.click(dialog.getByRole("checkbox", { name: /Ask for a few words/ }));
    await user.click(dialog.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toEqual({ method: "POST", path: "/api/crm/pipeline/lost-reasons/", body: { name: "Moved away", requires_description: true } });
  });

  it("the question asked is the one that is saved, even when someone else switched it off first", async () => {
    const user = userEvent.setup();
    const { server, sent, state } = pipelineServer();
    renderApp("/pipeline", CONFIGURER, server);
    await screen.findByRole("heading", { level: 3, name: "Qualified" });
    await user.click(within(rowOf("Qualified")).getByRole("switch", { name: "Offer Qualified" }));
    Object.assign(state.stages[2]!, { is_active: false, version: 4 });
    const dialog = within(await screen.findByRole("alertdialog", { name: "Switch off Qualified?" }));
    await user.click(dialog.getByRole("button", { name: "Switch off" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent(PIPELINE_REFUSAL_TEXT.stale_version!);
    expect(screen.getByRole("alertdialog", { name: "Switch off Qualified?" })).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Switch off" }));
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[1]!.body).toEqual({ version: 4, is_active: false });
  });

  it("a 409 keeps what was typed, takes the current version and saves on it the second time", async () => {
    const user = userEvent.setup();
    const { server, sent, state } = pipelineServer();
    renderApp("/pipeline", CONFIGURER, server);
    await user.click(await screen.findByRole("button", { name: "Edit Qualified" }));
    // someone else recoloured it meanwhile
    Object.assign(state.stages[2]!, { color: "info", version: 4 });
    const dialog = within(await screen.findByRole("dialog"));
    const name = dialog.getByRole("textbox", { name: "Name" });
    await user.clear(name);
    await user.type(name, "Fit");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent(PIPELINE_REFUSAL_TEXT.stale_version!);
    expect(name).toHaveValue("Fit");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(sent.map((write) => write.body.version)).toEqual([1, 4]);
    // the colour someone else set meanwhile is kept: only the name this person typed is sent again
    expect(sent[1]!.body).toEqual({ version: 4, name: "Fit" });
    // the list refetches after the save: wait for the renamed row before reading it
    await screen.findByRole("heading", { level: 3, name: "Fit" });
    expect(within(rowOf("Fit")).getByText("Blue")).toBeVisible();
  });

  it("a refused name is said in words", async () => {
    const user = userEvent.setup();
    const { server } = pipelineServer(() => apiError(400, "name_taken"));
    renderApp("/pipeline?tab=sources", CONFIGURER, server);
    await user.click(await screen.findByRole("button", { name: "Add source" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByRole("textbox", { name: "Name" }), "Referral");
    await user.click(dialog.getByRole("button", { name: "Add" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent(PIPELINE_REFUSAL_TEXT.name_taken!);
  });
});

describe("Pipeline settings: deactivate and reactivate", () => {
  it("deactivates a stage after saying its leads stay; reactivates it", async () => {
    const user = userEvent.setup();
    const { server, sent } = pipelineServer();
    renderApp("/pipeline", CONFIGURER, server);
    await screen.findByRole("heading", { level: 3, name: "Qualified" });
    await user.click(within(rowOf("Qualified")).getByRole("switch", { name: "Offer Qualified" }));
    const dialog = within(await screen.findByRole("alertdialog"));
    expect(dialog.getByText(/Leads already in it stay there/)).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Switch off" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(sent).toEqual([{ method: "PATCH", path: "/api/crm/pipeline/stages/r3/", body: { version: 1, is_active: false } }]);
    expect(await within(rowOf("Qualified")).findByText("Off")).toBeVisible();
    expect(within(rowOf("Qualified")).getByRole("switch", { name: "Offer Qualified" })).not.toBeChecked();
    await user.click(within(rowOf("Qualified")).getByRole("switch", { name: "Offer Qualified" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Switch on" }));
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[1]!.body).toEqual({ version: 2, is_active: true });
  });

  it("the last active open stage: the refusal is shown and nothing changes", async () => {
    const user = userEvent.setup();
    const { server } = pipelineServer(() => apiError(409, "last_open_stage"));
    renderApp("/pipeline", CONFIGURER, server);
    await screen.findByRole("heading", { level: 3, name: "New" });
    await user.click(within(rowOf("New")).getByRole("switch", { name: "Offer New" }));
    const dialog = within(await screen.findByRole("alertdialog"));
    await user.click(dialog.getByRole("button", { name: "Switch off" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent(PIPELINE_REFUSAL_TEXT.last_open_stage!);
    await user.click(dialog.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(within(rowOf("New")).queryByText("Off")).toBeNull();
  });
});

/** jsdom has no layout: each row is a 100 px high box, one under the other, so dnd-kit finds the row under the pointer. */
function layOutRows() {
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element): DOMRect {
    const row = this.closest("[data-pipeline-row]");
    if (!row) return DOMRect.fromRect({ x: 0, y: 0, width: 0, height: 0 });
    const index = [...row.parentElement!.children].indexOf(row);
    return DOMRect.fromRect({ x: 0, y: index * 100, width: 600, height: 80 });
  });
}

async function drag(name: string, toIndex: number) {
  const handle = screen.getByRole("button", { name: `Move ${name}` });
  const from = [...rowOf(name).parentElement!.children].indexOf(rowOf(name));
  const start = { clientX: 300, clientY: from * 100 + 40 };
  fireEvent.pointerDown(handle, { ...start, isPrimary: true, button: 0 });
  fireEvent.pointerMove(document, { ...start, clientY: start.clientY + 10 });
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
  fireEvent.pointerMove(document, { clientX: 300, clientY: toIndex * 100 + 40 });
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
  fireEvent.pointerUp(document, { clientX: 300, clientY: toIndex * 100 + 40 });
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
}

describe("Pipeline settings: drag to reorder", () => {
  beforeEach(() => layOutRows());

  it("a drop sends the full new order of the open stages with every version, in one request", async () => {
    const { server, sent } = pipelineServer();
    renderApp("/pipeline", CONFIGURER, server);
    await screen.findByRole("list", { name: "Stages" });
    await drag("New", 2);
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toEqual({
      method: "POST", path: "/api/crm/pipeline/stages/order/",
      body: { items: [{ id: "r2", version: 1 }, { id: "r3", version: 1 }, { id: "r1", version: 1 }] },
    });
    await waitFor(() => expect(rowNames(screen.getByRole("list", { name: "Stages" }))).toEqual(["Contacted", "Qualified", "New"]));
    expect(rowNames(screen.getByRole("list", { name: "System stages" }))).toEqual(["Converted", "Lost"]);
  });

  it("a stale order is refused: the list is reloaded as it is now and the toast says why", async () => {
    const error = vi.spyOn(toast, "error");
    const { server, sent, state } = pipelineServer();
    const { fetch } = renderApp("/pipeline", CONFIGURER, server);
    await screen.findByRole("list", { name: "Stages" });
    state.stages[1]!.version = 7; // renamed by someone else meanwhile
    state.stages[1]!.name = "Reached";
    const before = requestsOf(fetch).filter((line) => line === "GET /api/crm/options/").length;
    await drag("New", 2);
    await waitFor(() => expect(error).toHaveBeenCalledWith(PIPELINE_REFUSAL_TEXT.stale_version));
    expect(sent).toHaveLength(1);
    await waitFor(() => expect(requestsOf(fetch).filter((line) => line === "GET /api/crm/options/").length).toBe(before + 1));
    // the reloaded list: the order as it was, with the other person's rename
    await waitFor(() => expect(rowNames(screen.getByRole("list", { name: "Stages" }))).toEqual(["New", "Reached", "Qualified"]));
  });

  it("a reader gets no handle to drag", async () => {
    renderApp("/pipeline", READER, pipelineServer().server);
    await screen.findByRole("list", { name: "Stages" });
    expect(screen.queryByRole("button", { name: /^Move / })).toBeNull();
  });
});

describe("the CRM screens follow the pipeline", () => {
  const changed = (): CrmOptions => ({
    ...OPTIONS,
    stages: OPTIONS.stages.map((stage): Stage => stage.slug === "contacted"
      ? { ...stage, name: "Reached", color: "danger" }
      : stage.slug === "qualified" ? { ...stage, is_active: false } : stage),
    sources: OPTIONS.sources.map((source) => source.slug === "referral" ? { ...source, is_active: false } : source),
  });

  it("the list shows a renamed stage, leaves out an inactive stage with no lead in it, still names an inactive source on a lead", async () => {
    const options = changed();
    renderApp("/crm/leads", LEAD, crmServer((_request, url) => (url.pathname === "/api/crm/options/" ? Response.json(options) : undefined)));
    const table = within(await screen.findByRole("table", { name: "Leads" }));
    await userEvent.setup().click(screen.getByRole("combobox", { name: "Stage" }));
    const names = within(await screen.findByRole("listbox")).getAllByRole("option").map((option) => option.textContent);
    expect(names).toContain("Reached");
    expect(names).not.toContain("Qualified"); // inactive, and no lead in it (COUNTS)
    expect(await table.findByText("Referral")).toBeInTheDocument(); // the lead's own source, inactive now
  });
});
