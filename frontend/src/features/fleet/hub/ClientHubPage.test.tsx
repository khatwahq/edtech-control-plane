import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { ClientDetail } from "../fleetApi";
import { activityText } from "./activityText";

const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: null, contract_end: null, notes: "", domain: "a.example.test", version: 1,
  pinned_release: null, pinned_release_tag: "v1.3.1", pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z",
  contacts: [{ id: "p1", name: "Pat Contact", email: "pat@example.test", phone: "", role_label: "Owner" }],
};
const SERVER = { id: "s1", label: "client-a-staging-1", status: "ready", plan: "Cloud VPS 10", region: "EU", client: "c1", client_name: "Client A" };

function serve(request: Request, url: URL) {
  if (url.pathname === "/api/clients/c1/" && request.method === "GET") return Response.json(CLIENT);
  if (url.pathname === "/api/servers/") return Response.json(page([SERVER]));
  if (url.pathname === "/api/clients/c1/running/") return Response.json({ results: [{ server: { id: "s1", label: "x" }, release: { id: "r1", tag: "v1.3.1" }, recorded_at: null, attention: null }] });
  if (url.pathname === "/api/audit/") return Response.json({ next: null, previous: null, results: [] });
  return undefined;
}

describe("Client hub", () => {
  it("/clients/<id> shows the hub: header, Overview and (with servers.view) Platform", async () => {
    renderApp("/clients/c1", meWith("clients.view", "servers.view"), serve);
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
    const tabs = within(screen.getByRole("tablist", { name: "Client sections" }));
    expect(tabs.getByRole("tab", { name: "Overview" })).toBeVisible();
    expect(tabs.getByRole("tab", { name: "Platform" })).toBeVisible();
    expect(await screen.findAllByText("Not available yet")).not.toHaveLength(0);
  });

  it("the header says since when, and the tabs follow the board's order", async () => {
    renderApp("/clients/c1", meWith("clients.view", "servers.view", "features.manage"), serve);
    expect(await screen.findByText("since 2 Dec 2026")).toBeVisible();
    const tabs = within(screen.getByRole("tablist", { name: "Client sections" })).getAllByRole("tab").map((tab) => tab.textContent);
    expect(tabs).toEqual(["Overview", "Platform", "Features", "People & support"]);
  });

  it.each([["en", "since 2 Dec 2026"], ["ar", "من 2 ديسمبر 2026"]] as const)("in %s, the release, the dot and the date wrap as one piece", async (language, since) => {
    renderApp("/clients/c1", { ...meWith("clients.view"), language }, serve);
    const piece = (await screen.findByText(since)).parentElement!;
    expect(piece).toHaveTextContent(`v1.3.1·${since}`);
    expect(piece).toHaveClass("whitespace-nowrap");
    expect(within(within(piece).getByTitle("v1.3.1")).getByText("v1.3.1")).toHaveClass("truncate"); // the text itself is cut with its ellipsis; the whole of it on hover
  });

  it("Money is a tab of the hub, in the board's place after Features, for a finance reader only", async () => {
    renderApp("/clients/c1", meWith("clients.view", "servers.view", "features.manage", "finance.view"), serve);
    expect(await screen.findByRole("tab", { name: "Money" })).toBeVisible();
    const tabs = within(screen.getByRole("tablist", { name: "Client sections" })).getAllByRole("tab").map((tab) => tab.textContent);
    expect(tabs).toEqual(["Overview", "Platform", "Features", "Money", "People & support"]);
  });

  it("a tab the person cannot open is not shown, and its data is never asked for", async () => {
    const { fetch } = renderApp("/clients/c1?tab=platform", meWith("clients.view"), serve);
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
    expect(screen.queryByRole("tab", { name: "Platform" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Money" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/servers") || line.includes("/api/audit"))).toEqual([]);
  });

  it("without a clients permission: no access and no client data", async () => {
    const { fetch } = renderApp("/clients/c1", meWith("servers.view"), serve);
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/clients"))).toEqual([]);
  });

  it("the header has exactly Open platform and the next step: no Manage client button", async () => {
    renderApp("/clients/c1", SERVERS_ME, serveHeader([], [{ step: "brand", status: "warn" }]));
    expect(await screen.findByRole("link", { name: /Next step: Brand/ })).toBeVisible();
    expect(screen.getByRole("link", { name: "Open platform" })).toBeVisible();
    expect(screen.queryByText("Manage client")).toBeNull();
  });

  it("Platform holds the servers, the domain and data cards, then the pinned release and the client's deployments with Deploy", async () => {
    renderApp("/clients/c1?tab=platform", meWith("clients.view", "servers.view", "deploy.uat", "clients.manage"), serve);
    expect(await screen.findByText("Domain and deploy")).toBeVisible();
    expect(screen.getByText("Data and video")).toBeVisible();
    expect(within(screen.getByRole("region", { name: "Pinned release" })).getByText("v1.3.1")).toBeVisible();
    expect(within(screen.getByRole("region", { name: "Deployments" })).getByRole("button", { name: "Deploy" })).toBeVisible();
    const card = within(screen.getByText("Domain and deploy").closest("section")!);
    expect(card.getByRole("link", { name: "Deployments" })).toHaveAttribute("href", "/deployments");
  });

  it("Create server opens the real create dialog for this client, only with servers.manage", async () => {
    const user = userEvent.setup();
    renderApp("/clients/c1?tab=platform", meWith("clients.view", "servers.view", "servers.manage"), serve);
    await user.click(await screen.findByRole("button", { name: "Create server" }));
    expect(await screen.findByRole("heading", { name: "Create server for Client A" })).toBeVisible();
    expect(screen.queryByText("Client")).toBeNull();
  });

  it("without servers.manage there is no Create server button", async () => {
    renderApp("/clients/c1?tab=platform", meWith("clients.view", "servers.view"), serve);
    await screen.findByText("Domain and deploy");
    expect(screen.queryByRole("button", { name: "Create server" })).toBeNull();
  });

  it("the old ?tab=releases address opens Platform; without servers.view there is no Platform tab", async () => {
    renderApp("/clients/c1?tab=releases", meWith("clients.view", "servers.view"), serve);
    expect(await screen.findByText("Domain and deploy")).toBeVisible();
    expect(screen.getByRole("tab", { name: "Platform" })).toHaveAttribute("data-state", "active");
  });

  it("a deploy reader without servers.view finds the client's deployments on Platform, and no server is asked for", async () => {
    const { fetch } = renderApp("/clients/c1?tab=platform", meWith("clients.view", "deploy.uat"), serve);
    expect(await screen.findByRole("region", { name: "Deployments" })).toBeVisible();
    expect(screen.queryByText("Domain and deploy")).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/servers"))).toEqual([]);
  });

  it("an old link to the client's side sheet opens this page, on the tab it named", async () => {
    const { router } = renderApp("/clients?client=c1&tab=deployments", meWith("clients.view", "servers.view"), serve);
    expect(await screen.findByText("Domain and deploy")).toBeVisible();
    expect(router.state.location.pathname).toBe("/clients/c1");
  });

  it.each([["contacts", "people"], ["package", "features"], ["features-file", "features"], ["releases", "releases"]])(
    "an old ?tab=%s link to the sheet lands on the tab that holds it", async (old, now) => {
      const { router } = renderApp(`/clients?client=c1&tab=${old}`, meWith("clients.view", "servers.view", "features.manage"), serve);
      await screen.findByRole("heading", { name: "Client A", level: 1 });
      expect(router.state.location.search).toBe(`?tab=${now}`);
    });

  it("an archived client can be restored from the menu, and offers no Edit", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    renderApp("/clients/c1", meWith("clients.manage"), async (request, url) => {
      if (url.pathname === "/api/clients/c1/restore/" || url.pathname === "/api/clients/c1/archive/") { sent.push(url.pathname, await request.json()); return Response.json(CLIENT); }
      return url.pathname === "/api/clients/c1/" ? Response.json({ ...CLIENT, status: "archived" }) : serve(request, url);
    });
    await user.click(await screen.findByRole("button", { name: "More actions" }));
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
    await user.click(await screen.findByRole("menuitem", { name: "Restore client" }));
    await user.click(within(await screen.findByRole("alertdialog", { name: "Restore Client A?" })).getByRole("button", { name: "Restore client" }));
    await waitFor(() => expect(sent).toEqual(["/api/clients/c1/restore/", { version: 1 }]));
  });

  it("a reader without clients.manage gets no Edit and no archive menu", async () => {
    renderApp("/clients/c1", meWith("clients.view"), serve);
    expect(await screen.findByText("Support policy")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
    expect(screen.queryByRole("button", { name: "More actions" })).toBeNull();
  });

  it("in Arabic the support, contract, release and deployment parts are Arabic", async () => {
    renderApp("/clients/c1?tab=platform", { ...meWith("clients.manage", "deploy.uat"), language: "ar" }, serve);
    const pin = await screen.findByRole("region", { name: "الإصدار المثبّت" });
    expect(pin.textContent).toContain("تسجيل بس");
    await userEvent.setup().click(screen.getByRole("tab", { name: "نظرة عامة" }));
    const card = (await screen.findByRole("heading", { name: "الدعم والعقد" })).closest("section")!;
    expect((card.textContent ?? "").replace("client-a", "").match(/[A-Za-z']{2,}/g)).toBeNull();
  });

  it.each([["uat", "تجربة"], ["live", "لايف"]] as const)("in Arabic the stage and the server's environment are Arabic (%s)", async (stage, word) => {
    const answer = (request: Request, url: URL) => (url.pathname === "/api/clients/c1/" && request.method === "GET" ? Response.json({ ...CLIENT, stage }) : serve(request, url));
    renderApp("/clients/c1", { ...meWith("clients.view", "servers.view", "servers.manage"), language: "ar" }, answer);
    // the page's header and the Overview card
    await waitFor(() => expect(screen.getAllByText(word).length).toBeGreaterThanOrEqual(2));
    expect(document.body.textContent).not.toMatch(/\b(UAT|Live|Staging|Production)\b/);
    await userEvent.setup().click(screen.getByRole("tab", { name: "المنصة" }));
    expect(await screen.findByText("دومين الإنتاج")).toBeVisible();
    expect(screen.getByText("عنوان سيرفر التجربة")).toBeVisible();
    expect(screen.getAllByText(stage === "live" ? "إنتاج" : "تجربة").length).toBeGreaterThan(0);
    expect(document.body.textContent).not.toMatch(/\b(UAT|Live|Staging|Production)\b/);
  });

  it("the People tab lists the contacts; Add person only with clients.manage", async () => {
    renderApp("/clients/c1?tab=people", meWith("clients.view"), serve);
    expect(await screen.findByText("Pat Contact")).toBeVisible();
    expect(screen.queryByRole("button", { name: /Add person/ })).toBeNull();
  });

  it("Features and Deployments tabs follow their own permissions and ask for nothing otherwise", async () => {
    const { fetch } = renderApp("/clients/c1?tab=features", meWith("clients.view"), serve);
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
    expect(screen.queryByRole("tab", { name: "Features" })).toBeNull();
    expect(screen.queryByRole("tab", { name: "Deployments" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => /features|deployments/.test(line))).toEqual([]);
  });

  it("the tabs follow the board's order, each behind its own permission", async () => {
    renderApp("/clients/c1", meWith("clients.view", "servers.view", "features.manage", "clients.onboard", "finance.view", "audit.view"), serve);
    await screen.findByRole("tab", { name: "Platform" });
    const names = within(screen.getByRole("tablist", { name: "Client sections" })).getAllByRole("tab").map((tab) => tab.textContent?.replace(/\d+$/, "").trim());
    expect(names.slice(0, 3)).toEqual(["Overview", "Platform", "Features"]);
    expect(names.indexOf("Brand & look")).toBeGreaterThan(2);
    expect(names.indexOf("Money")).toBeGreaterThan(names.indexOf("Brand & look"));
    expect(names.indexOf("People & support")).toBeGreaterThan(names.indexOf("Money"));
    expect(names).not.toContain("Deployments");
    expect(names).not.toContain("Releases");
  });

  it("a features manager sees the Features tab", async () => {
    renderApp("/clients/c1", meWith("clients.view", "features.manage"), serve);
    expect(await screen.findByRole("tab", { name: "Features" })).toBeVisible();
  });

  it("clients.manage sees Add person on the People tab", async () => {
    renderApp("/clients/c1?tab=people", meWith("clients.view", "clients.manage"), serve);
    expect(await screen.findByRole("button", { name: /Add person/ })).toBeVisible();
  });

  it("Suspend is offered only with clients.suspend", async () => {
    renderApp("/clients/c1", meWith("clients.view"), serve);
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Suspend/ })).toBeNull();
  });

  it("clients.suspend sees Suspend in the header", async () => {
    renderApp("/clients/c1", meWith("clients.view", "clients.suspend"), serve);
    expect(await screen.findByRole("button", { name: /^Suspend/ })).toBeVisible();
  });
});

const row = (state: string, client_id: string | null = "c1") => ({ id: `s-${state}`, label: state, client_id, state });
function serveHeader(states: string[], checks: { step: string; status: string; optional?: boolean; number?: number | null }[] = [], onboardings: object[] = [{ id: "o1", client: { id: "c1", name: "Client A", slug: "client-a" } }]) {
  return (request: Request, url: URL) => {
    if (url.pathname === "/api/monitoring/fleet/") return Response.json({ results: [...states.map((state) => row(state)), row("down", "other")] });
    if (url.pathname === "/api/onboarding/") return Response.json({ results: onboardings });
    if (url.pathname === "/api/onboarding/o1/checks/") return Response.json({ results: checks.map((check) => ({ ...check, code: check.step })) });
    return serve(request, url);
  };
}
const SERVERS_ME = meWith("clients.view", "servers.view", "clients.onboard");

describe("Client hub header: health and next step", () => {
  it.each([
    [["ok", "ok"], "Healthy"],
    [["ok", "degraded"], "Warning"],
    [["ok", "degraded", "down"], "Down"],
    [["ok", "silent"], "Down"],
  ])("health of %j is %s (another client's servers do not count)", async (states, word) => {
    renderApp("/clients/c1", SERVERS_ME, serveHeader(states));
    expect(await screen.findByText(word)).toBeVisible();
  });

  it("no health chip without servers, with only maintenance, or without a server reader", async () => {
    for (const [me, states] of [[SERVERS_ME, []], [SERVERS_ME, ["maintenance", "unknown"]], [meWith("clients.view", "clients.onboard"), ["ok"]]] as const) {
      const { fetch } = renderApp("/clients/c1", me, serveHeader([...states]));
      expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
      await new Promise((resolve) => setTimeout(resolve, 50));
      expect(screen.queryByText(/^(Healthy|Warning|Down)$/)).toBeNull();
      if (me !== SERVERS_ME) expect(requestsOf(fetch).filter((line) => line.includes("monitoring"))).toEqual([]);
      cleanup();
    }
  });

  it("Next step names the first step that is not ok or off, and links to where it is done", async () => {
    renderApp("/clients/c1", SERVERS_ME, serveHeader([], [
      { step: "client", status: "ok" }, { step: "contract", status: "off" }, { step: "server_setup", status: "blocked" }, { step: "brand", status: "warn" },
    ]));
    const link = await screen.findByRole("link", { name: /Next step: Server setup/ });
    expect(link).toHaveAttribute("href", "/clients/c1?tab=platform");
  });

  it("a step the client may skip is never the next step, and is not counted", async () => {
    renderApp("/clients/c1", SERVERS_ME, serveHeader([], [
      { step: "client", status: "ok", optional: false }, { step: "video", status: "warn", optional: true }, { step: "brand", status: "warn", optional: false },
    ]));
    expect(await screen.findByRole("link", { name: /Next step: Brand/ })).toBeVisible();
    expect(await screen.findByText("Step 2 of 2 · Brand")).toBeVisible();
    cleanup();
    renderApp("/clients/c1", SERVERS_ME, serveHeader([], [{ step: "client", status: "ok" }, { step: "video", status: "warn", optional: true }]));
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
    await waitFor(() => expect(screen.queryByRole("link", { name: /Next step/ })).toBeNull());
  });

  it("says the step's number and the total as the API counts them", async () => {
    renderApp("/clients/c1", SERVERS_ME, serveHeader([], [
      { step: "client", status: "ok", optional: false, number: 1 }, { step: "video", status: "warn", optional: true, number: null }, { step: "brand", status: "warn", optional: false, number: 11 },
    ], [{ id: "o1", client: { id: "c1", name: "Client A", slug: "client-a" }, steps_total: 12 }]));
    expect(await screen.findByText("Step 11 of 12 · Brand")).toBeVisible();
    expect(screen.getByRole("progressbar", { name: "Step 11 of 12 · Brand" })).toHaveAttribute("aria-valuemax", "12");
  });

  it("Next step is hidden when every step is ok, without an onboarding row, and without onboarding access", async () => {
    for (const [me, handler] of [
      [SERVERS_ME, serveHeader([], [{ step: "client", status: "ok" }, { step: "brand", status: "off" }])],
      [SERVERS_ME, serveHeader([], [{ step: "brand", status: "warn" }], [])],
      [meWith("clients.view"), serveHeader([], [{ step: "brand", status: "warn" }])],
    ] as const) {
      renderApp("/clients/c1", me, handler);
      expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
      await new Promise((resolve) => setTimeout(resolve, 50));
      expect(screen.queryByRole("link", { name: /Next step/ })).toBeNull();
      cleanup();
    }
  });
});

it("says the client's stage in Arabic, in the header and on Overview", async () => {
  renderApp("/clients/c1", { ...meWith("clients.view"), language: "ar" }, (request, url) => url.pathname === "/api/clients/c1/" ? Response.json({ ...CLIENT, stage: "live" }) : serve(request, url));
  expect((await screen.findAllByText("لايف")).length).toBe(2);
  expect(screen.queryByText("Live")).toBeNull();
});

describe("hub activity text", () => {
  it("English shows the catalog label; Arabic the Egyptian sentence by key; unknown falls back", () => {
    const event = { action: "clients.created", action_label: "A client was created" };
    expect(activityText(event, "en")).toBe("A client was created");
    expect(activityText(event, "ar")).toBe("عميل اتعمل");
    expect(activityText({ action: "x.unknown_event" }, "ar")).toBe("x.unknown_event");
    expect(activityText({ action: "x.unknown_event", action_label: "Words" }, "ar")).toBe("Words");
  });
  it("a deployment event is Egyptian Arabic by key, never the English label", () => {
    expect(activityText({ action: "deployment.verified", action_label: "Deployment verified against the reported version" }, "ar")).toBe("deploy اتأكّد على الإصدار اللي السيرفر بلّغ بيه");
  });
  it("a client edit names what changed (field names only, known ones, never a value)", () => {
    const event = { action: "clients.updated", action_label: "Client edited", details: { fields: ["domain", "notes", "unknown_field", 5], support_whatsapp: "set" } };
    expect(activityText(event, "en")).toBe("Client edited: Domain, Notes");
    expect(activityText(event, "ar")).toBe("عميل اتعدّل: الدومين، الملاحظات");
    expect(activityText({ ...event, details: null }, "ar")).toBe("عميل اتعدّل");
    expect(activityText({ ...event, details: { fields: "domain" } }, "en")).toBe("Client edited");
    expect(activityText({ action: "clients.created", action_label: "x", details: { fields: ["domain"] } }, "en")).toBe("x");
  });
});
