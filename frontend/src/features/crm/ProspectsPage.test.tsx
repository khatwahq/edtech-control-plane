import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, chooseOption, meWith, page, requestsOf } from "@/test/api";
import { DETAIL, LEAD, MASKED, PHONE, PROSPECT, READER, SALES, crmServer, crmUser } from "@/test/crm";
import { renderApp } from "@/test/renderApp";

import type { Prospect } from "./crmApi";

function urlsOf(fetch: Parameters<typeof requestsOf>[0]) {
  return requestsOf(fetch).join("\n");
}

describe("Leads list: gating (decision 21)", () => {
  it("without a CRM permission: no Leads link and no data, even on a direct URL", async () => {
    const { fetch } = renderApp("/crm/leads", meWith("clients.view"), crmServer());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Leads" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/crm"))).toEqual([]);
  });

  it("the sheet's route is guarded the same way", async () => {
    const { fetch } = renderApp("/crm/leads/p1", meWith("clients.view"), crmServer());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/crm"))).toEqual([]);
  });

  it("the old /crm path (before the rename) redirects to /crm/leads and keeps the query", async () => {
    const { router } = renderApp("/crm?search=sample&source=referral", READER, crmServer());
    await waitFor(() => expect(router.state.location.pathname).toBe("/crm/leads"));
    expect(router.state.location.search).toBe("?search=sample&source=referral");
    expect(await screen.findByRole("heading", { name: "Leads" })).toBeVisible();
  });

  it("an old /crm/<id> link redirects to the lead's sheet", async () => {
    const { router } = renderApp("/crm/p1", READER, crmServer());
    await waitFor(() => expect(router.state.location.pathname).toBe("/crm/leads/p1"));
    expect(await screen.findByRole("heading", { name: "Sample Prospect 1" })).toBeVisible();
  });

  it("the redirect grants nothing: without a CRM permission the old path still ends at no access, with no data", async () => {
    const { fetch } = renderApp("/crm/p1", meWith("clients.view"), crmServer());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/crm"))).toEqual([]);
  });

  it("crm.view: the link sits under Workspace; the list shows, with nothing to change", async () => {
    renderApp("/crm/leads", READER, crmServer());
    expect(await screen.findByRole("link", { name: "Sample Prospect 1" })).toHaveAttribute("href", "/crm/leads/p1");
    const business = within(screen.getByRole("region", { name: "Workspace" }));
    expect(business.getByRole("link", { name: /^Leads/ })).toHaveAttribute("href", "/crm/leads");
    expect(screen.queryByRole("button", { name: "Add lead" })).toBeNull();
    expect(screen.queryByRole("checkbox", { name: "Select Sample Prospect 1" })).toBeNull();
  });

  it("crm.manage without crm.assign: Add lead and Change stage for the chosen rows, but no Assign", async () => {
    const user = userEvent.setup();
    renderApp("/crm/leads", SALES, crmServer());
    expect(await screen.findByRole("button", { name: "Add lead" })).toBeVisible();
    await user.click(await screen.findByRole("checkbox", { name: "Select Sample Prospect 1" }));
    const bar = within(screen.getByRole("region", { name: "Selected leads" }));
    expect(bar.getByRole("button", { name: "Change stage" })).toBeVisible();
    expect(bar.queryByRole("button", { name: "Assign" })).toBeNull();
  });
});

describe("Leads list: the table", () => {
  it("shows the board's columns; the number is masked and there is no email", async () => {
    renderApp("/crm/leads", LEAD, crmServer());
    const table = await screen.findByRole("table", { name: "Leads" });
    const row = (await within(table).findByRole("link", { name: "Sample Prospect 1" })).closest("tr")!;
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent?.trim())).toEqual(["", "Lead", "Phone", "Stage", "Next follow-up", "Last action", "What was said", "Priority", "Owner", "Source", "Subject", "Came in", "Log action"]);
    for (const text of ["Sample Brand", MASKED, "New", "Overdue · Call back about the demo", "Answered", "Interested in a demo.", "High", "Op Erator", "Referral", "Physics", "1 Dec"]) expect(row).toHaveTextContent(text);
    for (const text of ["Referral", "Physics"]) expect(within(row).getByText(text)).toHaveAttribute("dir", "auto"); // a long one is cut at its own end
  });

  it("the Columns menu hides a column and keeps that in the address", async () => {
    const user = userEvent.setup();
    const { router, fetch } = renderApp("/crm/leads", LEAD, crmServer());
    await screen.findByRole("columnheader", { name: "Subject" });
    await user.click(screen.getByRole("button", { name: "Columns" }));
    await user.click(await screen.findByRole("checkbox", { name: "Subject" }));
    await waitFor(() => expect(router.state.location.search).toBe("?hide=subject"));
    expect(screen.queryByRole("columnheader", { name: "Subject" })).toBeNull();
    expect(urlsOf(fetch)).not.toContain("hide=");
  });

  it("Show asks for the number once, shows it on the row only, and never puts it in the store", async () => {
    const user = userEvent.setup();
    const { fetch, store } = renderApp("/crm/leads", LEAD, crmServer((_request, url) => (url.pathname.includes("/reveal") || url.pathname.includes("/contacts/") ? Response.json({ value: PHONE }) : undefined)));
    await user.click(await screen.findByRole("button", { name: "Show the phone of Sample Prospect 1" }));
    expect(await screen.findByText(PHONE)).toBeVisible();
    expect(screen.getByText("Logged")).toBeVisible();
    expect(JSON.stringify(store.getState())).not.toContain(PHONE);
    expect(requestsOf(fetch).filter((line) => line.startsWith("POST"))).toHaveLength(1);
  });

  it("a lead with a WhatsApp number only: the WhatsApp number is shown in its place", async () => {
    const user = userEvent.setup();
    const asked: unknown[] = [];
    renderApp("/crm/leads", LEAD, crmServer(async (request, url) => {
      if (request.method === "GET" && url.pathname === "/api/crm/prospects/") return Response.json(page([{ ...PROSPECT, has_whatsapp: true }]));
      if (request.method !== "POST") return undefined;
      const which = url.pathname + JSON.stringify(await request.json().catch(() => null));
      asked.push(which);
      return which.includes("whatsapp") ? Response.json({ value: PHONE }) : apiError(409, "contact_not_set");
    }));
    await user.click(await screen.findByRole("button", { name: "Show the phone of Sample Prospect 1" }));
    expect(await screen.findByText(PHONE)).toBeVisible();
    expect(asked).toHaveLength(2);
  });

  it("a reader sees the masked number only, and logs nothing", async () => {
    renderApp("/crm/leads", READER, crmServer());
    expect(await screen.findByText(MASKED)).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Show the/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Log an action/ })).toBeNull();
  });

  it("arrows move over the rows and L opens the action's form for the one in focus", async () => {
    const user = userEvent.setup();
    renderApp("/crm/leads", LEAD, crmServer());
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    await user.keyboard("l");
    expect(screen.queryByRole("dialog")).toBeNull(); // no row in focus yet
    await user.keyboard("{ArrowDown}l");
    expect(await screen.findByRole("dialog", { name: /Log/ })).toBeVisible();
  });

  it("says who was never contacted, and when the lead came in", async () => {
    const lead: Prospect = { ...PROSPECT, last_action: null, never_contacted: true, next_follow_up: null, assignee: null, assignee_name: null };
    renderApp("/crm/leads", LEAD, crmServer((request, url) => (request.method === "GET" && url.pathname === "/api/crm/prospects/" ? Response.json(page([lead])) : undefined)));
    const row = (await screen.findByRole("link", { name: "Sample Prospect 1" })).closest("tr")!;
    expect(row).toHaveTextContent("Never contacted");
    expect(row).toHaveTextContent(/Came in /);
    expect(row).toHaveTextContent("Unassigned");
  });
});

describe("Leads list: views, filters, sort and pages", () => {
  it("the five views carry the server's counts and change the list, never the counts' own filters", async () => {
    const user = userEvent.setup();
    const { fetch, router } = renderApp("/crm/leads", SALES, crmServer());
    const views = within(await screen.findByRole("group", { name: "Lead views" }));
    expect(await views.findByRole("button", { name: /^All\s*6$/ })).toHaveAttribute("aria-pressed", "true");
    for (const [name, search] of [[/^Mine\s*2$/, "?assignee=me"], [/^Follow up today\s*1$/, "?next=today"], [/^Overdue\s*1$/, "?next=overdue"], [/^Never contacted\s*3$/, "?never_contacted=true"], [/^All/, ""]] as const) {
      await user.click(views.getByRole("button", { name }));
      await waitFor(() => expect(router.state.location.search).toBe(search));
      expect(views.getByRole("button", { name })).toHaveAttribute("aria-pressed", "true");
      if (search) await waitFor(() => expect(requestsOf(fetch).some((line) => line.startsWith("GET /api/crm/prospects/?") && line.includes(search.slice(1)))).toBe(true));
    }
    expect(requestsOf(fetch).filter((line) => line.includes("/counts/") && /stage=|next=|assignee=me|never_contacted=/.test(line))).toEqual([]);
  });

  it("the search and the drawer's filters narrow the counts too", async () => {
    const { fetch } = renderApp("/crm/leads?search=amber&source=referral", LEAD, crmServer());
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    expect(urlsOf(fetch)).toContain("GET /api/crm/prospects/counts/?search=amber&source=referral");
  });

  it("the filter menu and the owner choice go to the address", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/crm/leads", LEAD, crmServer());
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    await chooseOption(user, screen.getByRole("combobox", { name: "Owner" }), "Sample Seller");
    await user.click(screen.getByRole("button", { name: "Filter" }));
    const menu = within(await screen.findByRole("dialog", { name: "Filter leads" }));
    await chooseOption(user, menu.getByRole("combobox", { name: "Next follow-up" }), "No next step");
    await chooseOption(user, menu.getByRole("combobox", { name: "Priority" }), "High");
    await user.type(menu.getByLabelText("Subject"), "physics");
    await user.click(menu.getByRole("button", { name: "Show the leads" }));
    await waitFor(() => expect(Object.fromEntries(new URLSearchParams(router.state.location.search))).toEqual({ assignee: "u2", subject: "physics", next: "none", priority: "high" }));
    expect(screen.getByRole("button", { name: "Filter, 3 active" })).toBeVisible();
  });

  it("an 'own' reader may filter by themselves only", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/crm/leads", SALES, crmServer());
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    await user.click(screen.getByRole("combobox", { name: "Owner" }));
    const options = within(await screen.findByRole("listbox")).getAllByRole("option").map((option) => option.textContent);
    expect(options).toEqual(["Owner: all", "Me"]); // no "Unassigned", nobody else
    expect(urlsOf(fetch)).not.toContain("/api/crm/assignees/");
  });

  it("sorts on the server: a header click puts the sort in the URL and the request", async () => {
    const user = userEvent.setup();
    const { fetch, router } = renderApp("/crm/leads", LEAD, crmServer());
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    expect(urlsOf(fetch)).toContain("GET /api/crm/prospects/?sort=next_follow_up"); // the list opens on the next step
    await user.click(screen.getByRole("button", { name: "Next follow-up" }));
    await waitFor(() => expect(router.state.location.search).toBe("?sort=-next_follow_up"));
    expect(screen.getByRole("columnheader", { name: "Next follow-up" })).toHaveAttribute("aria-sort", "descending");
    await user.click(screen.getByRole("button", { name: "Priority" }));
    await waitFor(() => expect(router.state.location.search).toBe("?sort=-priority")); // high first
  });

  it("pages on the server", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/crm/leads", LEAD, crmServer((request, url) => {
      if (url.pathname === "/api/crm/prospects/" && request.method === "GET") {
        return Response.json({ count: 120, next: "/api/crm/prospects/?page=2", previous: null, results: [PROSPECT] });
      }
      return undefined;
    }));
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    await user.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(requestsOf(fetch).some((line) => /GET \/api\/crm\/prospects\/\?.*page=2/.test(line))).toBe(true));
  });
});

describe("Leads list: search and the contact lookup", () => {
  it("a name goes in the URL as the search", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/crm/leads", LEAD, crmServer());
    await user.type(await screen.findByRole("searchbox", { name: "Search leads" }), "Sample{Enter}");
    await waitFor(() => expect(router.state.location.search).toBe("?search=Sample"));
  });

  it("a phone number goes through the POST lookup: never into the URL, a request URL or the store", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const { fetch, router, store } = renderApp("/crm/leads", LEAD, crmServer(async (request, url) => {
      if (url.pathname === "/api/crm/prospects/lookup/") {
        bodies.push(await request.json());
        return Response.json({ results: [{ ...PROSPECT, id: "p9", name: "Sample Prospect 9" }] });
      }
      return undefined;
    }));
    const box = await screen.findByRole("searchbox", { name: "Search leads" });
    await user.type(box, PHONE);
    await new Promise((resolve) => setTimeout(resolve, 400)); // past the search-as-you-type delay: nothing is sent
    expect(bodies).toEqual([]);
    await user.keyboard("{Enter}");
    expect(await screen.findByRole("link", { name: "Sample Prospect 9" })).toBeVisible();
    expect(bodies).toEqual([{ phone: PHONE }]);
    expect(router.state.location.search).toBe("");
    expect(urlsOf(fetch)).not.toContain("1000000001");
    expect(JSON.stringify(store.getState())).not.toContain(PHONE);
    expect(screen.getByText(/Only a lead with exactly this phone number or email/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Clear the search" }));
    expect(await screen.findByRole("link", { name: "Sample Prospect 1" })).toBeVisible();
  });

  it("a number or an email typed slowly never reaches the URL or a request URL while typing", async () => {
    const user = userEvent.setup();
    const { fetch, router } = renderApp("/crm/leads", LEAD, crmServer());
    const box = await screen.findByRole("searchbox", { name: "Search leads" });
    for (const part of ["010", "00", "john.smith"]) {
      await user.clear(box);
      await user.type(box, part);
      await new Promise((resolve) => setTimeout(resolve, 400)); // past the search-as-you-type delay
      expect(router.state.location.search).toBe("");
    }
    expect(urlsOf(fetch)).not.toContain("search=");
  });

  it("an email address is looked up too, and the lookup's 429 is said in words", async () => {
    const user = userEvent.setup();
    renderApp("/crm/leads", LEAD, crmServer((_request, url) => (url.pathname === "/api/crm/prospects/lookup/" ? apiError(429, "throttled", { retry_after: 661 }) : undefined)));
    await user.type(await screen.findByRole("searchbox", { name: "Search leads" }), "sample@example.test{Enter}");
    expect(await screen.findByText("Too many contact requests. Try again in 12 min.")).toBeVisible();
  });
});

describe("Leads list: empty and error states", () => {
  it("no lead at all: the empty state, with New lead for a manager", async () => {
    renderApp("/crm/leads", SALES, crmServer((request, url) => (url.pathname === "/api/crm/prospects/" && request.method === "GET" ? Response.json(page([])) : undefined)));
    expect(await screen.findByText("No leads yet")).toBeVisible();
    expect(screen.getAllByRole("button", { name: "Add lead" }).length).toBe(2);
  });

  it("a filter that matches nothing says so, with the way back", async () => {
    renderApp("/crm/leads?subject=chemistry", SALES, crmServer((request, url) => (url.pathname === "/api/crm/prospects/" && request.method === "GET" ? Response.json(page([])) : undefined)));
    expect(await screen.findByText("No lead matches")).toBeVisible();
    expect(screen.queryByText("No leads yet")).toBeNull();
  });

  it("a failed load shows the error with Try again", async () => {
    renderApp("/crm/leads", READER, crmServer((_request, url) => (url.pathname === "/api/crm/prospects/" ? apiError(500, "server_error") : undefined)));
    expect(await screen.findByText("We could not load the leads")).toBeVisible();
    expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
  });
});

describe("Leads list: bulk assign (crm.assign only)", () => {
  async function selectAndOpen(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole("checkbox", { name: "Select Sample Prospect 1" }));
    const bar = within(screen.getByRole("region", { name: "Selected leads" }));
    expect(bar.getAllByRole("button").map((button) => button.textContent?.trim())).toEqual(["Assign", "Change stage", "Export"]);
    await user.click(bar.getByRole("button", { name: "Assign" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Assign the chosen leads (1)" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Owner" }), "Sample Seller");
    return dialog;
  }

  it("assigns the selected rows with their versions", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    renderApp("/crm/leads", LEAD, crmServer(async (request, url) => {
      if (url.pathname === "/api/crm/prospects/assign/") {
        bodies.push(await request.json());
        return Response.json({ assigned: 1 });
      }
      return undefined;
    }));
    const dialog = await selectAndOpen(user);
    await user.click(dialog.getByRole("button", { name: "Assign" }));
    await waitFor(() => expect(bodies).toEqual([{ assignee: "u2", items: [{ id: "p1", version: 3 }] }]));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Assign the chosen leads (1)" })).toBeNull());
    expect(screen.queryByRole("region", { name: "Selected leads" })).toBeNull(); // the selection is cleared
  });

  it("a refusal is said in words and the dialog stays", async () => {
    const user = userEvent.setup();
    renderApp("/crm/leads", LEAD, crmServer((_request, url) => (url.pathname === "/api/crm/prospects/assign/" ? apiError(403, "assign_exceeds_actor") : undefined)));
    const dialog = await selectAndOpen(user);
    await user.click(dialog.getByRole("button", { name: "Assign" }));
    expect(await dialog.findByText(/that you don't have yourself/)).toBeVisible();
  });

  it("a lost row cannot be selected, and select-all leaves it out", async () => {
    const user = userEvent.setup();
    const lost: Prospect = { ...PROSPECT, id: "p2", name: "Sample Prospect 2", stage: "lost", lost_reason: "price", next_follow_up: null };
    const bodies: unknown[] = [];
    renderApp("/crm/leads?include_closed=true", LEAD, crmServer(async (request, url) => {
      if (url.pathname === "/api/crm/prospects/" && request.method === "GET") return Response.json(page([PROSPECT, lost]));
      if (url.pathname === "/api/crm/prospects/assign/") {
        bodies.push(await request.json());
        return Response.json({ assigned: 1 });
      }
      return undefined;
    }));
    expect(await screen.findByRole("checkbox", { name: "Select Sample Prospect 2" })).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: "Select Sample Prospect 1" })).toBeEnabled();
    await user.click(screen.getByRole("checkbox", { name: "Select every lead on this page" }));
    expect(screen.getByRole("checkbox", { name: "Select Sample Prospect 2" })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Select every lead on this page" })).toBeChecked();
    const bar = within(screen.getByRole("region", { name: "Selected leads" }));
    expect(bar.getAllByRole("button").map((button) => button.textContent?.trim())).toEqual(["Assign", "Change stage", "Export"]);
    await user.click(bar.getByRole("button", { name: "Assign" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Assign the chosen leads (1)" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Owner" }), "Sample Seller");
    await user.click(dialog.getByRole("button", { name: "Assign" }));
    await waitFor(() => expect(bodies).toEqual([{ assignee: "u2", items: [{ id: "p1", version: 3 }] }]));
  });

  it("a lead marked lost meanwhile: the bulk assignment's 409 is said in words", async () => {
    const user = userEvent.setup();
    renderApp("/crm/leads", LEAD, crmServer((_request, url) => (url.pathname === "/api/crm/prospects/assign/" ? apiError(409, "prospect_lost") : undefined)));
    const dialog = await selectAndOpen(user);
    await user.click(dialog.getByRole("button", { name: "Assign" }));
    expect(await dialog.findByText("This lead is lost. Reopen it first.")).toBeVisible();
  });

  it("moves the chosen leads to an open stage with their versions; won and lost are not offered", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    renderApp("/crm/leads", LEAD, crmServer(async (request, url) => {
      if (url.pathname !== "/api/crm/prospects/move/") return undefined;
      bodies.push(await request.json());
      return bodies.length === 1 ? apiError(409, "stale_version") : Response.json({ moved: 1 });
    }));
    await user.click(await screen.findByRole("checkbox", { name: "Select Sample Prospect 1" }));
    await user.click(screen.getByRole("button", { name: "Change stage" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Change the stage of the chosen leads (1)" }));
    await user.click(dialog.getByRole("combobox", { name: "Stage" }));
    expect(within(await screen.findByRole("listbox")).getAllByRole("option").map((option) => option.textContent)).toEqual(["Choose a stage", "New", "Contacted", "Qualified"]);
    await user.click(screen.getByRole("option", { name: "Contacted" }));
    await user.click(dialog.getByRole("button", { name: "Change stage" }));
    expect(await dialog.findByText(/Someone else changed this lead meanwhile/)).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Change stage" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(bodies[1]).toEqual({ stage: "contacted", items: [{ id: "p1", version: 3 }] });
  });

  it("Import and Export wait for their backend: drawn, but nothing happens; no bulk delete", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/crm/leads", crmUser({ "crm.view": "all", "crm.manage": "all", "crm.assign": "all" }), crmServer());
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    const before = requestsOf(fetch).length;
    for (const name of ["Import", "Export Excel"]) {
      const button = screen.getByRole("button", { name });
      expect(button).toHaveAttribute("aria-disabled", "true");
      await user.click(button);
    }
    expect(requestsOf(fetch)).toHaveLength(before);
    expect(screen.queryByRole("button", { name: /delete/i })).toBeNull();
  });
});

describe("Leads list: Add lead", () => {
  async function fill(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole("button", { name: "Add lead" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Add lead" }));
    await user.type(dialog.getByLabelText("Name"), "Sample Prospect 2");
    await user.type(dialog.getByLabelText("Brand"), "Sample Classes");
    await user.type(dialog.getByLabelText("Phone"), PHONE);
    return dialog;
  }

  it("creates the lead (contacts in the body only) and opens its sheet", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const { router, fetch } = renderApp("/crm/leads", SALES, crmServer(async (request, url) => {
      if (url.pathname === "/api/crm/prospects/" && request.method === "POST") {
        bodies.push(await request.json());
        return Response.json({ ...PROSPECT, id: "p1" }, { status: 201 });
      }
      return undefined;
    }));
    const dialog = await fill(user);
    expect(dialog.queryByRole("combobox", { name: "Owner" })).toBeNull(); // no crm.assign: the creator
    await user.click(dialog.getByRole("button", { name: "Add lead" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/crm/leads/p1"));
    expect(bodies).toEqual([{ name: "Sample Prospect 2", brand_name: "Sample Classes", phone: PHONE }]);
    expect(urlsOf(fetch)).not.toContain("1000000001");
  });

  it("a crm.assign holder may choose the assignee", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    renderApp("/crm/leads", LEAD, crmServer(async (request, url) => {
      if (url.pathname === "/api/crm/prospects/" && request.method === "POST") {
        bodies.push(await request.json());
        return Response.json(PROSPECT, { status: 201 });
      }
      return undefined;
    }));
    const dialog = await fill(user);
    await chooseOption(user, dialog.getByRole("combobox", { name: "Owner" }), "Sample Seller");
    await user.click(dialog.getByRole("button", { name: "Add lead" }));
    await waitFor(() => expect(bodies).toEqual([expect.objectContaining({ assignee: "u2" })]));
  });

  it("the duplicate refusal is shown without repeating the number", async () => {
    const user = userEvent.setup();
    renderApp("/crm/leads", SALES, crmServer((request, url) => (
      url.pathname === "/api/crm/prospects/" && request.method === "POST" ? apiError(409, "duplicate_contact") : undefined
    )));
    const dialog = await fill(user);
    await user.click(dialog.getByRole("button", { name: "Add lead" }));
    const alert = await dialog.findByText(/already exists/);
    expect(alert).toBeVisible();
    expect(alert.textContent).not.toContain(PHONE);
    expect(alert.textContent).not.toContain("duplicate_contact");
  });
});

describe("Leads list: Save and next", () => {
  it("logs one lead, then opens the next one of the list as it stood, and ends at the last", async () => {
    const user = userEvent.setup();
    const second = { ...PROSPECT, id: "p2", name: "Sample Prospect 2" };
    const logged: string[] = [];
    renderApp("/crm/leads", SALES, crmServer((request, url) => {
      // saving moves the logged lead to the end, as a later follow-up does
      if (url.pathname === "/api/crm/prospects/") return Response.json(page(logged.length ? [second, PROSPECT] : [PROSPECT, second]));
      if (url.pathname === "/api/crm/prospects/p2/") return Response.json({ ...DETAIL, ...second });
      if (url.pathname.endsWith("/p2/follow-ups/")) return Response.json({ results: [] });
      if (url.pathname.endsWith("/p2/timeline/")) return Response.json(page([]));
      if (request.method === "POST" && url.pathname.endsWith("/activities/")) { logged.push(url.pathname.split("/")[4]!); return Response.json({}, { status: 201 }); }
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: "Log an action on Sample Prospect 1" }));
    const first = within(await screen.findByRole("dialog", { name: /Sample Prospect 1/ }));
    await first.findByRole("checkbox");
    await user.click(first.getByRole("radio", { name: "Busy" }));
    await user.click(first.getByRole("radio", { name: "Tomorrow" }));
    await user.click(first.getByRole("button", { name: /Save and next/ }));
    const next = within(await screen.findByRole("dialog", { name: /Sample Prospect 2/ }));
    expect(next.getByRole("radio", { name: "Busy" })).not.toBeChecked(); // a clean sheet
    expect(next.queryByRole("button", { name: /Save and next/ })).toBeNull();
    expect(logged).toEqual(["p1"]);
  });
});

describe("Leads list: a contact stays out of the address, and is asked for once", () => {
  it("a number in Arabic digits, alone or beside a name, goes through the POST lookup only", async () => {
    const user = userEvent.setup();
    const { fetch, router } = renderApp("/crm/leads", SALES, crmServer((_request, url) => (url.pathname.endsWith("/lookup/") ? Response.json({ results: [PROSPECT] }) : undefined)));
    const box = await screen.findByRole("searchbox", { name: "Search leads" });
    for (const text of ["٠١٠٠٠٠٠٠٠٠١", "أحمد ٠١٠٠٠٠٠٠٠٠١"]) {
      await user.clear(box);
      await user.type(box, text);
      await new Promise((resolve) => setTimeout(resolve, 400)); // longer than the search's own wait
      expect(router.state.location.search).toBe("");
      await user.keyboard("{Enter}");
      expect(await screen.findByText("Only a lead with exactly this phone number or email is shown.")).toBeVisible();
      expect(router.state.location.search).toBe("");
    }
    const asked = decodeURIComponent(urlsOf(fetch));
    expect(asked).not.toMatch(/[٠-٩]|1000000001/);
    expect(asked.match(/POST .*lookup/g)).toHaveLength(2);
  });

  it("asking again for a number already shown sends nothing", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/crm/leads", SALES, crmServer((_request, url) => {
      if (url.pathname === "/api/crm/prospects/") return Response.json(page([{ ...PROSPECT, has_whatsapp: true }]));
      return url.pathname.endsWith("/reveal/") ? Response.json({ field: "whatsapp", value: PHONE }) : undefined;
    }));
    const button = await screen.findByRole("button", { name: "Show the WhatsApp number of Sample Prospect 1" });
    await user.dblClick(button);
    expect(await screen.findByText(PHONE)).toBeVisible();
    await user.click(button);
    expect(requestsOf(fetch).filter((line) => line.endsWith("/reveal/"))).toHaveLength(1);
  });
});
