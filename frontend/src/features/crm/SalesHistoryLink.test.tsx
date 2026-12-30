import { screen, waitFor, within } from "@testing-library/react";

import type { ClientDetail } from "@/features/fleet/fleetApi";
import { meWith, page, requestsOf } from "@/test/api";
import { DETAIL } from "@/test/crm";
import { renderApp } from "@/test/renderApp";

/** A made-up client converted from the lead `p1` (PR C6). */
const CLIENT: ClientDetail = {
  id: "c9", name: "Sample Teacher Brand", slug: "sample-teacher", kind: "customer", stage: "uat", status: "active",
  support_policy: "stop", support_until: null, contract_start: null, contract_end: null, notes: "", domain: "", version: 2,
  pinned_release: null, pinned_release_tag: null, pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-12-09T10:00:00Z", updated_at: "2026-12-09T10:00:00Z", contacts: [],
};

function serve(byClient: () => Response) {
  return (request: Request, url: URL) => {
    if (url.pathname === "/api/clients/" && request.method === "GET") return Response.json(page([CLIENT]));
    if (url.pathname === "/api/clients/c9/" && request.method === "GET") return Response.json(CLIENT);
    if (url.pathname === "/api/crm/prospects/by-client/c9/") return byClient();
    return undefined;
  };
}

async function hub() {
  await screen.findByRole("heading", { name: "Sample Teacher Brand", level: 1 });
  return within(screen.getByRole("main"));
}

describe("Sales history on a client's page (PR C6)", () => {
  it("a CRM reader who may see the lead gets a link to its sheet", async () => {
    renderApp("/clients/c9", meWith("clients.view", "crm.view"), serve(() => Response.json({ ...DETAIL, id: "p1" })));
    const panel = await hub();
    expect(await panel.findByRole("link", { name: "Sales history" })).toHaveAttribute("href", "/crm/leads/p1");
  });

  it("no lead, or not one the reader may see (404): no link", async () => {
    const { fetch } = renderApp("/clients/c9", meWith("clients.view", "crm.view"),
      serve(() => Response.json({ code: "not_found", message: "Not found.", fields: {} }, { status: 404 })));
    const panel = await hub();
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/crm/prospects/by-client/c9/"));
    expect(panel.queryByRole("link", { name: "Sales history" })).toBeNull();
  });

  it("without a CRM permission the lead is never asked for", async () => {
    const { fetch } = renderApp("/clients/c9", meWith("clients.view"), serve(() => Response.json(DETAIL)));
    await hub();
    expect(await screen.findByRole("tab", { name: "Overview" })).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/crm/"))).toEqual([]);
    expect(screen.queryByRole("link", { name: "Sales history" })).toBeNull();
  });
});
