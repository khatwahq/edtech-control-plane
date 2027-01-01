import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { meWith, page } from "@/test/api";
import { renderApp } from "@/test/renderApp";

const client = (id: string, name: string) => ({
  id, name, slug: id, kind: "customer", stage: "live", status: "active", support_policy: "stop", support_until: null, contract_start: null, contract_end: null,
  notes: "", domain: `${id}.example.test`, version: 1, pinned_release: null, pinned_release_tag: null, pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" }, created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z", contacts: [],
});
const CLIENTS = [client("c1", "Sample One"), client("c2", "Sample Two")];
const suspension = (id: string) => ({
  client: id, status: "active", version: 1, state: "none", request: null, file: null, confirmed_version: null, servers: 1, servers_installed: 0,
  servers_reporting: 0, servers_disagreeing: [], waiting: false, has_set: true, support_link_set: true, suspend_hold_minutes: 15,
});
const serve = (_request: Request, url: URL) => {
  const suspended = CLIENTS.find((row) => url.pathname === `/api/clients/${row.id}/suspension/`);
  if (suspended) return Response.json(suspension(suspended.id));
  const found = CLIENTS.find((row) => url.pathname === `/api/clients/${row.id}/`);
  return found ? Response.json(found) : url.pathname === "/api/servers/" ? Response.json(page([])) : undefined;
};

describe("a page that one record's address opens", () => {
  it("starts anew for another record: browser Back never brings an open window and its typed text to another client", async () => {
    const user = userEvent.setup();
    const { router, fetch } = renderApp("/clients/c2", meWith("clients.view", "clients.suspend"), serve);
    await screen.findByRole("heading", { name: "Sample Two", level: 1 }); // from now on it is in the cache, so the next visit has no loading state
    await act(() => router.navigate("/clients/c1"));
    await screen.findByRole("heading", { name: "Sample One", level: 1 });
    await user.click(screen.getByRole("button", { name: "Suspend" }));
    const dialog = await screen.findByRole("dialog", { name: "Suspend Sample One?" });
    await user.type(await within(dialog).findByRole("textbox", { name: /Reason/ }), "only for Sample One");

    await act(() => router.navigate(-1));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(await screen.findByRole("heading", { name: "Sample Two", level: 1 })).toBeInTheDocument();
    expect(screen.queryByDisplayValue("only for Sample One")).toBeNull();
    expect(fetch.mock.calls.filter(([request]) => request.method !== "GET")).toEqual([]);
  });

  it("stays as it is when only the tab in the address changes", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/clients/c1", meWith("clients.view", "clients.suspend"), serve);
    await user.click(await screen.findByRole("button", { name: "Suspend" }));
    await user.type(await within(await screen.findByRole("dialog")).findByRole("textbox", { name: /Reason/ }), "still typed");
    await act(() => router.navigate("/clients/c1?tab=people"));
    expect(screen.getByDisplayValue("still typed")).toBeInTheDocument();
  });
});
