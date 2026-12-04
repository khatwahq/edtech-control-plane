import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { signedInRefresh } from "@/lib/api/signOutBroadcast";
import { meWith, page } from "@/test/api";

import { App } from "./App";
import { store } from "./store";

const CONTACT_EMAIL = "pat.contact@example.test";
const CLIENT = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: null, contract_end: null, notes: "", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null, update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z",
};

describe("sign-out in another tab", () => {
  it("takes this tab to the login page and empties its cache, contacts included", async () => {
    vi.stubGlobal("fetch", vi.fn(async (request: Request) => {
      const { pathname } = new URL(request.url);
      if (pathname === "/api/me/") return Response.json(meWith("clients.view"));
      if (pathname === "/api/clients/") return Response.json(page([CLIENT]));
      if (pathname === "/api/clients/c1/") {
        return Response.json({ ...CLIENT, contacts: [{ id: "p1", name: "Pat Contact", email: CONTACT_EMAIL, phone: "", role_label: "" }] });
      }
      return Response.json({}, { status: 200 });
    }));
    window.history.pushState({}, "", "/clients?client=c1");
    render(<App />);
    await userEvent.setup().click(await screen.findByRole("tab", { name: /^Contacts/ }));
    expect(await screen.findByText(CONTACT_EMAIL)).toBeVisible();

    // what another tab's sign-out sends (Header and the 401 handler announce it)
    const otherTab = new BroadcastChannel("control-plane-session");
    otherTab.postMessage("signed-out");
    otherTab.close();

    await waitFor(() => expect(window.location.pathname).toBe("/login"));
    await waitFor(() => expect(Object.keys(store.getState().api.queries).filter((key) => key.startsWith("getClient"))).toEqual([]));
    await new Promise((resolve) => setTimeout(resolve, 50)); // a late answer or a refetch would land now
    expect(Object.keys(store.getState().api.queries).filter((key) => key.startsWith("getClient"))).toEqual([]);
    expect(JSON.stringify(store.getState())).not.toContain(CONTACT_EMAIL);
    expect(screen.queryByText(CONTACT_EMAIL)).toBeNull();
    expect(await screen.findByText("You signed out in another tab. Sign in again.")).toBeInTheDocument();
  });
});

describe("a browser without BroadcastChannel", () => {
  it("asks for the signed-in user every minute, so another tab's sign-out is found by its 401", () => {
    expect(signedInRefresh()).toEqual({ refetchOnFocus: true, pollingInterval: 0 });
    vi.stubGlobal("BroadcastChannel", undefined);
    expect(signedInRefresh()).toEqual({ refetchOnFocus: true, pollingInterval: 60_000 });
  });
});
