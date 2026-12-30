import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, chooseOption, meWith, page, requestsOf } from "@/test/api";
import { COUNTS, LEAD, PHONE, PROSPECT, READER, SALES, crmServer, crmUser } from "@/test/crm";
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
    expect(screen.queryByRole("button", { name: "New lead" })).toBeNull();
    expect(screen.queryByRole("checkbox", { name: "Select Sample Prospect 1" })).toBeNull();
  });

  it("crm.manage without crm.assign: New lead, but no row selection and no Assign", async () => {
    renderApp("/crm/leads", SALES, crmServer());
    expect(await screen.findByRole("button", { name: "New lead" })).toBeVisible();
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    expect(screen.queryByRole("checkbox", { name: "Select Sample Prospect 1" })).toBeNull();
  });
});

describe("Leads list: columns, pills and counts", () => {
  it("shows the design's columns and no phone or email column", async () => {
    renderApp("/crm/leads", LEAD, crmServer());
    const table = await screen.findByRole("table", { name: "Leads" });
    await within(table).findByRole("link", { name: "Sample Prospect 1" });
    const headers = within(table).getAllByRole("columnheader").map((cell) => cell.textContent?.trim());
    for (const name of ["Name", "Brand", "Stage", "Assignee", "Source", "Subject", "Next follow-up", "Last activity", "Created"]) {
      expect(headers.some((header) => header?.includes(name))).toBe(true);
    }
    expect(headers.some((header) => /phone|email|whatsapp/i.test(header ?? ""))).toBe(false);
    const row = within(table).getByRole("link", { name: "Sample Prospect 1" }).closest("tr")!;
    expect(within(row).getByText("Overdue")).toBeVisible();
    expect(within(row).getByText("Sample Brand")).toBeVisible();
    expect(within(row).getByText("Referral")).toBeVisible();
    expect(within(row).getByText("New")).toBeVisible();
  });

  it("below 1600 px Source, Subject, Last activity and Created start hidden, so the list fits; the Columns menu shows them again", async () => {
    const user = userEvent.setup();
    const widths: string[] = [];
    vi.stubGlobal("matchMedia", (query: string) => {
      widths.push(query);
      return { matches: query === "(max-width: 1599px)", media: query, addEventListener() {}, removeEventListener() {} };
    });
    try {
      renderApp("/crm/leads", LEAD, crmServer());
      const table = await screen.findByRole("table", { name: "Leads" });
      await within(table).findByRole("link", { name: "Sample Prospect 1" });
      const headers = () => within(table).getAllByRole("columnheader").map((cell) => cell.textContent?.trim() ?? "");
      expect(headers().some((header) => header.includes("Source") || header.includes("Subject") || header.includes("Created") || header.includes("Last activity"))).toBe(false);
      for (const name of ["Name", "Brand", "Stage", "Assignee", "Next follow-up", "Actions"]) {
        expect(headers().some((header) => header.includes(name))).toBe(true);
      }
      expect(widths).toContain("(max-width: 1599px)");
      await user.click(screen.getByRole("button", { name: "Columns" }));
      const source = await screen.findByRole("menuitemcheckbox", { name: "Source" });
      expect(source).not.toBeChecked();
      expect(screen.getByRole("menuitemcheckbox", { name: "Subject" })).not.toBeChecked();
      expect(screen.getByRole("menuitemcheckbox", { name: "Created" })).not.toBeChecked();
      expect(screen.getByRole("menuitemcheckbox", { name: "Last activity" })).not.toBeChecked();
      expect(screen.getByRole("menuitemcheckbox", { name: "Next follow-up" })).toBeChecked();
      await user.click(source);
      await user.click(screen.getByRole("menuitemcheckbox", { name: "Subject" }));
      await user.click(screen.getByRole("menuitemcheckbox", { name: "Created" }));
      await user.keyboard("{Escape}");
      expect(headers().some((header) => header.includes("Source"))).toBe(true);
      expect(headers().some((header) => header.includes("Subject"))).toBe(true);
      expect(headers().some((header) => header.includes("Created"))).toBe(true);
      expect(within(table).getByText("Referral")).toBeVisible();
      expect(within(table).getByText("Physics")).toBeVisible();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("at 1600 px and wider every column starts shown", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {} }));
    try {
      renderApp("/crm/leads", LEAD, crmServer());
      const table = await screen.findByRole("table", { name: "Leads" });
      await within(table).findByRole("link", { name: "Sample Prospect 1" });
      const headers = within(table).getAllByRole("columnheader").map((cell) => cell.textContent?.trim() ?? "");
      for (const name of ["Source", "Subject", "Next follow-up"]) expect(headers.some((header) => header.includes(name))).toBe(true);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("fixes the Actions column at the end edge, opaque in both themes and on hover, over the scrolled cells", async () => {
    renderApp("/crm/leads", LEAD, crmServer());
    const table = await screen.findByRole("table", { name: "Leads" });
    await within(table).findByRole("link", { name: "Sample Prospect 1" });
    const head = within(table).getByRole("columnheader", { name: "Actions" });
    const cell = within(within(table).getAllByRole("row")[1]!).getAllByRole("cell").at(-1)!;
    for (const fixed of [head, cell]) {
      for (const name of ["sticky", "right-0", "z-10", "rounded-none", "shadow-sticky-end"]) {
        expect(fixed).toHaveClass(name);
      }
      expect(fixed.className).not.toMatch(/bg-transparent|\/\d+\b/);  // no see-through colour
    }
    expect(head).toHaveClass("bg-gray-50", "hover:bg-gray-50", "dark:bg-gray-800");
    expect(cell).toHaveClass("bg-white", "hover:bg-white", "dark:bg-gray-900", "dark:hover:bg-gray-900");
    // the head is no sortable, draggable header: no grip
    expect(within(head).queryByLabelText("Move the Actions column")).toBeNull();
  });

  it("pills carry the server's scoped counts; Mine and a stage change the list, never the counts' own filters", async () => {
    const user = userEvent.setup();
    const { fetch, router } = renderApp("/crm/leads", SALES, crmServer());
    const pills = within(await screen.findByRole("group", { name: "Lead views" }));
    expect(await pills.findByRole("button", { name: /^All open\s*6$/ })).toHaveAttribute("aria-pressed", "true");
    expect(pills.getByRole("button", { name: /^Mine\s*2$/ })).toBeVisible();
    expect(pills.getByRole("button", { name: /^No next step\s*1$/ })).toBeVisible();
    expect(pills.getByRole("button", { name: /^Contacted\s*2$/ })).toBeVisible();
    expect(pills.getByRole("button", { name: /^Lost\s*3$/ })).toBeVisible();
    expect(pills.getByRole("button", { name: /^Converted\s*1$/ })).toBeVisible();

    await user.click(pills.getByRole("button", { name: /^Mine/ }));
    await waitFor(() => expect(router.state.location.search).toBe("?assignee=me"));
    await waitFor(() => expect(urlsOf(fetch)).toContain("GET /api/crm/prospects/?assignee=me"));
    await user.click(pills.getByRole("button", { name: /^Contacted/ }));
    await waitFor(() => expect(router.state.location.search).toBe("?stage=contacted"));
    await user.click(pills.getByRole("button", { name: /^No next step/ }));
    await waitFor(() => expect(router.state.location.search).toBe("?next=none"));
    // the counts never carry a pill's own filter
    expect(requestsOf(fetch).filter((line) => line.includes("/counts/") && /stage=|next=|assignee=me/.test(line))).toEqual([]);
  });

  it("the search and the drawer's filters narrow the counts too", async () => {
    const { fetch } = renderApp("/crm/leads?search=amber&source=referral", LEAD, crmServer());
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    expect(urlsOf(fetch)).toContain("GET /api/crm/prospects/counts/?search=amber&source=referral");
  });

  it("the filter drawer applies its filters to the URL", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/crm/leads", LEAD, crmServer());
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    await user.click(screen.getByRole("button", { name: "Filter" }));
    const drawer = within(await screen.findByRole("dialog", { name: "Filter" }));
    await user.click(drawer.getByRole("button", { name: "People and source" }));
    await user.click(drawer.getByRole("button", { name: "Follow-ups and dates" }));
    await chooseOption(user, drawer.getByRole("combobox", { name: "Next follow-up" }), "Overdue");
    await chooseOption(user, drawer.getByRole("combobox", { name: "Assignee" }), "Sample Seller");
    await user.type(drawer.getByLabelText("Subject"), "physics");
    await user.click(drawer.getByRole("button", { name: "Apply Filters" }));
    await waitFor(() => expect(router.state.location.search).toBe("?assignee=u2&subject=physics&next=overdue"));
  });

  it("an 'own' reader may filter by themselves only", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/crm/leads", SALES, crmServer());
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    await user.click(screen.getByRole("button", { name: "Filter" }));
    const drawer = within(await screen.findByRole("dialog", { name: "Filter" }));
    await user.click(drawer.getByRole("button", { name: "People and source" }));
    await user.click(drawer.getByRole("combobox", { name: "Assignee" }));
    const options = within(await screen.findByRole("listbox")).getAllByRole("option").map((option) => option.textContent);
    expect(options).toEqual(["Anyone", "Me"]); // no "Unassigned", nobody else
    expect(urlsOf(fetch)).not.toContain("/api/crm/assignees/");
  });

  it("sorts on the server: a header click puts the sort in the URL and the request", async () => {
    const user = userEvent.setup();
    const { fetch, router } = renderApp("/crm/leads", LEAD, crmServer());
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    await user.click(screen.getByRole("button", { name: "Sort by Next follow-up" }));
    await waitFor(() => expect(router.state.location.search).toBe("?sort=next_follow_up"));
    await waitFor(() => expect(urlsOf(fetch)).toContain("GET /api/crm/prospects/?sort=next_follow_up"));
    // the re-sorted page may still be loading: wait for its header again
    await user.click(await screen.findByRole("button", { name: "Sort by Next follow-up" }));
    await waitFor(() => expect(router.state.location.search).toBe("?sort=-next_follow_up"));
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
    await user.click(screen.getByRole("button", { name: "Next page" }));
    await waitFor(() => expect(urlsOf(fetch)).toContain("GET /api/crm/prospects/?page=2"));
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
    expect(screen.getByText(/Exact match on a phone number or email/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Clear" }));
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
    expect(screen.getAllByRole("button", { name: "New lead" }).length).toBe(2);
  });

  it("a filter that matches nothing keeps the table and says so", async () => {
    renderApp("/crm/leads?subject=chemistry", SALES, crmServer((request, url) => (url.pathname === "/api/crm/prospects/" && request.method === "GET" ? Response.json(page([])) : undefined)));
    expect(await screen.findByText("No results.")).toBeVisible();
    expect(screen.queryByText("No leads yet")).toBeNull();
  });

  it("a failed load shows the error with Try again", async () => {
    renderApp("/crm/leads", READER, crmServer((_request, url) => (url.pathname === "/api/crm/prospects/" ? apiError(500, "server_error") : undefined)));
    expect(await screen.findByText("Could not load leads")).toBeVisible();
    expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
  });
});

describe("Leads list: bulk assign (crm.assign only)", () => {
  async function selectAndOpen(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole("checkbox", { name: "Select Sample Prospect 1" }));
    const bar = within(screen.getByRole("region", { name: "Selected rows" }));
    expect(bar.getAllByRole("button").map((button) => button.textContent?.trim())).toEqual(["1 lead selected", "Assign"]);
    await user.click(bar.getByRole("button", { name: "Assign" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Assign 1 lead" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Assign to" }), "Sample Seller");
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
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Assign 1 lead" })).toBeNull());
    expect(screen.queryByRole("region", { name: "Selected rows" })).toBeNull(); // the selection is cleared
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
    await user.click(screen.getByRole("checkbox", { name: "Select all rows on this page" }));
    expect(screen.getByRole("checkbox", { name: "Select Sample Prospect 2" })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Select all rows on this page" })).toBeChecked();
    const bar = within(screen.getByRole("region", { name: "Selected rows" }));
    expect(bar.getAllByRole("button").map((button) => button.textContent?.trim())).toEqual(["1 lead selected", "Assign"]);
    await user.click(bar.getByRole("button", { name: "Assign" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Assign 1 lead" }));
    await chooseOption(user, dialog.getByRole("combobox", { name: "Assign to" }), "Sample Seller");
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

  it("no export, no bulk delete, no select-all-matching", async () => {
    renderApp("/crm/leads", crmUser({ "crm.view": "all", "crm.manage": "all", "crm.assign": "all" }), crmServer());
    await screen.findByRole("link", { name: "Sample Prospect 1" });
    for (const name of [/export/i, /download/i, /delete/i, /select all matching/i, /csv/i]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
    expect(COUNTS.open).toBe(6);
  });
});

describe("Leads list: New lead", () => {
  async function fill(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole("button", { name: "New lead" }));
    const dialog = within(await screen.findByRole("dialog", { name: "New lead" }));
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
    expect(dialog.queryByRole("combobox", { name: "Assignee" })).toBeNull(); // no crm.assign: the creator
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
    await chooseOption(user, dialog.getByRole("combobox", { name: "Assignee" }), "Sample Seller");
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
