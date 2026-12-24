import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { ClientDetail } from "../fleetApi";

const PAT = { id: "p1", name: "Pat Contact", email: "pat@example.test", phone: "+15550100200", role_label: "Head teacher" };
const SAM = { id: "p2", name: "Sam Second", email: "", phone: "", role_label: "" };
const LINK = "https://chat.whatsapp.com/DemoInviteCode0000000";
const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "continue",
  support_until: "2026-12-31", contract_start: null, contract_end: null, notes: "", domain: "a.example.test", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null, support_whatsapp_url: LINK,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z", contacts: [PAT, SAM],
};
const VIEW = meWith("clients.view");
const MANAGE = meWith("clients.view", "clients.manage");

type Handler = (request: Request, url: URL) => Response | undefined | Promise<Response | undefined>;
function serve(client: ClientDetail = CLIENT, extra: Handler = () => undefined): Handler {
  return async (request, url) => {
    const answer = await extra(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/clients/c1/" && request.method === "GET") return Response.json(client);
    return undefined;
  };
}
async function openTab(me = MANAGE, handler: Handler = serve()) {
  const view = renderApp("/clients/c1?tab=people", me, handler);
  await screen.findByRole("table", { name: "People on the platform" }).catch(() => undefined);
  return view;
}

describe("Client hub: People and support", () => {
  it("lists the contacts on the board's table with real names, roles, phones and emails", async () => {
    await openTab(VIEW);
    const table = within(await screen.findByRole("table", { name: "People on the platform" }));
    expect(table.getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(["Person", "Role", "Phone", "Email"]);
    const row = within(table.getAllByRole("row")[1]!);
    expect(row.getByText("Pat Contact")).toBeVisible();
    expect(row.getByText("PC")).toBeInTheDocument();
    expect(row.getByText("Head teacher")).toBeVisible();
    expect(row.getByText("+15550100200")).toBeVisible();
    expect(row.getByText("pat@example.test")).toBeVisible();
    expect(within(table.getAllByRole("row")[2]!).getAllByText("—")).toHaveLength(3); // no role, phone or email
  });

  it("shows the support terms from the client; the group link is selectable text, never a link", async () => {
    await openTab(VIEW);
    expect(await screen.findByText("Keep updating when support ends")).toBeVisible();
    expect(screen.getByText("31 Dec 2026")).toBeVisible();
    const value = screen.getByText(LINK);
    expect(value.tagName).toBe("CODE");
    expect(value).toHaveClass("select-all", "font-mono");
    expect(value.closest("a")).toBeNull();
  });

  it("draws nothing for the data the API does not have: tickets, last seen, contact the owner, inbox", async () => {
    await openTab(VIEW);
    await screen.findByText("Pat Contact");
    for (const text of [/Last seen/, /ticket/i, /Contact the owner/, /support inbox/i, /Message on WhatsApp/]) expect(screen.queryByText(text)).toBeNull();
    expect(document.querySelector('a[href*="whatsapp"], a[href^="tel:"]')).toBeNull();
  });

  it("without clients.manage: no Add person and no row menus", async () => {
    await openTab(VIEW);
    await screen.findByText("Pat Contact");
    expect(screen.queryByRole("button", { name: /Add person/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Actions/ })).toBeNull();
  });

  it("no contacts, no support link: quiet empty states", async () => {
    await openTab(MANAGE, serve({ ...CLIENT, contacts: [], support_until: null, support_whatsapp_url: null }));
    expect(await screen.findByText("No contacts yet")).toBeVisible();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByRole("button", { name: /Add person/ })).toBeVisible();
    expect(screen.getByText("Not set")).toBeVisible();
  });

  it("an archived client cannot have its contacts changed", async () => {
    await openTab(MANAGE, serve({ ...CLIENT, status: "archived" }));
    expect(await screen.findByText("Restore the client to change its contacts.")).toBeVisible();
    expect(screen.queryByRole("button", { name: /Add person/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Actions/ })).toBeNull();
  });

  it("Add person opens the contact form and adds through the same write; nothing personal reaches the URL", async () => {
    const user = userEvent.setup();
    const added: unknown[] = [];
    const next = { ...CLIENT, version: 2, contacts: [...CLIENT.contacts, { id: "p3", name: "Nia New", email: "nia@example.test", phone: "", role_label: "" }] };
    const { router, fetch } = await openTab(MANAGE, serve(CLIENT, async (request, url) => {
      if (url.pathname === "/api/clients/c1/contacts/") { added.push(await request.json()); return Response.json(next, { status: 201 }); }
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: /Add person/ }));
    const form = within(screen.getByRole("dialog", { name: "Add a contact to Client A" }));
    await user.type(form.getByLabelText("Contact name"), "Nia New");
    await user.type(form.getByLabelText("Email"), "nia@example.test");
    await user.click(form.getByRole("button", { name: "Add contact" }));
    await waitFor(() => expect(added).toEqual([{ version: 1, name: "Nia New", email: "nia@example.test" }]));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(router.state.location.search).toBe("?tab=people");
    expect(requestsOf(fetch).join("\n")).not.toContain("nia");
  });

  it("the row menu edits a contact (a stale edit keeps what was typed) and removes it after a confirmation", async () => {
    const user = userEvent.setup();
    const edits: unknown[] = [];
    const removes: unknown[] = [];
    const current = { ...CLIENT, version: 4, contacts: [{ ...PAT, role_label: "Principal" }, SAM] };
    await openTab(MANAGE, serve(CLIENT, async (request, url) => {
      if (url.pathname === "/api/clients/c1/contacts/p1/") {
        edits.push(await request.json());
        return edits.length === 1 ? apiError(409, "stale_version", { version: 4, current }) : Response.json({ ...current, version: 5 });
      }
      if (url.pathname === "/api/clients/c1/contacts/p2/remove/") { removes.push(await request.json()); return Response.json({ ...CLIENT, version: 2, contacts: [PAT] }); }
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: "Actions: Pat Contact" }));
    await user.click(await screen.findByRole("menuitem", { name: "Edit" }));
    const form = within(await screen.findByRole("dialog", { name: "Edit contact" }));
    await user.clear(form.getByLabelText("Phone"));
    await user.type(form.getByLabelText("Phone"), "+15550100999");
    await user.click(form.getByRole("button", { name: "Save contact" }));
    expect(await form.findByRole("alert")).toHaveTextContent("Someone else changed this meanwhile");
    expect(form.getByLabelText(/^Role/)).toHaveValue("Principal");
    await user.click(form.getByRole("button", { name: "Save contact" }));
    await waitFor(() => expect(edits).toEqual([{ version: 1, phone: "+15550100999" }, { version: 4, phone: "+15550100999" }]));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    await user.click(await screen.findByRole("button", { name: "Actions: Sam Second" }));
    await user.click(await screen.findByRole("menuitem", { name: "Remove" }));
    const confirm = within(await screen.findByRole("alertdialog", { name: "Remove this contact?" }));
    await user.click(confirm.getByRole("button", { name: "Remove contact" }));
    await waitFor(() => expect(removes).toEqual([{ version: 1 }])); // the version on screen (the mock keeps serving version 1)
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  });

  it("cancelling the remove confirmation sends nothing", async () => {
    const user = userEvent.setup();
    const { fetch } = await openTab();
    await user.click(await screen.findByRole("button", { name: "Actions: Pat Contact" }));
    await user.click(await screen.findByRole("menuitem", { name: "Remove" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(requestsOf(fetch).filter((line) => line.includes("remove"))).toEqual([]);
  });
});
