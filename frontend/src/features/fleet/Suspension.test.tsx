import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { ClientDetail } from "./fleetApi";
import type { Suspension } from "./suspensionApi";

const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: "2026-01-01", contract_end: null, notes: "", domain: "", version: 3,
  pinned_release: null, pinned_release_tag: null, pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z", contacts: [],
};
const SUSPENDED: ClientDetail = { ...CLIENT, status: "suspended", update_eligibility: { allowed: false, reason: "client_suspended" } };

const NONE: Suspension = {
  client: "c1", status: "active", version: 3, state: "none", request: null, file: null, confirmed_version: null,
  servers: 1, servers_installed: 0, servers_reporting: 0, servers_disagreeing: [], waiting: false, has_set: true,
  support_link_set: true, suspend_hold_minutes: 15,
};
const HELD: Suspension = {
  ...NONE, status: "suspended", version: 4, state: "suspension_pending", waiting: true,
  request: {
    id: "r1", kind: "suspend", state: "held", refusal: "", created_at: "2026-12-08T10:00:00Z", hold_ends_at: "2026-12-08T10:15:00Z",
    requested_by_me: false, approved: false,
  },
};
const SENT: Suspension = {
  ...HELD, waiting: false, request: { ...HELD.request!, state: "signed" }, file: { version: 1796000000, state: "signed" },
};

function serve(client: ClientDetail, state: Suspension, overrides: (request: Request, url: URL) => Response | undefined | Promise<Response | undefined> = () => undefined) {
  return async (request: Request, url: URL) => {
    const answer = await overrides(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/clients/" && request.method === "GET") return Response.json(page([client]));
    if (url.pathname === "/api/clients/c1/" && request.method === "GET") return Response.json(client);
    if (url.pathname === "/api/clients/c1/suspension/") return Response.json(state);
    return undefined;
  };
}

async function openClient(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "More: Client A" }));
  await user.click(await screen.findByRole("menuitem", { name: "Quick details" }));
  return within(await screen.findByRole("dialog", { name: "Client A" }));
}

const SUSPENDER = meWith("clients.view", "clients.suspend");
const OWNER = { ...meWith("clients.view", "clients.suspend", "features.sign"), roles: [{ id: "r0", name: "Owner", is_system: true }] };

describe("Suspending a client", () => {
  it("the clients list shows Suspension pending, not Suspended, until the file is installed (Supervisor 22:35)", async () => {
    renderApp("/clients", meWith("clients.view"), serve(SUSPENDED, HELD));
    const row = (await screen.findByRole("link", { name: "Client A" })).closest("[role=row]") as HTMLElement;
    await waitFor(() => expect(within(row).getByText("Suspension pending")).toBeInTheDocument());
    expect(within(row).queryByText("Stopped")).toBeNull();
  });

  it("the clients list shows Suspended once done, and the plain status for a client never suspended", async () => {
    renderApp("/clients", meWith("clients.view"), serve(SUSPENDED, { ...SENT, state: "suspended" }));
    const row = (await screen.findByRole("link", { name: "Client A" })).closest("[role=row]") as HTMLElement;
    expect(await within(row).findByText("Stopped")).toBeInTheDocument(); // the board's word for a suspended client
  });

  it("the clients list shows Un-suspension pending while the un-suspend is not installed", async () => {
    renderApp("/clients", meWith("clients.view"), serve(CLIENT, { ...HELD, status: "active", state: "unsuspension_pending" }));
    const row = (await screen.findByRole("link", { name: "Client A" })).closest("[role=row]") as HTMLElement;
    await waitFor(() => expect(within(row).getByText("Un-suspension pending")).toBeInTheDocument());
  });

  it("a client reader sees the pending state and why, and no Suspend button", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view"), serve(SUSPENDED, HELD));
    const panel = await openClient(user);
    expect((await panel.findAllByText("Suspension pending")).length).toBeGreaterThan(0);
    const note = panel.getByRole("status", { name: "Suspension pending" });
    expect(note).toHaveTextContent("Suspension waits until 12:15 (Cairo)");
    expect(note).toHaveTextContent("Any Owner may cancel it; another Owner (not the one who asked) may approve it now.");
    expect(note).toHaveTextContent("A critical alert stays open until it is done.");
    expect(panel.queryByRole("button", { name: /suspend/i })).toBeNull();
    // neither an Owner nor the one who asked: no button, and no words about approving their own
    expect(within(note).queryByRole("button")).toBeNull();
    expect(note).not.toHaveTextContent("Another Owner must approve");
  });

  it("says how many servers installed the file and that it is sent again every hour", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view"), serve(SUSPENDED, { ...SENT, servers: 2, servers_disagreeing: ["server-b"] }));
    const panel = await openClient(user);
    const note = await panel.findByRole("status", { name: "Suspension pending" });
    expect(note).toHaveTextContent("Version 30 Nov 2026, 02:53 is installed on 0 of 2 server(s) in service. The panel sends it again every hour");
    expect(note).toHaveTextContent("server-b reports not suspended.");
  });

  it("shows Suspended once done, and the plain status for a client never suspended", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view"), serve(SUSPENDED, { ...SENT, state: "suspended" }));
    const panel = await openClient(user);
    await waitFor(() => expect(panel.getAllByText("Suspended").length).toBeGreaterThan(0));
    expect(panel.queryByText("Suspension pending")).toBeNull();
    expect(panel.queryByRole("status", { name: /pending/ })).toBeNull();
  });

  it("suspends with what happens in plain words, a reason and a fresh code", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    let proven = false;
    renderApp("/clients", SUSPENDER, serve(CLIENT, NONE, async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") {
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/clients/c1/suspend/") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "clients.suspend" });
        bodies.push(await request.json());
        return Response.json({ client: { id: "c1", status: "suspended", version: 4 }, request: { id: "r1", kind: "suspend", state: "pending" } }, { status: 202 });
      }
      return undefined;
    }));
    const panel = await openClient(user);
    await user.click(await panel.findByRole("button", { name: "Suspend" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Suspend Client A?" }));
    expect(dialog.getByText(/its current features plus suspended mode/)).toBeVisible();
    expect(dialog.getByText(/Students see a “service temporarily suspended” page and no content/)).toBeVisible();
    expect(dialog.getByText(/The client's staff will be told to contact Khatwa Support/)).toBeVisible();
    expect(dialog.getByText(/open question Q12/)).toBeVisible();
    expect(dialog.getByText(/No deployment reaches this client while it is suspended/)).toBeVisible();
    expect(dialog.getByText(/15-minute hold first\. Every Owner is told\. Any Owner may cancel it, and another Owner \(not you\) may approve it sooner/)).toBeVisible();
    const submit = dialog.getByRole("button", { name: "Suspend client" });
    expect(submit).toBeDisabled(); // a reason first
    await user.type(dialog.getByLabelText("Reason"), "Invoices overdue for 60 days");
    await user.click(submit);
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    await user.type(stepUp.getByLabelText("Authenticator code"), "135791");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Suspend Client A?" })).toBeNull());
    expect(bodies).toEqual([{ version: 3, reason: "Invoices overdue for 60 days" }]);
  });

  it("un-suspends a suspended client, and offers Suspend again while the suspension is pending", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    renderApp("/clients", SUSPENDER, serve(SUSPENDED, { ...SENT, request: { ...SENT.request!, state: "cancelled" }, file: null }, async (request, url) => {
      if (url.pathname.endsWith("/unsuspend/") || url.pathname.endsWith("/suspend/")) {
        bodies.push([url.pathname, await request.json()]);
        return Response.json({ client: { id: "c1", status: "active", version: 5 }, request: { id: "r2", kind: "unsuspend", state: "pending" } }, { status: 202 });
      }
      return undefined;
    }));
    const panel = await openClient(user);
    expect(await panel.findByRole("status", { name: "Suspension pending" })).toHaveTextContent("An Owner cancelled the file before it was signed. Suspend the client again to settle it.");
    await user.click(await panel.findByRole("button", { name: "Suspend again" }));
    let dialog = within(await screen.findByRole("dialog", { name: "Suspend Client A?" }));
    expect(dialog.getByRole("note")).toHaveTextContent("restores agreement with its servers");
    await user.keyboard("{Escape}");
    await user.click(panel.getByRole("button", { name: "Un-suspend" }));
    dialog = within(await screen.findByRole("dialog", { name: "Un-suspend Client A?" }));
    expect(dialog.getByText(/the client gets back exactly its features/)).toBeVisible();
    expect(dialog.getByText("The signer signs it at once: an un-suspension has no hold. Every Owner is told.")).toBeVisible();
    expect(dialog.queryByText(/hold first/)).toBeNull();
    await user.type(dialog.getByLabelText("Reason"), "Paid in full");
    await user.click(dialog.getByRole("button", { name: "Un-suspend client" }));
    await waitFor(() => expect(bodies).toEqual([["/api/clients/c1/unsuspend/", { version: 4, reason: "Paid in full" }]]));
  });

  it("hides Suspend again while the suspension still waits for the signer, as the server would refuse it", async () => {
    const user = userEvent.setup();
    renderApp("/clients", OWNER, serve(SUSPENDED, HELD));
    const panel = await openClient(user);
    expect(await panel.findByRole("button", { name: "Approve now" })).toBeVisible();
    expect(panel.getByRole("button", { name: "Un-suspend" })).toBeVisible();
    expect(panel.queryByRole("button", { name: "Suspend again" })).toBeNull();
  });

  it("offers Suspend again once the signer decided (here: refused), to settle the pending status", async () => {
    const user = userEvent.setup();
    const refused = { ...HELD, waiting: false, request: { ...HELD.request!, state: "refused" as const, refusal: "client_archived" } };
    renderApp("/clients", OWNER, serve(SUSPENDED, refused));
    const panel = await openClient(user);
    expect(await panel.findByRole("button", { name: "Suspend again" })).toBeVisible();
  });

  it("a request still waiting for the signer blocks a new one, in words", async () => {
    const user = userEvent.setup();
    renderApp("/clients", SUSPENDER, serve(SUSPENDED, HELD));
    const panel = await openClient(user);
    await user.click(await panel.findByRole("button", { name: "Un-suspend" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Un-suspend Client A?" }));
    expect(dialog.getByRole("alert")).toHaveTextContent("still waiting for the signer. An Owner may cancel it");
    expect(dialog.getByRole("button", { name: "Un-suspend client" })).toBeDisabled();
    expect(dialog.queryByLabelText("Reason")).toBeNull();
  });

  it("a client with nothing to sign cannot be suspended, and a refusal is shown in words", async () => {
    const user = userEvent.setup();
    renderApp("/clients", SUSPENDER, serve(CLIENT, { ...NONE, has_set: false }));
    const panel = await openClient(user);
    await user.click(await panel.findByRole("button", { name: "Suspend" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Suspend Client A?" }));
    expect(dialog.getByRole("alert")).toHaveTextContent("no features file and no chosen package");
  });

  it("shows the server's refusal in words", async () => {
    const user = userEvent.setup();
    renderApp("/clients", SUSPENDER, serve(CLIENT, NONE, (_request, url) =>
      url.pathname === "/api/clients/c1/suspend/" ? apiError(409, "suspension_waiting") : undefined));
    const panel = await openClient(user);
    await user.click(await panel.findByRole("button", { name: "Suspend" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Suspend Client A?" }));
    await user.type(dialog.getByLabelText("Reason"), "Overdue");
    await user.click(dialog.getByRole("button", { name: "Suspend client" }));
    expect(await dialog.findByText(/An Owner may cancel it on the client's page, under Features, Technical details/)).toBeVisible();
  });

  it("a second Owner sees Approve now and Cancel; Approve asks for a fresh code first, then a confirm", async () => {
    const user = userEvent.setup();
    const calls: string[] = [];
    let approved = false;
    renderApp("/clients", OWNER, serve(SUSPENDED, HELD, async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") {
        calls.push(`step-up ${((await request.json()) as { purpose: string }).purpose}`);
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/clients/c1/suspend/approve/") {
        calls.push(`approve ${JSON.stringify(await request.json())}`);
        approved = true;
        return Response.json({ request: { id: "r1", kind: "suspend", state: "held", approved: true } }, { status: 202 });
      }
      if (url.pathname === "/api/clients/c1/suspension/" && approved) {
        return Response.json({ ...HELD, request: { ...HELD.request!, approved: true } });
      }
      return undefined;
    }));
    const panel = await openClient(user);
    const note = await panel.findByRole("status", { name: "Suspension pending" });
    expect(note).toHaveTextContent("Suspension waits until 12:15 (Cairo)");
    expect(within(note).getByRole("button", { name: "Cancel" })).toBeVisible();
    await user.click(within(note).getByRole("button", { name: "Approve now" }));
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    expect(calls).toEqual([]); // nothing is approved before the code
    await user.type(stepUp.getByLabelText("Authenticator code"), "135791");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    const confirm = within(await screen.findByRole("alertdialog", { name: "Approve this suspension now?" }));
    expect(confirm.getByText(/Every Owner is told that you approved it/)).toBeVisible();
    await user.click(confirm.getByRole("button", { name: "Approve and sign now" }));
    await waitFor(() => expect(calls).toEqual(["step-up features.suspend_approve", 'approve {"request":"r1"}']));
    expect(await panel.findByText("Another Owner approved it: the signer signs it now, then sends it to the servers.")).toBeVisible();
    expect(panel.queryByRole("button", { name: "Approve now" })).toBeNull();
    expect(panel.queryByText(/Suspension waits until/)).toBeNull();
  });

  it("the Owner who asked sees why they cannot approve, and may still cancel", async () => {
    const user = userEvent.setup();
    renderApp("/clients", OWNER, serve(SUSPENDED, { ...HELD, request: { ...HELD.request!, requested_by_me: true } }));
    const panel = await openClient(user);
    const note = await panel.findByRole("status", { name: "Suspension pending" });
    expect(note).toHaveTextContent("You asked for this suspension. Another Owner must approve it to sign it sooner.");
    expect(within(note).queryByRole("button", { name: "Approve now" })).toBeNull();
    expect(within(note).getByRole("button", { name: "Cancel" })).toBeVisible();
  });

  it("a requester who is not an Owner sees why, and no button", async () => {
    const user = userEvent.setup();
    renderApp("/clients", SUSPENDER, serve(SUSPENDED, { ...HELD, request: { ...HELD.request!, requested_by_me: true } }));
    const panel = await openClient(user);
    const note = await panel.findByRole("status", { name: "Suspension pending" });
    expect(note).toHaveTextContent("Another Owner must approve it");
    expect(within(note).queryByRole("button")).toBeNull();
  });

  it("an approval the server refuses is shown in words in the confirm", async () => {
    const user = userEvent.setup();
    renderApp("/clients", OWNER, serve(SUSPENDED, HELD, (_request, url) => {
      if (url.pathname === "/api/auth/step-up/") return new Response(null, { status: 204 });
      if (url.pathname === "/api/clients/c1/suspend/approve/") return apiError(403, "self_approval");
      return undefined;
    }));
    const panel = await openClient(user);
    await user.click(await panel.findByRole("button", { name: "Approve now" }));
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    await user.type(stepUp.getByLabelText("Authenticator code"), "135791");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    const confirm = within(await screen.findByRole("alertdialog", { name: "Approve this suspension now?" }));
    await user.click(confirm.getByRole("button", { name: "Approve and sign now" }));
    expect(await confirm.findByText("You asked for this suspension. Another Owner must approve it.")).toBeVisible();
  });

  it("an un-suspension shows no hold and no approve or cancel buttons", async () => {
    const user = userEvent.setup();
    const unsuspend = { ...HELD.request!, kind: "unsuspend" as const, state: "pending" as const, hold_ends_at: null };
    renderApp("/clients", OWNER, serve(CLIENT, { ...HELD, status: "active", state: "unsuspension_pending", request: unsuspend }));
    const panel = await openClient(user);
    const note = await panel.findByRole("status", { name: "Un-suspension pending" });
    expect(note).toHaveTextContent("The features file waits for the signer.");
    expect(note).not.toHaveTextContent(/hold/);
    expect(within(note).queryByRole("button")).toBeNull();
  });

  it("an archived client asks nothing about suspension and offers no action", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/clients", SUSPENDER, serve({ ...CLIENT, status: "archived" }, NONE));
    const panel = await openClient(user);
    expect((await panel.findAllByText("Archived", { selector: "div" })).length).toBeGreaterThan(0);
    expect(panel.queryByRole("button", { name: /suspend/i })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/suspension/"))).toEqual([]);
  });

  it("the edit form no longer changes the status", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.manage"), serve(CLIENT, NONE));
    const panel = await openClient(user);
    await user.click(await panel.findByRole("button", { name: "Edit" }));
    const form = within(await screen.findByRole("dialog", { name: "Edit client Client A" }));
    expect(form.queryByRole("combobox", { name: "Status" })).toBeNull();
    expect(form.getByRole("combobox", { name: "Kind" })).toBeVisible();
  });

  it("a state that cannot be read says so on the client's page, instead of no note", async () => {
    let fails = true;
    const user = userEvent.setup();
    renderApp("/clients/c1", meWith("clients.view"), serve(SUSPENDED, SENT, (_request, url) =>
      (fails && url.pathname === "/api/clients/c1/suspension/" ? apiError(500, "server_error") : undefined)));
    const title = await screen.findByText("Could not load the client's suspension");
    expect(screen.queryByRole("status", { name: "Suspension pending" })).toBeNull();
    fails = false;
    await user.click(within(title.closest("[role=alert]") as HTMLElement).getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("status", { name: "Suspension pending" })).toBeVisible();
  });

  it("an Owner who reads Arabic gets the note, its actions and the dialog in Arabic", async () => {
    const user = userEvent.setup();
    const me = { ...OWNER, language: "ar" as const };
    renderApp("/clients/c1", me, serve(SUSPENDED, { ...HELD, servers_disagreeing: ["alpha-1"] }));
    const note = await screen.findByRole("status", { name: "الإيقاف مستني" });
    expect(note).toHaveTextContent("الإيقاف مستني لحد 12:15 (القاهرة)");
    expect(within(note).getByRole("button", { name: "وافق دلوقتي" })).toBeVisible();
    // names stay as they are; every other word is Arabic
    expect(note.textContent!.replace(/alpha-1|Owners?/g, "")).not.toMatch(/[A-Za-z]{2,}/);
    await user.click(screen.getByRole("button", { name: "إلغاء الإيقاف" }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByRole("alert");
    expect(dialog.textContent!.replace(/Client A|Owners?|features|Features/g, "")).not.toMatch(/[A-Za-z]{2,}/);
  });
});
