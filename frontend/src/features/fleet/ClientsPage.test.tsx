import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith, page, requestsOf, signOutFromMenu } from "@/test/api";
import { openClientHub } from "@/test/clientHub";
import { renderApp } from "@/test/renderApp";

import { type ClientDetail, fleetApi } from "./fleetApi";

// Personal data that must never reach the URL, the console or the store after use.
const PERSON = { name: "Pat Contact", email: "pat.contact@example.test", phone: "+15550100200" };

const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: "2026-01-01", contract_end: null, notes: "", domain: "", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z",
  contacts: [{ id: "p1", ...PERSON, role_label: "Head teacher" }],
};

function serve(overrides: (request: Request, url: URL) => Response | undefined | Promise<Response | undefined> = () => undefined) {
  return async (request: Request, url: URL) => {
    const answer = await overrides(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/clients/counts/") return Response.json({ all: 11, uat: 5, live: 5, stopped: 1, archived: 2 });
    if (url.pathname === "/api/clients/summary/") {
      // the list has no contacts, as on the server
      const hidden = { hidden: true };
      return Response.json(page([{ ...Object.fromEntries(Object.entries(CLIENT).filter(([key]) => key !== "contacts")), health: hidden, version_running: hidden, share: hidden, package: hidden }]));
    }
    if (url.pathname === "/api/clients/c1/" && request.method === "GET") return Response.json(CLIENT);
    if (url.pathname === "/api/auth/logout/") return new Response(null, { status: 204 });
    return undefined;
  };
}

const VIEW = meWith("clients.view");
const MANAGE = meWith("clients.manage");

const openClient = (user: ReturnType<typeof userEvent.setup>) => openClientHub(user);

/** Opens the client's page on its People tab. */
const openContacts = (user: ReturnType<typeof userEvent.setup>) => openClientHub(user, /^People/);

it.each([
  ["ar", 2, "امسح الفلاتر علشان تشوف كل العملاء."], ["ar", 5, "امسح الفلاتر علشان تشوف الـ 5 عملاء."], ["ar", 14, "امسح الفلاتر علشان تشوف الـ 14 عميل."],
  ["en", 2, "Clear the filters to see every client."], ["en", 14, "Clear the filters to see all 14 clients."],
] as const)("in %s, a search with no match says how many clients there are (%i)", async (language, all, text) => {
  renderApp("/clients?search=north", { ...meWith("clients.view"), language }, (_request, url) => {
    if (url.pathname === "/api/clients/counts/") return Response.json({ all, uat: 0, live: all, stopped: 0, archived: 0 });
    return url.pathname.startsWith("/api/clients/") ? Response.json({ count: 0, next: null, previous: null, results: [] }) : undefined;
  });
  expect(await screen.findByText((shown) => shown.endsWith(text))).toBeVisible();
});

it.each([[5, "1–1 من 5 عملاء"], [14, "1–1 من 14 عميل"]])("the footer counts %i clients in Arabic", async (count, text) => {
  renderApp("/clients", { ...VIEW, language: "ar" as const }, serve(async (request, url) => {
    if (url.pathname !== "/api/clients/summary/") return undefined;
    return Response.json({ ...await (await serve()(request, url))!.json() as object, count });
  }));
  expect(await screen.findByText(text)).toBeVisible();
});

describe("Clients page: gating", () => {
  it("without a clients permission: no link and no data, even on a direct URL", async () => {
    const { fetch } = renderApp("/clients", meWith("servers.view"), serve());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Clients" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/clients"))).toEqual([]);
  });

  it("clients.view: the link sits under Workspace, the list shows, nothing to change", async () => {
    renderApp("/clients", VIEW, serve());
    expect(await screen.findByRole("link", { name: "Client A" })).toBeVisible();
    const operations = within(screen.getByRole("region", { name: "Workspace" }));
    expect(operations.getByRole("link", { name: /^Clients/ })).toHaveAttribute("href", "/clients");
    expect(screen.queryByRole("heading", { name: "Fleet" })).toBeNull(); // empty group: not shown
    expect(screen.queryByRole("heading", { name: "Admin" })).toBeNull(); // nothing in it for this user
    expect(screen.queryByRole("button", { name: "New client" })).toBeNull();
  });

  it("has the board's list header: a 28 px title with the count, Export in its place but soon", async () => {
    renderApp("/clients", VIEW, serve());
    const title = await screen.findByRole("heading", { name: "Clients", level: 1 });
    expect(title).toHaveClass("text-[28px]", "font-semibold");
    expect(screen.queryByText("OPERATIONS")).toBeNull(); // the old eyebrow is gone
    expect(screen.getByRole("button", { name: "Export" })).toHaveAttribute("aria-disabled", "true");
  });

  it("a client's own path (an alert's link) opens the client's hub", async () => {
    const { router } = renderApp("/clients/c1", VIEW, serve());
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
    expect(router.state.location.pathname).toBe("/clients/c1");
  });

  it("a client's own path grants nothing: without a clients permission, no data", async () => {
    const { fetch } = renderApp("/clients/c1", meWith("servers.view"), serve());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/clients"))).toEqual([]);
  });
});

describe("Clients page: a row opens the client's page", () => {
  it("anywhere on the row, but not on its checkbox or its menu", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/clients", MANAGE, serve());
    const row = (await screen.findByRole("link", { name: "Client A" })).closest<HTMLElement>("[role=row]")!;
    await user.click(within(row).getByRole("checkbox"));
    await user.click(within(row).getByRole("button", { name: "More: Client A" }));
    expect(await screen.findByRole("menuitem", { name: "Open client" })).toBeVisible();
    expect(screen.queryByRole("menuitem", { name: "Quick details" })).toBeNull();
    await user.keyboard("{Escape}");
    expect(router.state.location.pathname).toBe("/clients");
    await user.click(within(row).getAllByRole("cell").at(-2)!);
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
    expect(router.state.location.pathname).toBe("/clients/c1");
  });
});

describe("Clients page: the contract line", () => {
  it.each([
    ["en", "2026-01-01", null, "ContractFrom 1 Jan 2026, with no end date"],
    ["en", null, "2026-12-31", "ContractUntil 31 Dec 2026, with no start date"],
    ["ar", "2026-01-01", null, "العقدمن 1 يناير 2026، من غير تاريخ نهاية"],
  ])("says in words which end of the contract is missing (%s, %s, %s)", async (language, contract_start, contract_end, line) => {
    renderApp(`/clients/${CLIENT.id}`, { ...meWith("clients.view"), language: language as "en" | "ar" },
      serve((request, url) => (url.pathname === "/api/clients/c1/" && request.method === "GET" ? Response.json({ ...CLIENT, contract_start, contract_end }) : undefined)));
    const label = await screen.findByText(language === "ar" ? "العقد" : "Contract", { selector: "dt, span" });
    expect(label.parentElement!.textContent!.replace(/[\u2068\u2069]/g, "")).toBe(line);
  });

  const NO_CONTRACT = { ...CLIENT, contract_start: null, contract_end: null };
  const noContract = serve((request, url) => (url.pathname === "/api/clients/c1/" && request.method === "GET" ? Response.json(NO_CONTRACT) : undefined));

  it.each([
    [["clients.view"], false],
    [["clients.view", "finance.view"], true],
  ])("with no contract dates: one dash, and Record the contract only for a finance reader (%j)", async (keys, shown) => {
    const user = userEvent.setup();
    renderApp("/clients", meWith(...keys), noContract);
    const panel = await openClient(user);
    const line = (await panel.findByText("Contract")).parentElement!;
    expect(line.textContent).toBe(shown ? "Contract—Record the contract" : "Contract—");
    const link = panel.queryByRole("link", { name: "Record the contract" });
    expect(Boolean(link)).toBe(shown);
    if (link) expect(link).toHaveAttribute("href", "/finance/contracts/c1");
  });
});

describe("Clients page: the business source warning", () => {
  it("a client reader sees the warning on the sheet, with no business number and no business request", async () => {
    const user = userEvent.setup();
    const missing = { ...CLIENT, business_source: null, business_source_missing: true };
    const { fetch } = renderApp("/clients", VIEW, serve((request, url) =>
      url.pathname === "/api/clients/c1/" && request.method === "GET" ? Response.json(missing) : undefined));
    const panel = await openClient(user);
    expect(await panel.findByText("No business source.")).toBeVisible();
    expect(panel.getByRole("status")).toHaveTextContent(/more than one server in service/);
    expect(panel.queryByRole("link", { name: "Business numbers" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("business"))).toEqual([]);
  });

  it("shows no warning when the flag is off", async () => {
    const user = userEvent.setup();
    renderApp("/clients", VIEW, serve((request, url) =>
      url.pathname === "/api/clients/c1/" && request.method === "GET"
        ? Response.json({ ...CLIENT, business_source_missing: false }) : undefined));
    const panel = await openClient(user);
    await panel.findByText("Support policy");
    expect(panel.queryByText("No business source.")).toBeNull();
  });
});

describe("Clients page: filters", () => {
  it("applies the search, a status tab and a filter to the URL and to the request, and back to page 1", async () => {
    const user = userEvent.setup();
    const { router, fetch } = renderApp("/clients?page=3", VIEW, serve());
    await screen.findByRole("link", { name: "Client A" });
    await user.type(screen.getByRole("searchbox", { name: "Search clients" }), "Client A");
    await waitFor(() => expect(router.state.location.search).toBe("?search=Client+A"), { timeout: 3000 }); // applied as typed (debounced), page 1
    await user.click(within(screen.getByRole("group", { name: "Client status" })).getByRole("button", { name: /^Live/ }));
    await user.click(screen.getByRole("button", { name: "Filter, 1 active" }));
    await user.click(await screen.findByRole("combobox", { name: "Kind" }));
    await user.click(await screen.findByRole("option", { name: "Internal" }, { timeout: 3000 }));
    await user.click(screen.getByRole("button", { name: /^Show/ }));
    await waitFor(() => expect(router.state.location.search).toBe("?search=Client+A&stage=live&status=active&kind=internal"), { timeout: 3000 });
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/clients/summary/?search=Client+A&stage=live&status=active&kind=internal"));
  });

  it("keeps menu edits in the draft until Show writes the URL and resets the page; Clear all empties the draft", async () => {
    const user = userEvent.setup();
    const initial = "?search=school&kind=internal&page=3";
    const { router, fetch } = renderApp(`/clients${initial}`, VIEW, serve());
    await screen.findByRole("link", { name: "Client A" });
    await user.click(screen.getByRole("button", { name: "Filter, 1 active" }));
    const menu = within(await screen.findByRole("dialog", { name: "Filter clients" }));
    expect(menu.getByRole("combobox", { name: "Kind" })).toHaveTextContent("Internal");
    await user.click(menu.getByRole("button", { name: "Clear all" }));
    expect(menu.getByRole("combobox", { name: "Kind" })).toHaveTextContent("Any kind");
    expect(router.state.location.search).toBe(initial); // nothing written yet
    await user.click(menu.getByRole("checkbox", { name: "Stopped" }));
    await user.click(menu.getByRole("button", { name: /^Show/ }));
    await waitFor(() => expect(router.state.location.search).toBe("?search=school&status=suspended"));
    expect(screen.queryByRole("dialog", { name: "Filter clients" })).toBeNull();
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/clients/summary/?search=school&status=suspended"));
  });

  it("filters by several healths and by blocked updates; the counts follow, and a balance due waits for its rule", async () => {
    const user = userEvent.setup();
    const { router, fetch } = renderApp("/clients", meWith("clients.view", "servers.view"), serve());
    await screen.findByRole("link", { name: "Client A" });
    await user.click(screen.getByRole("button", { name: "Filter" }));
    const menu = within(await screen.findByRole("dialog", { name: "Filter clients" }));
    expect(menu.getByRole("switch", { name: "Has a balance due" })).toHaveAttribute("aria-disabled", "true");
    await user.click(menu.getByRole("checkbox", { name: "Warning" }));
    await user.click(menu.getByRole("checkbox", { name: "Down" }));
    await user.click(menu.getByRole("switch", { name: "Updates blocked" }));
    await user.click(menu.getByRole("button", { name: /^Show/ }));
    await waitFor(() => expect(router.state.location.search).toBe("?health=warn%2Cdown&updates_blocked=true"));
    expect(screen.getByRole("button", { name: "Filter, 3 active" })).toBeInTheDocument();
    await waitFor(() => expect(requestsOf(fetch)).toEqual(expect.arrayContaining([
      "GET /api/clients/summary/?health=warn%2Cdown&updates_blocked=true", "GET /api/clients/counts/?health=warn%2Cdown&updates_blocked=true"])));
  });

  it("without a server reader health cannot be chosen, and a shared link's health is not sent", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/clients?health=down", VIEW, serve());
    await screen.findByRole("link", { name: "Client A" });
    await user.click(screen.getByRole("button", { name: /^Filter/ }));
    const menu = within(await screen.findByRole("dialog", { name: "Filter clients" }));
    for (const name of ["Healthy", "Warning", "Down"]) expect(menu.getByRole("checkbox", { name })).toBeDisabled();
    expect(requestsOf(fetch).filter((line) => line.includes("health"))).toEqual([]);
  });

  it("the page size is the server's page_size, kept in the URL; an unknown one is not sent", async () => {
    const user = userEvent.setup();
    const { router, fetch } = renderApp("/clients?page=2&page_size=7", VIEW, serve());
    await screen.findByRole("link", { name: "Client A" });
    expect(requestsOf(fetch)).toContain("GET /api/clients/summary/?page=2");
    await user.click(screen.getByRole("combobox", { name: "Rows per page" }));
    await user.click(await screen.findByRole("option", { name: "10 per page" }));
    await waitFor(() => expect(router.state.location.search).toBe("?page_size=10"));
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/clients/summary/?page_size=10"));
  });

  it("status \"all\" in the URL still asks for archived clients too", async () => {
    const { fetch } = renderApp("/clients?status=all", VIEW, serve());
    await screen.findByRole("link", { name: "Client A" });
    expect(requestsOf(fetch)).toContain("GET /api/clients/summary/?include_archived=true");
  });

  it("each status tab shows the server's count for the same search, from one request", async () => {
    const user = userEvent.setup();
    const { router, fetch } = renderApp("/clients?search=north", VIEW, serve());
    await screen.findByRole("link", { name: "Client A" });
    const tabs = within(screen.getByRole("group", { name: "Client status" }));
    await waitFor(() => expect(tabs.getByRole("button", { name: /^Archived/ })).toHaveTextContent("Archived2"));
    expect(requestsOf(fetch).filter((line) => line.includes("search=north"))).toEqual(expect.arrayContaining(["GET /api/clients/counts/?search=north", "GET /api/clients/summary/?search=north"]));
    expect(requestsOf(fetch).filter((line) => line.includes("search=north"))).toHaveLength(2);
    expect(tabs.getByRole("button", { name: /^All/ })).toHaveAttribute("aria-pressed", "true");
    await user.click(tabs.getByRole("button", { name: /^Archived/ }));
    await waitFor(() => expect(router.state.location.search).toBe("?search=north&status=archived"));
    expect(tabs.getByRole("button", { name: /^Archived/ })).toHaveAttribute("aria-pressed", "true");
  });

  it("reads the filters from the URL it was opened with", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/clients?kind=internal&support_policy=continue&page=2", VIEW, serve());
    await screen.findByRole("link", { name: "Client A" });
    expect(requestsOf(fetch)).toContain("GET /api/clients/summary/?support_policy=continue&kind=internal&page=2");
    await user.click(screen.getByRole("button", { name: "Filter, 2 active" }));
    expect(await screen.findByRole("combobox", { name: "Kind" })).toHaveTextContent("Internal");
  });
});

describe("Clients page: versioned writes", () => {
  it("a stale save shows the client as it is now, keeps this person's edits, and saves on the new version", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    // someone else renamed the client after this page loaded
    const current = { ...CLIENT, name: "Client A (renamed)", version: 2 };
    renderApp("/clients", MANAGE, serve(async (request, url) => {
      if (url.pathname === "/api/clients/c1/" && request.method === "PATCH") {
        sent.push(await request.json());
        return sent.length === 1
          ? apiError(409, "stale_version", { version: 2, current })
          : Response.json({ ...current, notes: "Paid in March", version: 3 });
      }
      return undefined;
    }));
    const panel = await openClient(user);
    await user.click(panel.getByRole("button", { name: "Edit" }));
    const form = within(screen.getByRole("dialog", { name: "Edit client Client A" }));
    await user.type(form.getByLabelText(/^Notes/), "Paid in March");
    await user.click(form.getByRole("button", { name: "Save changes" }));
    expect(await form.findByRole("alert")).toHaveTextContent("Someone else changed this meanwhile");
    expect(sent[0]).toEqual({ version: 1, notes: "Paid in March" });
    expect(form.getByLabelText("Name")).toHaveValue("Client A (renamed)"); // their change, shown
    expect(form.getByLabelText(/^Notes/)).toHaveValue("Paid in March"); // this person's edit, kept
    await user.click(form.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(sent[1]).toEqual({ version: 2, notes: "Paid in March" })); // never the old name
  });

  it("sets the client's domain, and shows a taken domain as the server's refusal", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    renderApp("/clients", MANAGE, serve(async (request, url) => {
      if (url.pathname === "/api/clients/c1/" && request.method === "PATCH") {
        sent.push(await request.json());
        return apiError(409, "domain_taken");
      }
      return undefined;
    }));
    const panel = await openClient(user);
    await user.click(panel.getByRole("button", { name: "Edit" }));
    const form = within(screen.getByRole("dialog", { name: "Edit client Client A" }));
    await user.type(form.getByLabelText(/^Domain/), "a.example.test");
    await user.click(form.getByRole("button", { name: "Save changes" }));
    expect(await form.findByRole("alert")).toHaveTextContent("Another client already has this domain.");
    expect(sent).toEqual([{ version: 1, domain: "a.example.test" }]);
  });

  it("428 version_required: explains, and keeps the edit on screen", async () => {
    const user = userEvent.setup();
    renderApp("/clients", MANAGE, serve((request, url) =>
      url.pathname === "/api/clients/c1/" && request.method === "PATCH" ? apiError(428, "version_required") : undefined));
    const panel = await openClient(user);
    await user.click(panel.getByRole("button", { name: "Edit" }));
    const form = within(screen.getByRole("dialog", { name: "Edit client Client A" }));
    await user.type(form.getByLabelText(/^Notes/), "Kept");
    await user.click(form.getByRole("button", { name: "Save changes" }));
    expect(await form.findByRole("alert")).toHaveTextContent("This page is out of date. Reload it and try again.");
    expect(form.getByLabelText(/^Notes/)).toHaveValue("Kept");
  });

  it("archives only after confirmation, naming the version", async () => {
    const user = userEvent.setup();
    const archived: unknown[] = [];
    const { fetch } = renderApp("/clients", MANAGE, serve(async (request, url) => {
      if (url.pathname === "/api/clients/c1/archive/") {
        archived.push(await request.json());
        return Response.json({ ...CLIENT, status: "archived", version: 2 });
      }
      return undefined;
    }));
    const panel = await openClient(user);
    const archiveAction = async () => {
      await user.click(panel.getByRole("button", { name: "More actions" }));
      await user.click(await screen.findByRole("menuitem", { name: "Archive client" }));
    };
    await archiveAction();
    const confirm = within(await screen.findByRole("alertdialog", { name: "Archive Client A?" }));
    expect(requestsOf(fetch).some((line) => line.includes("/archive/"))).toBe(false);
    await user.click(confirm.getByRole("button", { name: "Cancel" }));
    expect(archived).toEqual([]);
    await archiveAction();
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Archive client" }));
    await waitFor(() => expect(archived).toEqual([{ version: 1 }]));
  });
});

describe("Clients page: contacts are personal data", () => {
  it("adds a contact; contact data never reaches the URL, a request URL or the console, and leaves the store on sign-out", async () => {
    const user = userEvent.setup();
    const logged = (["log", "info", "warn", "error", "debug"] as const).map((level) => vi.spyOn(console, level));
    const added: unknown[] = [];
    const added2 = { ...CLIENT, version: 2, contacts: [...CLIENT.contacts, { id: "p2", name: "Sam Second", email: "sam.second@example.test", phone: "+15550100300", role_label: "" }] };
    const { router, fetch, store } = renderApp("/clients", MANAGE, serve(async (request, url) => {
      if (url.pathname === "/api/clients/c1/contacts/") {
        added.push(await request.json());
        return Response.json(added2, { status: 201 });
      }
      return undefined;
    }));
    const panel = await openContacts(user);
    expect(panel.getByTitle(PERSON.email)).toBeVisible();
    await user.click(panel.getByRole("button", { name: "Add person" }));
    const form = within(screen.getByRole("dialog", { name: "Add a contact to Client A" }));
    await user.type(form.getByLabelText("Contact name"), "Sam Second");
    await user.type(form.getByLabelText("Email"), "sam.second@example.test");
    await user.type(form.getByLabelText("Phone"), "+15550100300");
    await user.click(form.getByRole("button", { name: "Add contact" }));
    await waitFor(() => expect(added).toEqual([{ version: 1, name: "Sam Second", email: "sam.second@example.test", phone: "+15550100300" }]));

    const secrets = [PERSON.name, PERSON.email, PERSON.phone, "Sam Second", "sam.second@example.test", "+15550100300"];
    const leaks = (text: string) => secrets.filter((value) => text.includes(value) || text.includes(encodeURIComponent(value)));
    expect(leaks(router.state.location.pathname + router.state.location.search + router.state.location.hash)).toEqual([]);
    expect(router.state.location.pathname).toBe("/clients/c1"); // only the client's id
    expect(leaks(requestsOf(fetch).join("\n"))).toEqual([]);
    expect(leaks(JSON.stringify(logged.flatMap((spy) => spy.mock.calls)))).toEqual([]);
    // the write's answer (the client with its contacts) does not stay in the mutation state once it settled
    expect(JSON.stringify(store.getState().api.mutations)).not.toContain("sam.second@example.test");

    await signOutFromMenu(user);
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    // The login page empties the cache once the protected pages are gone; nothing of the clients pages comes back.
    const clientQueries = () => Object.keys(store.getState().api.queries).filter((key) => key.startsWith("getClient"));
    await waitFor(() => expect(clientQueries()).toEqual([]));
    await new Promise((resolve) => setTimeout(resolve, 50)); // a late answer would land now
    expect(clientQueries()).toEqual([]);
    expect(leaks(JSON.stringify(store.getState()))).toEqual([]);
    expect(screen.queryByTitle(PERSON.email)).toBeNull();
  });

  it("a stale contact edit keeps what was typed and saves on the client's new version", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    const current = { ...CLIENT, version: 4, contacts: [{ ...CLIENT.contacts[0]!, role_label: "Principal" }] };
    renderApp("/clients", MANAGE, serve(async (request, url) => {
      if (url.pathname === "/api/clients/c1/contacts/p1/") {
        sent.push(await request.json());
        return sent.length === 1 ? apiError(409, "stale_version", { version: 4, current }) : Response.json({ ...current, version: 5 });
      }
      return undefined;
    }));
    const panel = await openContacts(user);
    await user.click(panel.getByRole("button", { name: `Actions: ${PERSON.name}` }));
    await user.click(await screen.findByRole("menuitem", { name: "Edit" }));
    const form = within(screen.getByRole("dialog", { name: "Edit contact" }));
    await user.clear(form.getByLabelText("Phone"));
    await user.type(form.getByLabelText("Phone"), "+15550100999");
    await user.click(form.getByRole("button", { name: "Save contact" }));
    expect(await form.findByRole("alert")).toHaveTextContent("Someone else changed this meanwhile");
    expect(form.getByLabelText("Phone")).toHaveValue("+15550100999");
    expect(form.getByLabelText(/^Role/)).toHaveValue("Principal");
    await user.click(form.getByRole("button", { name: "Save contact" }));
    await waitFor(() => expect(sent).toEqual([{ version: 1, phone: "+15550100999" }, { version: 4, phone: "+15550100999" }]));
  });

  it("removing a contact sends the version seen when the dialog opened, not one that arrived meanwhile", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    const { store } = renderApp("/clients", MANAGE, serve(async (request, url) => {
      if (url.pathname === "/api/clients/c1/contacts/p1/remove/") {
        sent.push(await request.json());
        return apiError(409, "stale_version", { version: 2, current: { ...CLIENT, version: 2 } });
      }
      return undefined;
    }));
    const panel = await openContacts(user);
    await user.click(panel.getByRole("button", { name: `Actions: ${PERSON.name}` }));
    await user.click(await screen.findByRole("menuitem", { name: "Remove" }));
    const confirm = within(await screen.findByRole("alertdialog", { name: "Remove this contact?" }));
    // someone else edited the contact; a refresh brings version 2 while the dialog is open
    act(() => {
      store.dispatch(fleetApi.util.upsertQueryData("getClient", "c1", { ...CLIENT, version: 2, contacts: [{ ...CLIENT.contacts[0]!, phone: "+15550100777" }] }));
    });
    await user.click(confirm.getByRole("button", { name: "Remove contact" }));
    expect(await confirm.findByRole("alert")).toHaveTextContent("Someone else changed this meanwhile");
    expect(sent).toEqual([{ version: 1 }]); // the version the person decided on: the server refuses, nothing is lost
  });
});

describe("Clients page: the support WhatsApp group link", () => {
  const LINK = "https://chat.whatsapp.com/DemoInviteCode0000000";
  const withLink = { ...CLIENT, support_whatsapp_url: LINK };

  it("a client reader sees it as selectable text, never as a link", async () => {
    const user = userEvent.setup();
    renderApp("/clients", VIEW, serve((request, url) =>
      url.pathname === "/api/clients/c1/" && request.method === "GET" ? Response.json(withLink) : undefined));
    const panel = await openClient(user);
    const value = await panel.findByTitle(LINK);
    expect(value.querySelector(".select-all") ?? value.firstElementChild).toHaveClass("select-all");
    expect(value.closest("a")).toBeNull();
    // the row's edit counter is no business of the reader (it is sent on save, never shown)
    expect(panel.queryByText("Version")).toBeNull();
    expect(document.querySelector('a[href*="whatsapp"]')).toBeNull();
  });

  it("shows a dash when the client has none", async () => {
    const user = userEvent.setup();
    renderApp("/clients", VIEW, serve((request, url) =>
      url.pathname === "/api/clients/c1/" && request.method === "GET"
        ? Response.json({ ...CLIENT, support_whatsapp_url: null }) : undefined));
    const panel = await openClient(user);
    expect((await panel.findByText("WhatsApp")).parentElement!.textContent).toBe("WhatsApp—");
  });

  it("the form refuses another host before sending, then sends the trimmed link", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    renderApp("/clients", MANAGE, serve(async (request, url) => {
      if (url.pathname === "/api/clients/c1/" && request.method === "PATCH") {
        sent.push(await request.json());
        return Response.json({ ...withLink, version: 2 });
      }
      return undefined;
    }));
    const panel = await openClient(user);
    await user.click(panel.getByRole("button", { name: "Edit" }));
    const form = within(screen.getByRole("dialog", { name: "Edit client Client A" }));
    const input = form.getByLabelText("Support WhatsApp group link");
    expect(form.getByText(/^A chat\.whatsapp\.com\/… group invite link \(https\) only/)).toBeVisible();
    await user.type(input, "https://wa.me/DemoInviteCode0000000");
    expect(form.getByRole("alert")).toHaveTextContent("Only a WhatsApp group invite link");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(form.getByRole("button", { name: "Save changes" })).toBeDisabled();
    await user.clear(input);
    await user.type(input, `${LINK}  `);
    expect(form.queryByRole("alert")).toBeNull();
    await user.click(form.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(sent).toEqual([{ version: 1, support_whatsapp_url: LINK }]));
  });

  it("clearing sends null, and the server's refusal shows under the field", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    renderApp("/clients", MANAGE, serve(async (request, url) => {
      if (url.pathname === "/api/clients/c1/" && request.method === "GET") return Response.json(withLink);
      if (url.pathname === "/api/clients/c1/" && request.method === "PATCH") {
        sent.push(await request.json());
        return apiError(400, "invalid", { fields: { support_whatsapp_url: ["Refused by the server."] } });
      }
      return undefined;
    }));
    const panel = await openClient(user);
    await user.click(panel.getByRole("button", { name: "Edit" }));
    const form = within(screen.getByRole("dialog", { name: "Edit client Client A" }));
    const input = form.getByLabelText("Support WhatsApp group link");
    expect(input).toHaveValue(LINK);
    await user.clear(input);
    await user.click(form.getByRole("button", { name: "Save changes" }));
    expect(await form.findByText("Refused by the server.")).toBeVisible();
    expect(sent).toEqual([{ version: 1, support_whatsapp_url: null }]);
  });
});
