import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { apiError, chooseOption, requestsOf } from "@/test/api";
import { LEAD, OPTIONS, PHONE, PROSPECT, READER, SALES } from "@/test/crm";
import { renderApp } from "@/test/renderApp";

import { CRM_REFUSAL_TEXT } from "./codes";
import type { Prospect } from "./crmApi";

/** Invented board data: "Sample Prospect" names, no contact at all (a card never carries one). */
function sample(n: number, stage: string, more: Partial<Prospect> = {}): Prospect {
  return { ...PROSPECT, id: `p${n}`, name: `Sample Prospect ${n}`, brand_name: `Sample Brand ${n}`, stage, version: 1, ...more };
}

const COLUMN_WIDTH = 300;

/**
 * jsdom has no layout: each column gets a 280 px wide box side by side (in the order on the page), each card a box
 * inside its column, so dnd-kit's collision detection finds the column under the pointer or the card.
 */
function layOut() {
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element): DOMRect {
    // the drag overlay starts where its card is
    const lifted = (this.closest("[data-board-overlay]") ?? this.querySelector("[data-board-overlay]"))?.getAttribute("data-board-overlay");
    const source = lifted && document.querySelector(`[data-board-card="${lifted}"]`);
    if (source) return source.getBoundingClientRect();
    const column = this.closest("[data-board-column]");
    if (!column) return DOMRect.fromRect({ x: 0, y: 0, width: 0, height: 0 });
    const index = [...document.querySelectorAll("[data-board-column]")].indexOf(column);
    const left = index * COLUMN_WIDTH;
    if (this === column) return DOMRect.fromRect({ x: left, y: 0, width: 280, height: 800 });
    return DOMRect.fromRect({ x: left + 8, y: 60, width: 264, height: 100 });
  });
}
const middleOf = (index: number) => ({ clientX: index * COLUMN_WIDTH + 140, clientY: 100 });

/** The bodies of the moves the server accepted or refused for a stale version. */
const sent: unknown[] = [];

/** The server: the prospects in `rows`, moved by the stage and lost endpoints; `refuse` answers a write first. */
function boardServer(rows: Prospect[], refuse: (request: Request, url: URL) => Response | undefined = () => undefined) {
  const state = rows.map((row) => ({ ...row }));
  sent.length = 0;
  const visible = (url: URL) => state.filter((row) => !url.searchParams.get("search") || row.name.toLowerCase().includes(url.searchParams.get("search")!));
  return async (request: Request, url: URL) => {
    const get = request.method === "GET";
    if (get && url.pathname === "/api/crm/options/") return Response.json(OPTIONS);
    if (get && url.pathname === "/api/crm/assignees/") return Response.json({ results: [] });
    if (get && url.pathname === "/api/crm/prospects/counts/") {
      const stages = Object.fromEntries(OPTIONS.stages.map((stage) => [stage.slug, visible(url).filter((row) => row.stage === stage.slug).length]));
      return Response.json({ stages, open: 0, mine: 0, no_next_step: 0 });
    }
    if (get && url.pathname === "/api/crm/prospects/") {
      const all = visible(url).filter((row) => row.stage === url.searchParams.get("stage"));
      const number = Number(url.searchParams.get("page") ?? "1");
      const results = all.slice((number - 1) * 50, number * 50);
      return Response.json({ count: all.length, next: all.length > number * 50 ? `?page=${number + 1}` : null, previous: null, results });
    }
    const refused = refuse(request, url);
    if (refused) return refused;
    const moved = /^\/api\/crm\/prospects\/([^/]+)\/(stage|lost)\/$/.exec(url.pathname);
    if (request.method === "POST" && moved) {
      const row = state.find((candidate) => candidate.id === moved[1])!;
      const body = (await request.json()) as { stage?: string; version: number };
      sent.push(body);
      if (body.version !== row.version) return apiError(409, "stale_version", { version: row.version });
      row.stage = moved[2] === "lost" ? "lost" : body.stage!;
      row.version += 1;
      return Response.json(row);
    }
    return undefined;
  };
}

const column = (name: string) => within(screen.getByRole("region", { name }));
/** The cards' names in a column, once its cards are there (`hidden`: while a dialog hides the page). */
async function cardsIn(name: string, hidden = false) {
  const region = within(await screen.findByRole("region", { name, hidden }));
  const list = await region.findByRole("list", { name: `${name} leads`, hidden });
  await waitFor(() => expect(list.querySelector(".animate-pulse")).toBeNull());
  return within(list).queryAllByRole("link", { hidden }).map((link) => link.textContent);
}
const writes = (fetch: Parameters<typeof requestsOf>[0]) => requestsOf(fetch).filter((line) => line.startsWith("POST"));

async function dragTo(name: string, index: number) {
  const card = screen.getByRole("link", { name }).closest("[role=listitem]")!;
  const from = card.closest("[data-board-column]")!;
  const start = middleOf([...document.querySelectorAll("[data-board-column]")].indexOf(from));
  fireEvent.pointerDown(card, { ...start, isPrimary: true, button: 0 });
  fireEvent.pointerMove(document, { ...start, clientX: start.clientX + 20 });
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
  fireEvent.pointerMove(document, middleOf(index));
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
  fireEvent.pointerUp(document, middleOf(index));
  // dnd-kit swallows clicks for 50 ms after a drop (no click on what was dropped); a person is never that quick
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 60)); });
}

const ROWS = [
  sample(1, "new"),
  sample(2, "new", { assignee: "u2", assignee_name: "Sample Seller", next_follow_up: null }),
  sample(3, "contacted"),
  sample(4, "lost", { lost_reason: "price" }),
  sample(5, "converted"),
];

beforeEach(() => layOut());

describe("Leads board: columns and cards", () => {
  it("one column per active open stage, then Lost and Converted collapsed, each with the scoped counts", async () => {
    const { fetch } = renderApp("/crm/leads?view=board", LEAD, boardServer(ROWS));
    expect(await cardsIn("New")).toEqual(["Sample Prospect 1", "Sample Prospect 2"]);
    expect(await cardsIn("Contacted")).toEqual(["Sample Prospect 3"]);
    expect(await cardsIn("Qualified")).toEqual([]);
    expect(column("Qualified").getByText("No leads")).toBeVisible();
    const names = [...document.querySelectorAll("[data-board-column]")].map((region) => region.getAttribute("aria-label"));
    expect(names).toEqual(["New", "Contacted", "Qualified", "Lost", "Converted"]);
    expect(column("New").getByLabelText("2 leads")).toBeVisible();
    expect(column("Lost").getByLabelText("1 lead")).toBeVisible();
    // the counts come from the counts API, for the board; no pills on the board
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/crm/prospects/counts/?board=true"));
    expect(screen.queryByRole("group", { name: "Lead views" })).toBeNull();
    // Lost and Converted start collapsed: no cards, nothing asked for, until shown
    expect(column("Lost").queryByRole("list")).toBeNull();
    expect(requestsOf(fetch).some((line) => line.includes("stage=lost"))).toBe(false);
    await userEvent.setup().click(column("Lost").getByRole("button", { name: "Show Lost" }));
    expect(await cardsIn("Lost")).toEqual(["Sample Prospect 4"]);
  });

  it("a card shows name, brand, assignee and the next follow-up status, never a phone or an email", async () => {
    renderApp("/crm/leads?view=board", LEAD, boardServer(ROWS));
    const first = (await screen.findByRole("link", { name: "Sample Prospect 1" })).closest("[role=listitem]") as HTMLElement;
    expect(within(first).getByText("Sample Brand 1")).toBeVisible();
    expect(within(first).getByText("Op Erator")).toBeVisible();
    expect(within(first).getByText("Overdue")).toBeVisible();
    const second = screen.getByRole("link", { name: "Sample Prospect 2" }).closest("[role=listitem]") as HTMLElement;
    expect(within(second).getByText("No next step")).toBeVisible();
    expect(within(second).getByText("Sample Seller")).toBeVisible();
    expect(screen.getByRole("link", { name: "Sample Prospect 1" })).toHaveAttribute("href", "/crm/leads/p1");
    expect(document.body.textContent).not.toMatch(/\+20|@example|phone|email/i);
  });

  it("the empty board says so, with New lead for a manager", async () => {
    renderApp("/crm/leads?view=board", LEAD, boardServer([]));
    expect(await screen.findByText("No leads yet")).toBeVisible();
    expect(screen.queryByRole("region", { name: "New" })).toBeNull();
  });

  it("Show more loads the column's next 50 cards", async () => {
    const user = userEvent.setup();
    const many = Array.from({ length: 51 }, (_, index) => sample(index + 10, "new", { next_follow_up: null }));
    const { fetch } = renderApp("/crm/leads?view=board", LEAD, boardServer(many));
    await waitFor(async () => expect(await cardsIn("New")).toHaveLength(50));
    expect(column("New").getByLabelText("51 leads")).toBeVisible();
    await user.click(column("New").getByRole("button", { name: "Show more in New" }));
    await waitFor(async () => expect(await cardsIn("New")).toHaveLength(51));
    expect(requestsOf(fetch)).toContain("GET /api/crm/prospects/?stage=new&page=2");
    expect(column("New").queryByRole("button", { name: "Show more in New" })).toBeNull();
  });
});

describe("Leads board: the toggle, the search and the drawer", () => {
  // never in browser storage: the static guard (backend tests/guards) fails on any use of it in frontend/src
  it("the table/board toggle lives in the URL, and leaves the stage pill behind", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/crm/leads?stage=contacted&search=sample", LEAD, boardServer(ROWS));
    await screen.findByRole("table", { name: "Leads" });
    expect(screen.getByRole("button", { name: "Table" })).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "Board" }));
    await waitFor(() => expect(router.state.location.search).toBe("?search=sample&view=board"));
    expect(await screen.findByRole("region", { name: "Contacted" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Board" })).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "Table" }));
    await waitFor(() => expect(router.state.location.search).toBe("?search=sample"));
    expect(await screen.findByRole("table", { name: "Leads" })).toBeVisible();
  });

  it("the search and the drawer's filters apply to every column and to its counts", async () => {
    const { fetch } = renderApp("/crm/leads?view=board&search=sample&assignee=me&next=overdue&source=referral", LEAD, boardServer(ROWS));
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    const lines = requestsOf(fetch);
    expect(lines).toContain("GET /api/crm/prospects/?search=sample&stage=new&assignee=me&source=referral&next=overdue");
    expect(lines).toContain("GET /api/crm/prospects/counts/?search=sample&assignee=me&source=referral&next=overdue&board=true");
    expect(lines.some((line) => line.includes("view=board"))).toBe(false);
  });

  it("a phone lookup on the board shows only what it found, in its column, by POST: never in the URL", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const server = boardServer(ROWS);
    const { fetch, router, store } = renderApp("/crm/leads?view=board", LEAD, async (request, url) => {
      if (url.pathname === "/api/crm/prospects/lookup/") {
        bodies.push(await request.json());
        return Response.json({ results: [sample(9, "contacted")] });
      }
      return server(request, url);
    });
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    await user.type(screen.getByRole("searchbox", { name: "Search leads" }), `${PHONE}{Enter}`);
    expect(await column("Contacted").findByRole("link", { name: "Sample Prospect 9" })).toBeVisible();
    expect(await cardsIn("New")).toEqual([]);
    expect(column("Contacted").getByLabelText("1 lead")).toBeVisible();
    expect(column("Contacted").queryByRole("button", { name: /Show more/ })).toBeNull();
    expect(bodies).toEqual([{ phone: PHONE }]);
    expect(router.state.location.search).toBe("?view=board");
    expect(requestsOf(fetch).join("\n")).not.toContain("1000000001");
    expect(JSON.stringify(store.getState())).not.toContain(PHONE);
  });

  it("the drawer on the board has no stage filter: the columns are the stages", async () => {
    const user = userEvent.setup();
    renderApp("/crm/leads?view=board", LEAD, boardServer(ROWS));
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    await user.click(screen.getByRole("button", { name: "Filter" }));
    const drawer = within(await screen.findByRole("dialog", { name: "Filter" }));
    await user.click(drawer.getByRole("button", { name: "Pipeline" }));
    expect(drawer.getByRole("combobox", { name: "Lost reason" })).toBeVisible();
    expect(drawer.queryByRole("combobox", { name: "Stage" })).toBeNull();
    expect(drawer.queryByRole("combobox", { name: "Lost and converted" })).toBeNull();
  });
});

describe("Leads board: moving a card", () => {
  it("a drag between open stages moves the stage with the card's version", async () => {
    const success = vi.spyOn(toast, "success");
    const { fetch } = renderApp("/crm/leads?view=board", LEAD, boardServer(ROWS));
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    await dragTo("Sample Prospect 1", 1);
    await waitFor(() => expect(writes(fetch)).toEqual(["POST /api/crm/prospects/p1/stage/"]));
    expect(sent).toEqual([{ version: 1, stage: "contacted" }]);
    await waitFor(async () => expect(await cardsIn("Contacted")).toEqual(expect.arrayContaining(["Sample Prospect 1", "Sample Prospect 3"])));
    expect(await cardsIn("New")).toEqual(["Sample Prospect 2"]);
    expect(success).toHaveBeenCalledWith("Sample Prospect 1 moved to Contacted.");
  });

  it("a 409 puts the card back and the toast says why, in words", async () => {
    const failed = vi.spyOn(toast, "error");
    const refuse = (request: Request) => (request.method === "POST" ? apiError(409, "stale_version", { version: 4 }) : undefined);
    const { fetch } = renderApp("/crm/leads?view=board", LEAD, boardServer(ROWS, refuse));
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    await dragTo("Sample Prospect 1", 1);
    await waitFor(() => expect(failed).toHaveBeenCalledWith(CRM_REFUSAL_TEXT.stale_version));
    await waitFor(async () => expect(await cardsIn("New")).toEqual(["Sample Prospect 1", "Sample Prospect 2"]));
    expect(await cardsIn("Contacted")).toEqual(["Sample Prospect 3"]);
    expect(writes(fetch)).toEqual(["POST /api/crm/prospects/p1/stage/"]);
  });

  it("another refusal is said in its own words too (a lost lead, 409 prospect_lost)", async () => {
    const failed = vi.spyOn(toast, "error");
    const refuse = (request: Request) => (request.method === "POST" ? apiError(409, "prospect_lost") : undefined);
    renderApp("/crm/leads?view=board", LEAD, boardServer(ROWS, refuse));
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    await dragTo("Sample Prospect 1", 2);
    await waitFor(() => expect(failed).toHaveBeenCalledWith(CRM_REFUSAL_TEXT.prospect_lost));
    await waitFor(async () => expect(await cardsIn("New")).toEqual(["Sample Prospect 1", "Sample Prospect 2"]));
  });

  it("a drop on Lost opens the lost-reason dialog; Cancel puts the card back with nothing sent", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/crm/leads?view=board", LEAD, boardServer(ROWS));
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    await dragTo("Sample Prospect 1", 3);
    const dialog = await screen.findByRole("dialog", { name: "Mark Sample Prospect 1 lost" });
    expect(await cardsIn("New", true)).toEqual(["Sample Prospect 2"]); // on its way to Lost meanwhile
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(await cardsIn("New")).toEqual(["Sample Prospect 1", "Sample Prospect 2"]);
    expect(writes(fetch)).toEqual([]);
  });

  it("a drop on Lost, then a reason: the lead is marked lost with its version", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/crm/leads?view=board", LEAD, boardServer(ROWS));
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    await dragTo("Sample Prospect 1", 3);
    const dialog = await screen.findByRole("dialog", { name: "Mark Sample Prospect 1 lost" });
    await chooseOption(user, within(dialog).getByRole("combobox", { name: "Reason" }), "Price");
    await user.click(within(dialog).getByRole("button", { name: "Mark lost" }));
    await waitFor(() => expect(writes(fetch)).toEqual(["POST /api/crm/prospects/p1/lost/"]));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(column("Lost").getByLabelText("2 leads")).toBeVisible());
    expect(await cardsIn("New")).toEqual(["Sample Prospect 2"]);
  });

  it("Converted refuses a drop: nothing is sent and the card stays", async () => {
    const { fetch } = renderApp("/crm/leads?view=board", LEAD, boardServer(ROWS));
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    await dragTo("Sample Prospect 1", 4);
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 50)); });
    expect(writes(fetch)).toEqual([]);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(await cardsIn("New")).toEqual(["Sample Prospect 1", "Sample Prospect 2"]);
  });

  it("a lost card and a converted card cannot be dragged", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/crm/leads?view=board", LEAD, boardServer(ROWS));
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    await user.click(column("Lost").getByRole("button", { name: "Show Lost" }));
    await user.click(column("Converted").getByRole("button", { name: "Show Converted" }));
    await column("Lost").findByRole("link", { name: "Sample Prospect 4" });
    await column("Converted").findByRole("link", { name: "Sample Prospect 5" });
    expect(screen.queryByRole("button", { name: "Move Sample Prospect 4" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Move Sample Prospect 5" })).toBeNull();
    expect(screen.getByRole("button", { name: "Move Sample Prospect 1" })).toBeVisible();
    await dragTo("Sample Prospect 4", 0);
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 50)); });
    expect(writes(fetch)).toEqual([]);
    expect(await cardsIn("Lost")).toEqual(["Sample Prospect 4"]);
  });
});

describe("Leads board: who may drag", () => {
  it("a reader sees the board read-only: no drag handles, and a drag sends nothing", async () => {
    const { fetch } = renderApp("/crm/leads?view=board", READER, boardServer(ROWS));
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    expect(screen.queryAllByRole("button", { name: /^Move / })).toEqual([]);
    expect(screen.queryByRole("button", { name: "New lead" })).toBeNull();
    await dragTo("Sample Prospect 1", 1);
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 50)); });
    expect(writes(fetch)).toEqual([]);
    expect(await cardsIn("New")).toEqual(["Sample Prospect 1", "Sample Prospect 2"]);
  });

  it("crm.manage at scope own drags only the cards assigned to them", async () => {
    renderApp("/crm/leads?view=board", SALES, boardServer(ROWS));
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    expect(screen.getByRole("button", { name: "Move Sample Prospect 1" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Move Sample Prospect 2" })).toBeNull();
  });
});

describe("Leads board: the keyboard", () => {
  async function pause() {
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 10)); });
  }

  it("Space picks a card up, Right moves it to the next stage, Space drops it; each step is announced", async () => {
    const { fetch } = renderApp("/crm/leads?view=board", LEAD, boardServer(ROWS));
    const handle = await screen.findByRole("button", { name: "Move Sample Prospect 1" });
    expect(handle).toHaveAccessibleDescription(/press Space, then Left or Right to choose the stage/);
    handle.focus();
    fireEvent.keyDown(handle, { code: "Space", key: " " });
    await pause();
    await waitFor(() => expect(document.body.textContent).toContain("Picked up Sample Prospect 1, in New."));
    fireEvent.keyDown(document, { code: "ArrowRight", key: "ArrowRight" });
    await pause();
    await waitFor(() => expect(document.body.textContent).toContain("Sample Prospect 1 is over Contacted."));
    fireEvent.keyDown(document, { code: "Space", key: " " });
    await waitFor(() => expect(writes(fetch)).toEqual(["POST /api/crm/prospects/p1/stage/"]));
    await waitFor(async () => expect(await cardsIn("Contacted")).toContain("Sample Prospect 1"));
  });

  it("Right skips Converted, Escape cancels: nothing is sent", async () => {
    const { fetch } = renderApp("/crm/leads?view=board", LEAD, boardServer([sample(1, "qualified")]));
    const handle = await screen.findByRole("button", { name: "Move Sample Prospect 1" });
    handle.focus();
    fireEvent.keyDown(handle, { code: "Space", key: " " });
    await pause();
    fireEvent.keyDown(document, { code: "ArrowRight", key: "ArrowRight" });
    await pause();
    await waitFor(() => expect(document.body.textContent).toContain("Sample Prospect 1 is over Lost."));
    fireEvent.keyDown(document, { code: "ArrowRight", key: "ArrowRight" });
    await pause();
    expect(document.body.textContent).not.toContain("is over Converted");
    fireEvent.keyDown(document, { code: "Escape", key: "Escape" });
    await waitFor(() => expect(document.body.textContent).toContain("Moving Sample Prospect 1 was cancelled."));
    expect(writes(fetch)).toEqual([]);
    expect(await cardsIn("Qualified")).toEqual(["Sample Prospect 1"]);
  });
});
