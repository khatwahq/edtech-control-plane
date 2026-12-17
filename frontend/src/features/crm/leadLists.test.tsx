import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, requestsOf } from "@/test/api";
import { DETAIL, LEAD, LIST_COUNTS, PROSPECT, crmServer, crmUser } from "@/test/crm";
import { renderApp } from "@/test/renderApp";

import type { DuplicateCase, Prospect } from "./crmApi";

const ALL_KEYS = ["crm.archive", "crm.delete", "crm.restore", "crm.view_deleted", "crm.view_rotated", "crm.purge", "crm.duplicates", "crm.rotation_settings"];
const BOSS = crmUser({ "crm.view": "all", "crm.manage": "all", "crm.assign": "all", ...Object.fromEntries(ALL_KEYS.map((key) => [key, "all" as const])) });
const FULL_COUNTS = { ...LIST_COUNTS, rotated: 1, deleted: 2, duplicate: 3 };
const DELETED: Prospect = { ...PROSPECT, id: "d1", name: "Sample Deleted 1", deleted_at: "2026-12-10T08:00:00Z", deleted_by_name: "Op Erator" };

/** What each request sent, in order, by "METHOD path". */
function bodiesOf(sent: Record<string, unknown[]>, request: Request, body: unknown) {
  const key = `${request.method} ${new URL(request.url).pathname}`;
  (sent[key] ??= []).push(body);
}

function server(sent: Record<string, unknown[]> = {}, listRows: Prospect[] = [PROSPECT]) {
  return crmServer(async (request, url) => {
    if (request.method === "POST") bodiesOf(sent, request, await request.clone().json());
    if (request.method === "GET" && url.pathname === "/api/crm/prospects/lists/") return Response.json(FULL_COUNTS);
    if (request.method === "GET" && url.pathname === "/api/crm/prospects/") {
      return Response.json({ count: listRows.length, next: null, previous: null, results: listRows });
    }
    if (request.method === "POST" && /\/api\/crm\/prospects\/(archive|unarchive|delete|restore|purge)\/$/.test(url.pathname)) {
      return Response.json({ done: 1 });
    }
    return undefined;
  });
}

describe("lead sub-lists in the sidebar", () => {
  it("shows each list with its count, and leaves out the ones the reader may not open", async () => {
    renderApp("/crm/leads", LEAD, crmServer());
    const lists = within(await screen.findByRole("list", { name: "Lead lists" }));
    expect(lists.getByRole("link", { name: "All, 6" })).toHaveAttribute("href", "/crm/leads");
    expect(lists.getByRole("link", { name: "Fresh, 4" })).toHaveAttribute("href", "/crm/leads?list=fresh");
    expect(lists.getByRole("link", { name: "Cold, 2" })).toBeVisible();
    expect(lists.getByRole("link", { name: "Mine, 2" })).toBeVisible();
    expect(lists.getByRole("link", { name: "Archived, 1" })).toBeVisible();
    for (const hidden of ["Rotated", "Duplicate", "Deleted"]) expect(lists.queryByRole("link", { name: new RegExp(`^${hidden}`) })).toBeNull();
  });

  it("shows Rotated, Duplicate and Deleted with their counts to the holders of those permissions", async () => {
    renderApp("/crm/leads", BOSS, server());
    const lists = within(await screen.findByRole("list", { name: "Lead lists" }));
    expect(lists.getByRole("link", { name: "Rotated, 1" })).toHaveAttribute("href", "/crm/leads?list=rotated");
    expect(lists.getByRole("link", { name: "Duplicates, 3" })).toHaveAttribute("href", "/crm/duplicates");
    expect(lists.getByRole("link", { name: "Deleted, 2" })).toHaveAttribute("href", "/crm/leads?list=deleted");
  });

  it("marks the open list and asks the server for it", async () => {
    const { fetch } = renderApp("/crm/leads?list=cold", BOSS, server());
    const lists = within(await screen.findByRole("list", { name: "Lead lists" }));
    expect(lists.getByRole("link", { name: "Cold, 2" })).toHaveAttribute("aria-current", "page");
    expect(await screen.findByRole("heading", { name: "Cold leads" })).toBeVisible();
    await waitFor(() => expect(requestsOf(fetch).some((line) => line.includes("/api/crm/prospects/?list=cold"))).toBe(true));
  });
});

describe("the lists' actions, each its own permission", () => {
  it("a lead manager without the action keys gets no Archive, Delete, Restore or Delete for good", async () => {
    renderApp("/crm/leads", LEAD, server());
    await userEvent.click(await screen.findByRole("checkbox", { name: "Select Sample Prospect 1" }));
    const bar = within(screen.getByRole("region", { name: "Selected rows" }));
    expect(bar.getByRole("button", { name: "Assign" })).toBeVisible();
    for (const name of ["Archive", "Delete", "Restore", "Delete for good", "Unarchive"]) expect(bar.queryByRole("button", { name })).toBeNull();
  });

  it("archives the selected leads after a confirmation that names what happens", async () => {
    const sent: Record<string, unknown[]> = {};
    renderApp("/crm/leads", crmUser({ "crm.view": "all", "crm.manage": "all", "crm.archive": "all" }), server(sent));
    await userEvent.click(await screen.findByRole("checkbox", { name: "Select Sample Prospect 1" }));
    await userEvent.click(within(screen.getByRole("region", { name: "Selected rows" })).getByRole("button", { name: "Archive" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText("Archive 1 lead?")).toBeVisible();
    expect(dialog).toHaveTextContent("read-only");
    await userEvent.click(within(dialog).getByRole("button", { name: "Archive" }));
    await waitFor(() => expect(sent["POST /api/crm/prospects/archive/"]).toEqual([{ items: [{ id: "p1", version: 3 }] }]));
  });

  it("the Deleted list offers Restore and, with crm.purge, Delete for good", async () => {
    const sent: Record<string, unknown[]> = {};
    renderApp("/crm/leads?list=deleted", BOSS, server(sent, [DELETED]));
    expect(await screen.findByRole("heading", { name: "Deleted leads" })).toBeVisible();
    await userEvent.click(await screen.findByRole("checkbox", { name: "Select Sample Deleted 1" }));
    const bar = within(screen.getByRole("region", { name: "Selected rows" }));
    expect(bar.queryByRole("button", { name: "Delete" })).toBeNull();
    expect(bar.queryByRole("button", { name: "Assign" })).toBeNull();
    await userEvent.click(bar.getByRole("button", { name: "Restore" }));
    await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Restore" }));
    await waitFor(() => expect(sent["POST /api/crm/prospects/restore/"]).toEqual([{ items: [{ id: "d1", version: 3 }] }]));
  });

  it("deleting for good needs the word typed, and sends it", async () => {
    const sent: Record<string, unknown[]> = {};
    renderApp("/crm/leads?list=deleted", BOSS, server(sent, [DELETED]));
    await userEvent.click(await screen.findByRole("checkbox", { name: "Select Sample Deleted 1" }));
    await userEvent.click(within(screen.getByRole("region", { name: "Selected rows" })).getByRole("button", { name: "Delete for good" }));
    const dialog = await screen.findByRole("alertdialog");
    const confirm = within(dialog).getByRole("button", { name: "Delete for good" });
    expect(confirm).toBeDisabled();
    expect(dialog).toHaveTextContent("cannot be undone");
    await userEvent.type(within(dialog).getByLabelText(/Type purge to confirm/), "purg");
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText(/Type purge to confirm/), "e{Enter}");
    await waitFor(() => expect(sent["POST /api/crm/prospects/purge/"]).toEqual([{ items: [{ id: "d1", version: 3 }], confirm: "purge" }]));
  });

  it("says in words why the server refused", async () => {
    renderApp("/crm/leads", BOSS, crmServer(async (request, url) => {
      if (request.method === "POST" && url.pathname === "/api/crm/prospects/delete/") return apiError(409, "already_converted");
      return undefined;
    }));
    await userEvent.click(await screen.findByRole("checkbox", { name: "Select Sample Prospect 1" }));
    await userEvent.click(within(screen.getByRole("region", { name: "Selected rows" })).getByRole("button", { name: "Delete" }));
    await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText(/never deleted/)).toBeVisible();
  });
});

const CASE: DuplicateCase = {
  id: "c1", status: "open", version: 1, created_at: "2026-12-10T08:00:00Z", resolved_at: null, primary_id: "p1",
  leads: [
    { id: "p1", name: "Sample Prospect 1", brand_name: "Sample Brand", subject: "Physics", stage: "new", assignee_name: "Op Erator", created_at: "2026-12-01T08:00:00Z", is_primary: true },
    { id: "p2", name: "Sample Prospect 2", brand_name: "", subject: "", stage: "new", assignee_name: null, created_at: "2026-12-09T08:00:00Z", is_primary: false },
  ],
};

describe("duplicate cases", () => {
  function duplicates(sent: Record<string, unknown[]>) {
    return crmServer(async (request, url) => {
      if (request.method === "POST") bodiesOf(sent, request, await request.clone().json());
      if (request.method === "GET" && url.pathname === "/api/crm/duplicates/") return Response.json({ count: 1, next: null, previous: null, results: [CASE] });
      if (request.method === "POST" && url.pathname === "/api/crm/duplicates/scan/") return Response.json({ cases: 1, leads: 1 });
      if (request.method === "POST" && url.pathname === "/api/crm/duplicates/c1/resolve/") return Response.json({ id: "c1", status: "kept_separate" });
      return undefined;
    });
  }

  it("is closed without crm.duplicates", async () => {
    const { fetch } = renderApp("/crm/duplicates", LEAD, crmServer());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/crm/duplicates"))).toEqual([]);
  });

  it("shows the case, never a phone number, and keeps the leads separate in one click and a confirm", async () => {
    const sent: Record<string, unknown[]> = {};
    renderApp("/crm/duplicates", BOSS, duplicates(sent));
    const cases = within(await screen.findByRole("list", { name: "Duplicate cases" }));
    expect(cases.getByRole("link", { name: "Sample Prospect 2" })).toHaveAttribute("href", "/crm/leads/p2");
    expect(cases.getByRole("radio", { name: "Keep Sample Prospect 1" })).toBeChecked();
    expect(document.body).not.toHaveTextContent(/\+20/);
    await userEvent.click(cases.getByRole("button", { name: "Keep all separate" }));
    await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Keep separate" }));
    await waitFor(() => expect(sent["POST /api/crm/duplicates/c1/resolve/"]).toEqual([{ version: 1, resolution: "keep_separate" }]));
  });

  it("keeps the chosen lead and deletes the others (to Deleted, never for good)", async () => {
    const sent: Record<string, unknown[]> = {};
    renderApp("/crm/duplicates", BOSS, duplicates(sent));
    await userEvent.click(await screen.findByRole("radio", { name: "Keep Sample Prospect 2" }));
    await userEvent.click(screen.getByRole("button", { name: "Keep selected, delete the others" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("can restore them");
    await userEvent.click(within(dialog).getByRole("button", { name: "Keep and delete the others" }));
    await waitFor(() => expect(sent["POST /api/crm/duplicates/c1/resolve/"]).toEqual([{ version: 1, resolution: "merge", primary_id: "p2" }]));
  });

  it("finds new duplicates on request", async () => {
    const sent: Record<string, unknown[]> = {};
    renderApp("/crm/duplicates", BOSS, duplicates(sent));
    await userEvent.click(await screen.findByRole("button", { name: "Find duplicates" }));
    await waitFor(() => expect(sent["POST /api/crm/duplicates/scan/"]).toHaveLength(1));
  });
});

describe("the rotation settings", () => {
  function rotation(sent: Record<string, unknown[]>) {
    return crmServer(async (request, url) => {
      if (request.method === "PATCH") bodiesOf(sent, request, await request.clone().json());
      if (url.pathname === "/api/crm/rotation/") {
        return Response.json({ rotation_enabled: request.method === "PATCH", rotation_minutes: 60, version: request.method === "PATCH" ? 2 : 1 });
      }
      return undefined;
    });
  }

  it("is closed without crm.rotation_settings, and has no menu entry", async () => {
    const { fetch } = renderApp("/crm/rotation", LEAD, crmServer());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/crm/rotation"))).toEqual([]);
    expect(screen.queryByRole("link", { name: "Lead rotation" })).toBeNull();
  });

  it("shows it OFF, turns it on with the minutes and saves on the version shown", async () => {
    const sent: Record<string, unknown[]> = {};
    renderApp("/crm/rotation", BOSS, rotation(sent));
    const form = within(await screen.findByRole("form", { name: "Lead rotation" }));
    const toggle = await form.findByRole("switch", { name: "Rotate untouched fresh leads" });
    expect(toggle).not.toBeChecked();
    expect(form.getByText(/Off: leads stay where they are/)).toBeVisible();
    await userEvent.click(toggle);
    const minutes = form.getByLabelText(/Minutes before a lead moves on/);
    await userEvent.clear(minutes);
    await userEvent.type(minutes, "45");
    await userEvent.click(form.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent["PATCH /api/crm/rotation/"]).toEqual([{ rotation_enabled: true, rotation_minutes: 45, version: 1 }]));
  });

  it("refuses a number outside the range before asking the server", async () => {
    const sent: Record<string, unknown[]> = {};
    renderApp("/crm/rotation", BOSS, rotation(sent));
    const form = within(await screen.findByRole("form", { name: "Lead rotation" }));
    const minutes = await form.findByLabelText(/Minutes before a lead moves on/);
    await userEvent.clear(minutes);
    await userEvent.type(minutes, "2");
    expect(form.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(form.getByText(/whole number from 5 to 10080/)).toBeVisible();
  });
});

describe("a frozen lead's sheet", () => {
  const sheet = (changes: Partial<typeof DETAIL>) => crmServer((request, url) =>
    request.method === "GET" && url.pathname === "/api/crm/prospects/p1/" ? Response.json({ ...DETAIL, ...changes }) : undefined);

  it("a deleted lead is read-only: it says so and offers Restore and Delete for good, not Edit", async () => {
    renderApp("/crm/leads/p1", BOSS, sheet({ deleted_at: "2026-12-10T08:00:00Z", deleted_by_name: "Op Erator" }));
    expect(await screen.findByText(/This lead was deleted by Op Erator\. It is read-only until it is restored\./)).toBeVisible();
    const bar = within(screen.getByRole("toolbar", { name: "Lead actions" }));
    expect(bar.getByRole("button", { name: "Restore" })).toBeVisible();
    expect(bar.getByRole("button", { name: "Delete for good" })).toBeVisible();
    for (const name of ["Edit", "Assign", "Log activity", "Delete", "Archive"]) expect(bar.queryByRole("button", { name })).toBeNull();
  });

  it("an archived lead is read-only and can be unarchived", async () => {
    renderApp("/crm/leads/p1", BOSS, sheet({ archived_at: "2026-12-10T08:00:00Z", archived_by_name: "Op Erator" }));
    expect(await screen.findByText(/This lead is archived by Op Erator\. It is read-only until it is unarchived\./)).toBeVisible();
    const bar = within(screen.getByRole("toolbar", { name: "Lead actions" }));
    expect(bar.getByRole("button", { name: "Unarchive" })).toBeVisible();
    expect(bar.queryByRole("button", { name: "Assign" })).toBeNull();
  });

  it("a lead waiting in a duplicate case offers no action at all", async () => {
    renderApp("/crm/leads/p1", BOSS, sheet({ in_duplicate_case: true }));
    expect(await screen.findByText(/waiting in a duplicate case/)).toBeVisible();
    expect(screen.queryByRole("toolbar", { name: "Lead actions" })).toBeNull();
  });
});

describe("the lists on a phone", () => {
  it("offers the same lists as chips above the table, with the open one marked", async () => {
    renderApp("/crm/leads?list=cold", BOSS, server());
    const chips = within(await screen.findByRole("navigation", { name: "Lead lists on a small screen" }));
    expect(chips.getByRole("link", { name: /^Fresh\s*4$/ })).toHaveAttribute("href", "/crm/leads?list=fresh");
    expect(chips.getByRole("link", { name: /^Cold\s*2$/ })).toHaveAttribute("aria-current", "page");
    expect(chips.getByRole("link", { name: /^Deleted\s*2$/ })).toHaveAttribute("href", "/crm/leads?list=deleted");
  });
});
