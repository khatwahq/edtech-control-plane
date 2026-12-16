import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import campusUrl from "@/assets/page-header/campus.png";

import type { Me } from "@/lib/api/api";
import { chooseDay } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { dayBoundary, detailEntries } from "./details";

const reader: Me = {
  id: "u1", email: "ann@example.test", name: "Ann", permissions: { "audit.view": "all" },
  step_up: { grace_seconds: 0, grace_until: null, always_ask: [] },
};
const ownReader: Me = { ...reader, permissions: { "audit.view": "own" } };

const event = {
  seq: 7,
  created_at: "2026-12-03T10:15:30.000000Z",
  actor_id: "11111111-1111-4111-8111-111111111111",
  actor_label: "lee@example.test",
  action: "roles.updated",
  target_type: "role",
  target_id: "22222222-2222-4222-8222-222222222222",
  outcome: "refused",
  request_id: "abc123def456",
  ip: "203.0.113.9",
  details: { refusal: "escalation", permissions_after: ["users.view:all", "roles.manage:all"] },
  hash: "f".repeat(64),
};

function auditServer(page: unknown = { next: null, previous: null, results: [event] }) {
  return (_request: Request, url: URL) => (url.pathname === "/api/audit/" ? Response.json(page) : undefined);
}

function auditRequests(fetch: ReturnType<typeof vi.fn>): URL[] {
  return fetch.mock.calls.map(([request]) => new URL((request as Request).url)).filter((url) => url.pathname === "/api/audit/");
}

describe("Audit page", () => {
  it("is hidden from the nav and refused without audit.view, and never calls the API", async () => {
    const { fetch } = renderApp("/audit", { ...reader, permissions: { "users.view": "all" } }, auditServer());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Audit log" })).toBeNull();
    expect(auditRequests(fetch)).toHaveLength(0);
  });

  it("lists events newest first from the server, with time, actor, action, target, outcome and request id", async () => {
    renderApp("/audit", reader, auditServer());
    const table = await screen.findByRole("list", { name: "Audit events" });
    const row = within(table).getAllByRole("listitem")[0]!;
    expect(within(row).getByText("lee@example.test")).toBeInTheDocument();
    expect(within(row).getByText("roles.updated")).toBeInTheDocument();
    expect(within(row).getByText("Refused")).toBeInTheDocument();
    expect(within(row).getByText("abc123def456")).toBeInTheDocument();
    expect(within(row).getByText("users.view:all, roles.manage:all")).toBeInTheDocument();
    expect(row.querySelector("time")).toHaveAttribute("title", "2026-12-03 10:15:30 UTC");
    expect(row.querySelector("time")).toHaveTextContent(/^3 Dec 2026, 12:15$/); // Cairo time
    expect(within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name: "Audit log" })).toHaveAttribute("href", "/audit");
    expect(screen.getByText(/verified on the host/)).toBeInTheDocument();
  });

  it("tells an own-scope reader they see only their own events", async () => {
    renderApp("/audit", ownReader, auditServer());
    expect(await screen.findByText(/only the events you did yourself/)).toBeVisible();
  });

  it("keeps the filters in the URL and sends them to the server", async () => {
    const { router, fetch } = renderApp("/audit?outcome=refused&action=roles.updated", reader, auditServer());
    await screen.findByRole("list", { name: "Audit events" });
    expect(auditRequests(fetch).at(-1)!.searchParams.get("outcome")).toBe("refused");
    expect(auditRequests(fetch).at(-1)!.searchParams.get("action")).toBe("roles.updated");

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Filter, 2 active" }));
    const drawer = within(await screen.findByRole("dialog", { name: "Filter" }));
    await user.click(drawer.getByRole("button", { name: "Target" }));
    await user.click(drawer.getByRole("button", { name: "Dates" }));
    await user.type(drawer.getByLabelText("Target type"), "role");
    await user.click(drawer.getByLabelText("Date range"));
    await chooseDay(user, "2026-12-01");
    await user.click(drawer.getByRole("button", { name: "Apply Filters" }));
    await waitFor(() => expect(router.state.location.search).toContain("target_type=role"));
    expect(router.state.location.search).toContain("from=2026-12-01");
    await waitFor(() => expect(auditRequests(fetch).at(-1)!.searchParams.get("since")).toBe(dayBoundary("2026-12-01", false)));

    // the new filters refetch the page: wait for the rows to come back before using one
    await user.click(await screen.findByRole("button", { name: "lee@example.test" }));
    await waitFor(() => expect(router.state.location.search).toContain(`actor=${event.actor_id}`));
  });

  it("pages with the server's cursors", async () => {
    const page = { next: "http://evil.example/api/audit/?cursor=older1", previous: null, results: [event] };
    const { router, fetch } = renderApp("/audit", reader, auditServer(page));
    const user = userEvent.setup();
    expect(await screen.findByRole("button", { name: "Newer events" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Older events" }));
    await waitFor(() => expect(router.state.location.search).toBe("?cursor=older1"));
    await waitFor(() => expect(auditRequests(fetch).at(-1)!.searchParams.get("cursor")).toBe("older1"));
    expect(auditRequests(fetch).every((url) => url.origin === window.location.origin)).toBe(true);
  });

  it("renders hostile values as text: no markup, no script, no raw JSON", async () => {
    const hostile = {
      ...event,
      actor_id: null,
      actor_label: "<img src=x onerror=alert(1)>",
      action: "<script>alert(2)</script>",
      details: {
        "<b>key</b>": "<img src=x onerror=alert(3)>",
        nested: { secret: "do-not-dump" },
        list: [{ a: 1 }],
        "javascript:alert(4)": "javascript:alert(5)",
      },
    };
    const { container } = (() => {
      renderApp("/audit", reader, auditServer({ next: null, previous: null, results: [hostile] }));
      return { container: document.body };
    })();
    expect(await screen.findByText("<img src=x onerror=alert(1)>")).toBeInTheDocument();
    expect(screen.getByText("<script>alert(2)</script>")).toBeInTheDocument();
    expect(screen.getByText("<b>key</b>:")).toBeInTheDocument();
    // The one image on the page is the banner's own picture: nothing from the event becomes an element.
    const images = [...container.querySelectorAll("main img")];
    expect(images.map((image) => image.getAttribute("src"))).toEqual([campusUrl]);
    expect(images[0]!.getAttributeNames().filter((name) => name.startsWith("on"))).toEqual([]);
    expect(container.querySelector("main script, main b, main a[href^='javascript']")).toBeNull();
    expect(container.textContent).not.toContain("do-not-dump");
    expect(screen.getAllByText("(not shown)")).toHaveLength(2);
  });

  it("shows rows defensively when fields are missing or of the wrong type", async () => {
    renderApp("/audit", reader, auditServer({ next: null, previous: null, results: [{ seq: 1 }, null, { seq: 3, details: "text", outcome: 5 }] }));
    const table = await screen.findByRole("list", { name: "Audit events" });
    expect(within(table).getAllByRole("listitem")).toHaveLength(3); // every event shown, the malformed ones included
  });

  it("has no write, export or delete control", async () => {
    const { fetch } = renderApp("/audit", reader, auditServer());
    await screen.findByRole("list", { name: "Audit events" });
    const labels = screen.getAllByRole("button").map((button) => button.textContent ?? "");
    expect(labels.filter((label) => /delete|remove|edit|export|download|csv|save/i.test(label))).toEqual([]);
    expect(fetch.mock.calls.every(([request]) => (request as Request).method === "GET")).toBe(true);
  });

  it("has empty and error states", async () => {
    renderApp("/audit", reader, auditServer({ next: null, previous: null, results: [] }));
    expect(await screen.findByText("No events yet")).toBeVisible();
  });

  it("shows the server's filter errors and a retry on other failures", async () => {
    renderApp("/audit?action=nope", reader, () =>
      Response.json({ code: "invalid", message: "Invalid.", fields: { action: ["Unknown action."] } }, { status: 400 }));
    expect(await screen.findByRole("alert")).toHaveTextContent("action: Unknown action.");
  });

  it("offers a retry when the server fails", async () => {
    renderApp("/audit", reader, () => new Response("boom", { status: 500 }));
    expect(await screen.findByText("Could not load the audit log")).toBeVisible();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("audit details", () => {
  it("shows scalars and lists of scalars, hides structures and non-objects", () => {
    expect(detailEntries({ a: "x", b: 2, c: true, d: null, e: ["p", 1], f: [], g: { h: 1 } })).toEqual([
      ["a", "x"], ["b", "2"], ["c", "true"], ["d", "none"], ["e", "p, 1"], ["f", "none"], ["g", "(not shown)"],
    ]);
    expect(detailEntries(null)).toEqual([]);
    expect(detailEntries(["a"])).toEqual([]);
    expect(detailEntries("text")).toEqual([]);
    expect(detailEntries({ long: "x".repeat(500) })[0]![1]).toHaveLength(201);
  });

  it("turns a day into the start or end of that local day, and ignores anything else", () => {
    expect(new Date(dayBoundary("2026-12-01", false)).getHours()).toBe(0);
    expect(new Date(dayBoundary("2026-12-01", true)).getMinutes()).toBe(59);
    expect(dayBoundary("2026-12-01T00:00", false)).toBe("");
    expect(dayBoundary("", true)).toBe("");
  });
});
