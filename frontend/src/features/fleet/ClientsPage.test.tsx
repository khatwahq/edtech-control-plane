import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith, page, requestsOf, signOutFromMenu } from "@/test/api";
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
    if (url.pathname === "/api/clients/" && request.method === "GET") {
      // the list has no contacts, as on the server
      return Response.json(page([Object.fromEntries(Object.entries(CLIENT).filter(([key]) => key !== "contacts"))]));
    }
    if (url.pathname === "/api/clients/c1/" && request.method === "GET") return Response.json(CLIENT);
    if (url.pathname === "/api/auth/logout/") return new Response(null, { status: 204 });
    return undefined;
  };
}

const VIEW = meWith("clients.view");
const MANAGE = meWith("clients.manage");

async function openClient(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "Client A" }));
  return within(await screen.findByRole("dialog", { name: "Client A" }));
}

/** Opens the client's sheet on its Contacts tab. */
async function openContacts(user: ReturnType<typeof userEvent.setup>) {
  const panel = await openClient(user);
  await user.click(panel.getByRole("tab", { name: /^Contacts/ }));
  return panel;
}

describe("Clients page: gating", () => {
  it("without a clients permission: no link and no data, even on a direct URL", async () => {
    const { fetch } = renderApp("/clients", meWith("servers.view"), serve());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Clients" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/clients"))).toEqual([]);
  });

  it("clients.view: the link sits under Operations, the list shows, nothing to change", async () => {
    renderApp("/clients", VIEW, serve());
    expect(await screen.findByRole("button", { name: "Client A" })).toBeVisible();
    const operations = within(screen.getByRole("region", { name: "Operations" }));
    expect(operations.getByRole("link", { name: "Clients" })).toHaveAttribute("href", "/clients");
    expect(screen.queryByRole("heading", { name: "Business" })).toBeNull(); // empty group: not shown
    expect(screen.queryByRole("heading", { name: "Admin" })).toBeNull(); // nothing in it for this user
    expect(screen.queryByRole("button", { name: "Create client" })).toBeNull();
  });

  it("has the v3 page header: a 34 px title and no banner picture", async () => {
    renderApp("/clients", VIEW, serve());
    const title = await screen.findByRole("heading", { name: "Clients", level: 2 });
    expect(title).toHaveClass("text-title", "font-semibold"); // the v3 page header: a 34 px title, with no banner and no picture
    expect(title.closest("header")!.querySelector("img")).toBeNull();
  });

  it("a client's own path (an alert's link) opens the Clients page with its sheet", async () => {
    const { router } = renderApp("/clients/c1", VIEW, serve());
    expect(await screen.findByRole("dialog", { name: "Client A" })).toBeVisible();
    expect(router.state.location.pathname).toBe("/clients");
    expect(router.state.location.search).toBe("?client=c1");
  });

  it("a client's own path grants nothing: without a clients permission, no data", async () => {
    const { fetch } = renderApp("/clients/c1", meWith("servers.view"), serve());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/clients"))).toEqual([]);
  });
});

describe("Clients page: the client's finance link", () => {
  it.each([
    [["clients.view"], false],
    [["clients.view", "clients.business_metrics"], false],
    [["clients.view", "finance.view"], true],
    [["clients.view", "finance.manage"], true],
    [["clients.view", "finance.record_payment"], true],
  ])("links the client's finance page only for a finance reader (%j)", async (keys, shown) => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/clients", meWith(...keys), serve());
    const panel = await openClient(user);
    await panel.findByRole("tab", { name: "Details" });
    const link = panel.queryByRole("link", { name: "Finance" });
    expect(Boolean(link)).toBe(shown);
    if (link) expect(link).toHaveAttribute("href", "/finance/contracts/c1");
    expect(requestsOf(fetch).filter((line) => line.includes("/api/finance/"))).toEqual([]);
  });
});

describe("Clients page: the contract line", () => {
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
    await panel.findByRole("tab", { name: "Details" });
    expect(panel.queryByText("No business source.")).toBeNull();
  });
});

describe("Clients page: filters", () => {
  it("applies the search, a status tab and a filter to the URL and to the request, and back to page 1", async () => {
    const user = userEvent.setup();
    const { router, fetch } = renderApp("/clients?page=3", VIEW, serve());
    await screen.findByRole("button", { name: "Client A" });
    await user.type(screen.getByRole("searchbox", { name: "Search clients" }), "Client A");
    await waitFor(() => expect(router.state.location.search).toBe("?search=Client+A"), { timeout: 3000 }); // applied as typed (debounced), page 1
    await user.click(within(screen.getByRole("group", { name: "Client status" })).getByRole("button", { name: /^Live/ }));
    await user.click(screen.getByRole("button", { name: "Filter, 1 active" }));
    await user.click(await screen.findByRole("button", { name: "Kind" }));
    await user.click(await screen.findByRole("combobox", { name: "Kind" }));
    await user.click(await screen.findByRole("option", { name: "Internal" }, { timeout: 3000 }));
    await user.click(screen.getByRole("button", { name: "Apply Filters" }));
    await waitFor(() => expect(router.state.location.search).toBe("?search=Client+A&stage=live&kind=internal"), { timeout: 3000 });
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/clients/?search=Client+A&stage=live&kind=internal"));
  });

  it("keeps drawer edits and Reset in the draft until Apply Filters writes the URL and resets the page", async () => {
    const user = userEvent.setup();
    const initial = "?search=school&kind=internal&page=3";
    const { router, fetch } = renderApp(`/clients${initial}`, VIEW, serve());
    await screen.findByRole("button", { name: "Client A" });
    await user.click(screen.getByRole("button", { name: "Filter, 1 active" }));
    const drawer = within(await screen.findByRole("dialog", { name: "Filter" }));
    await user.click(drawer.getByRole("button", { name: "Kind" }));
    expect(drawer.getByRole("combobox", { name: "Kind" })).toHaveTextContent("Internal");
    await user.click(drawer.getByRole("button", { name: "Reset" }));
    expect(drawer.getByRole("combobox", { name: "Kind" })).toHaveTextContent("Any kind");
    await user.click(drawer.getByRole("button", { name: "Status & stage" }));
    await user.click(drawer.getByRole("combobox", { name: "Status" }));
    await user.click(await screen.findByRole("option", { name: "All, archived included" }));
    await user.keyboard("{Escape}");
    expect(drawer.getByRole("combobox", { name: "Status" })).toHaveTextContent("Any status");
    await user.click(drawer.getByRole("combobox", { name: "Status" }));
    await user.click(await screen.findByRole("option", { name: "All, archived included" }));
    expect(router.state.location.search).toBe(initial);
    expect(requestsOf(fetch)).not.toContain("GET /api/clients/?search=school&include_archived=true");
    await user.click(drawer.getByRole("button", { name: "Apply Filters" }));
    await waitFor(() => expect(router.state.location.search).toBe("?search=school&status=all"));
    expect(screen.queryByRole("dialog", { name: "Filter" })).toBeNull();
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/clients/?search=school&include_archived=true"));
  });

  it("status \"all\" in the URL still asks for archived clients too", async () => {
    const { fetch } = renderApp("/clients?status=all", VIEW, serve());
    await screen.findByRole("button", { name: "Client A" });
    expect(requestsOf(fetch)).toContain("GET /api/clients/?include_archived=true");
  });

  it("each status tab shows the server's count for the same search, one row per count request", async () => {
    const user = userEvent.setup();
    const { router, fetch } = renderApp("/clients?search=north", VIEW, serve());
    await screen.findByRole("button", { name: "Client A" });
    const tabs = within(screen.getByRole("group", { name: "Client status" }));
    await waitFor(() => expect(tabs.getByRole("button", { name: /^Archived/ })).toHaveTextContent("Archived1"));
    expect(requestsOf(fetch)).toEqual(expect.arrayContaining([
      "GET /api/clients/?search=north&page_size=1",
      "GET /api/clients/?search=north&stage=uat&page_size=1",
      "GET /api/clients/?search=north&stage=live&page_size=1",
      "GET /api/clients/?search=north&status=suspended&page_size=1",
      "GET /api/clients/?search=north&status=archived&page_size=1",
    ]));
    expect(tabs.getByRole("button", { name: /^All/ })).toHaveAttribute("aria-pressed", "true");
    await user.click(tabs.getByRole("button", { name: /^Archived/ }));
    await waitFor(() => expect(router.state.location.search).toBe("?search=north&status=archived"));
    expect(tabs.getByRole("button", { name: /^Archived/ })).toHaveAttribute("aria-pressed", "true");
  });

  it("reads the filters from the URL it was opened with", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/clients?kind=internal&support_policy=continue&page=2", VIEW, serve());
    await screen.findByRole("button", { name: "Client A" });
    expect(requestsOf(fetch)).toContain("GET /api/clients/?support_policy=continue&kind=internal&page=2");
    await user.click(screen.getByRole("button", { name: "Filter, 2 active" }));
    await user.click(await screen.findByRole("button", { name: "Kind" }));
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
    await user.click(panel.getByRole("button", { name: "Archive" }));
    const confirm = within(await screen.findByRole("alertdialog", { name: "Archive Client A?" }));
    expect(requestsOf(fetch).some((line) => line.includes("/archive/"))).toBe(false);
    await user.click(confirm.getByRole("button", { name: "Cancel" }));
    expect(archived).toEqual([]);
    await user.click(panel.getByRole("button", { name: "Archive" }));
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
    expect(panel.getByText(PERSON.email)).toBeVisible();
    await user.click(panel.getByRole("button", { name: "Add contact" }));
    const form = within(screen.getByRole("dialog", { name: "Add a contact to Client A" }));
    await user.type(form.getByLabelText("Contact name"), "Sam Second");
    await user.type(form.getByLabelText("Email"), "sam.second@example.test");
    await user.type(form.getByLabelText("Phone"), "+15550100300");
    await user.click(form.getByRole("button", { name: "Add contact" }));
    await waitFor(() => expect(added).toEqual([{ version: 1, name: "Sam Second", email: "sam.second@example.test", phone: "+15550100300" }]));

    const secrets = [PERSON.name, PERSON.email, PERSON.phone, "Sam Second", "sam.second@example.test", "+15550100300"];
    const leaks = (text: string) => secrets.filter((value) => text.includes(value) || text.includes(encodeURIComponent(value)));
    expect(leaks(router.state.location.pathname + router.state.location.search + router.state.location.hash)).toEqual([]);
    expect(router.state.location.search).toBe("?client=c1"); // only the client's id
    expect(leaks(requestsOf(fetch).join("\n"))).toEqual([]);
    expect(leaks(JSON.stringify(logged.flatMap((spy) => spy.mock.calls)))).toEqual([]);
    // the write's answer (the client with its contacts) does not stay in the mutation state once it settled
    expect(JSON.stringify(store.getState().api.mutations)).not.toContain("sam.second@example.test");

    await user.keyboard("{Escape}");
    // the panel closes asynchronously; until then the page behind it is hidden from assistive technology
    await signOutFromMenu(user);
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    // The login page empties the cache once the protected pages are gone; nothing of the clients pages comes back.
    const clientQueries = () => Object.keys(store.getState().api.queries).filter((key) => key.startsWith("getClient"));
    await waitFor(() => expect(clientQueries()).toEqual([]));
    await new Promise((resolve) => setTimeout(resolve, 50)); // a late answer would land now
    expect(clientQueries()).toEqual([]);
    expect(leaks(JSON.stringify(store.getState()))).toEqual([]);
    expect(screen.queryByText(PERSON.email)).toBeNull();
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
    await user.click(panel.getByRole("button", { name: `Edit contact ${PERSON.name}` }));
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
    await user.click(panel.getByRole("button", { name: "Remove" }));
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

  it("a client reader sees it as selectable monospace text, never as a link", async () => {
    const user = userEvent.setup();
    renderApp("/clients", VIEW, serve((request, url) =>
      url.pathname === "/api/clients/c1/" && request.method === "GET" ? Response.json(withLink) : undefined));
    const panel = await openClient(user);
    const value = await panel.findByText(LINK);
    expect(value.tagName).toBe("CODE");
    expect(value).toHaveClass("select-all", "font-mono");
    expect(value.closest("a")).toBeNull();
    expect(panel.getByText("Support WhatsApp group link").tagName).toBe("DT");
    // the row's edit counter is no business of the reader (it is sent on save, never shown)
    expect(panel.queryByText("Version")).toBeNull();
    expect(document.querySelector('a[href*="whatsapp"]')).toBeNull();
    expect(panel.queryByText("Not set")).toBeNull();
  });

  it("says Not set when the client has none", async () => {
    const user = userEvent.setup();
    renderApp("/clients", VIEW, serve((request, url) =>
      url.pathname === "/api/clients/c1/" && request.method === "GET"
        ? Response.json({ ...CLIENT, support_whatsapp_url: null }) : undefined));
    const panel = await openClient(user);
    const row = (await panel.findByText("Support WhatsApp group link")).closest("div")!;
    expect(within(row as HTMLElement).getByText("Not set")).toBeVisible();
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
    expect(form.getByText(/^Paste the support group's WhatsApp invite link/)).toBeVisible();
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

  it("a paste with WhatsApp's ?mode=gi_t is cleaned: the form shows what is saved and sends only that", async () => {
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
    await user.type(input, `  chat.whatsapp.com/DemoInviteCode0000000?mode=gi_t `);
    expect(form.queryByRole("alert")).toBeNull();
    expect(input).not.toHaveAttribute("aria-invalid");
    expect(form.getByText(/^Saved as/)).toHaveTextContent("Saved as chat.whatsapp.com/DemoInviteCode0000000 (over https; WhatsApp's extras removed)");
    await user.click(form.getByRole("button", { name: "Save changes" }));
    // the paste goes trimmed; the server cleans it and stores the canonical link
    await waitFor(() => expect(sent).toEqual([{ version: 1, support_whatsapp_url: "chat.whatsapp.com/DemoInviteCode0000000?mode=gi_t" }]));
  });

  it("an evil paste is still refused, with no Saved as line", async () => {
    const user = userEvent.setup();
    renderApp("/clients", MANAGE, serve());
    const panel = await openClient(user);
    await user.click(panel.getByRole("button", { name: "Edit" }));
    const form = within(screen.getByRole("dialog", { name: "Edit client Client A" }));
    const input = form.getByLabelText("Support WhatsApp group link");
    for (const evil of ["https://chat.whatsapp.com.evil.com/DemoInviteCode0000000?mode=gi_t", "https://chat.whatsapp.com:8443/DemoInviteCode0000000"]) {
      await user.clear(input);
      await user.type(input, evil);
      expect(form.getByRole("alert")).toHaveTextContent("Only a WhatsApp group invite link");
      expect(form.queryByText(/^Saved as/)).toBeNull();
      expect(form.getByRole("button", { name: "Save changes" })).toBeDisabled();
    }
  });

  it("the create form shows the stage as a UAT | Live choice with Live locked, and never sends it", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    renderApp("/clients", MANAGE, serve(async (request, url) => {
      if (url.pathname === "/api/clients/" && request.method === "POST") {
        sent.push(await request.json());
        return Response.json({ ...CLIENT, id: "c2", name: "Client B", slug: "client-b" }, { status: 201 });
      }
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: "Create client" }));
    const form = within(await screen.findByRole("dialog", { name: "Create client" }));
    const stage = form.getByRole("radiogroup", { name: "Stage" });
    expect(within(stage).getByRole("radio", { name: "UAT" })).toHaveAttribute("aria-checked", "true");
    const live = within(stage).getByRole("radio", { name: "Live" });
    expect(live).toHaveAttribute("aria-checked", "false");
    expect(live).toHaveAttribute("aria-disabled", "true");
    expect(form.queryByRole("textbox", { name: "Stage" })).toBeNull();
    expect(form.getByText(/Every new client starts in UAT/)).toBeVisible();
    await user.type(form.getByLabelText("Name"), "Client B");
    await user.type(form.getByLabelText("Slug"), "client-b");
    await user.type(form.getByLabelText("Support WhatsApp group link"), `${LINK}?mode=gi_t`);
    await user.click(form.getByRole("button", { name: "Create client" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ name: "Client B", slug: "client-b", support_whatsapp_url: `${LINK}?mode=gi_t` });
    expect(sent[0]).not.toHaveProperty("stage");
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
