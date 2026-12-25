import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { BOARD_AR } from "@/i18n/designBoards";
import { apiError, meWith, page, requestsOf } from "@/test/api";
import { readFrontendFile } from "@/test/files";
import { renderApp } from "@/test/renderApp";

import type { InboxItem } from "./inboxApi";

const BASE: InboxItem = {
  id: "i1", source: "alert", category: "money", kind: "finance.invoice_overdue", severity: "critical", state: "unread", revision: 2,
  read_at: null, done_at: null, raised_at: "2026-12-05T10:00:00Z", cleared_at: null, acknowledged_at: null,
  text: "Invoice INV-0021 of Bluebird is overdue.", link: "", subject_type: "client", subject_id: "c1", subject_name: "Bluebird",
  client: { id: "c1", name: "Bluebird" }, server: null, vendor: null, period: "2026-11",
  invoice: { id: "v1", number: "INV-0021", status: "issued", line_kinds: ["commission"], due_on: "2026-11-22", days_late: 13, currency: "EGP", exponent: 2, total_minor: 185000, commission: "shown" },
};
const DOWN: InboxItem = {
  ...BASE, id: "i2", category: "needs_action", kind: "health.down", revision: 1, text: "Server example-1 is down: 3 checks in a row.",
  subject_type: "server", subject_id: "s1", subject_name: "example-1", client: null, server: { id: "s1", name: "example-1" }, invoice: null, period: null,
};
const COUNTS = { unread: 2, tabs: { all: { total: 7, unread: 2 }, needs_action: { total: 1, unread: 1 }, money: { total: 1, unread: 1 }, platform: { total: 5, unread: 0 } } };
const EVERYONE = meWith("alerts.view", "finance.view", "clients.view", "servers.view");

type Handler = (request: Request, url: URL) => Response | undefined | Promise<Response | undefined>;
function serve(override: Handler = () => undefined): Handler {
  return async (request, url) => {
    const answer = await override(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/inbox/count/") return Response.json(COUNTS);
    if (url.pathname === "/api/inbox/" && request.method === "GET") return Response.json(page([BASE, DOWN]));
    if (request.method === "POST" && url.pathname.startsWith("/api/inbox/")) return Response.json({ ...BASE, state: "read" });
    return undefined;
  };
}
/** Every body sent to `path`, in order. */
function recorder(path: string) {
  const bodies: unknown[] = [];
  return { bodies, note: async (request: Request, url: URL) => { if (url.pathname === path && request.method === "POST") bodies.push(await request.clone().json()); return undefined; } };
}

describe("Inbox page", () => {
  it("lists my messages, shows the first beside them and marks nothing by itself", async () => {
    const { fetch } = renderApp("/inbox", EVERYONE, serve());
    const list = await screen.findByRole("list", { name: "Messages" });
    expect(within(list).getAllByRole("button")).toHaveLength(2);
    const detail = screen.getByRole("article", { name: "Invoice INV-0021 is overdue" });
    expect(within(detail).getByText("Support share · Nov")).toBeInTheDocument();
    expect(within(detail).getByText("EGP 1,850")).toBeInTheDocument();
    expect(within(detail).getByText("13 days")).toBeInTheDocument();
    expect(within(detail).getByRole("button", { name: "Send reminder on WhatsApp" })).toBeDisabled();
    expect(within(detail).getByRole("link", { name: "Open client" })).toHaveAttribute("href", "/clients/c1");
    expect(await screen.findByText("7")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Inbox, 2" })).toHaveAttribute("aria-current", "page");
    expect(requestsOf(fetch).filter((line) => line.startsWith("POST"))).toEqual([]);
  });

  it("marks a message read when it is opened, at the revision shown, and gives the server's own words", async () => {
    const read = recorder("/api/inbox/i2/read/");
    renderApp("/inbox", EVERYONE, serve(read.note));
    await userEvent.setup().click(await screen.findByRole("button", { name: /Server is down/ }));
    const detail = await screen.findByRole("article", { name: "Server is down" });
    expect(within(detail).getByText(DOWN.text)).toBeInTheDocument();
    expect(within(detail).getByRole("link", { name: "Open server" })).toHaveAttribute("href", "/servers/s1");
    await waitFor(() => expect(read.bodies).toEqual([{ revision: 1 }]));
  });

  it("marks all as read: only the unread ones the list showed, each with its revision", async () => {
    const all = recorder("/api/inbox/read-all/");
    renderApp("/inbox", EVERYONE, serve(async (request, url) => {
      await all.note(request, url);
      return url.pathname === "/api/inbox/" ? Response.json(page([BASE, { ...DOWN, state: "read" }])) : undefined;
    }));
    await screen.findByRole("list", { name: "Messages" });
    await userEvent.setup().click(screen.getByRole("button", { name: "Mark all as read" }));
    await waitFor(() => expect(all.bodies).toEqual([{ items: [{ id: "i1", revision: 2 }] }]));
  });

  it("puts a message away and can bring it back", async () => {
    const done = recorder("/api/inbox/i1/done/");
    const back = recorder("/api/inbox/i1/restore/");
    const success = vi.spyOn(toast, "success");
    renderApp("/inbox", EVERYONE, serve(async (request, url) => { await done.note(request, url); return back.note(request, url); }));
    await userEvent.setup().click(await screen.findByRole("button", { name: "Mark as done" }));
    await waitFor(() => expect(success).toHaveBeenCalled());
    expect(done.bodies).toEqual([{ revision: 2 }]);
    const { action } = success.mock.calls[0]![1] as unknown as { action: { onClick: () => void } };
    action.onClick();
    await waitFor(() => expect(back.bodies).toEqual([{ revision: 2 }]));
  });

  it("says so when the alert got worse meanwhile, and reads the list again", async () => {
    const info = vi.spyOn(toast, "info");
    const { fetch } = renderApp("/inbox", EVERYONE, serve((_request, url) => url.pathname === "/api/inbox/i1/done/" ? apiError(409, "stale_version") : undefined));
    await userEvent.setup().click(await screen.findByRole("button", { name: "Mark as done" }));
    await waitFor(() => expect(info).toHaveBeenCalledWith("This alert changed just now. Have another look at it."));
    await waitFor(() => expect(requestsOf(fetch).filter((line) => line === "GET /api/inbox/").length).toBeGreaterThan(1));
  });

  it("filters by kind of message", async () => {
    const { fetch, router } = renderApp("/inbox?item=i1", EVERYONE, serve());
    await userEvent.setup().click(await screen.findByRole("radio", { name: "Money" }));
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/inbox/?category=money"));
    await waitFor(() => expect(router.state.location.search).toBe("?category=money"));
  });

  it("offers only what this person may open, and hides an amount that would show a client's sales", async () => {
    renderApp("/inbox", meWith("finance.view"), serve((_request, url) => url.pathname === "/api/inbox/"
      ? Response.json(page([{ ...BASE, invoice: { ...BASE.invoice!, total_minor: null, commission: "hidden" } }])) : undefined));
    const detail = await screen.findByRole("article");
    expect(within(detail).getByText("Hidden for your role")).toBeInTheDocument();
    expect(within(detail).queryByRole("link", { name: "Open client" })).toBeNull();
  });

  it("never follows a link that leaves the panel, and shows the server's sentence for a kind it does not know", async () => {
    renderApp("/inbox", EVERYONE, serve((_request, url) => url.pathname === "/api/inbox/"
      ? Response.json(page([{ ...DOWN, kind: "new.kind", link: "//evil.example" }])) : undefined));
    const detail = await screen.findByRole("article", { name: DOWN.text });
    expect(within(detail).queryByRole("link", { name: "Open where it is handled" })).toBeNull();
  });

  it("says when there is nothing, when the list fails, and when the message has gone", async () => {
    const { router } = renderApp("/inbox", EVERYONE, serve((_request, url) => url.pathname === "/api/inbox/"
      ? url.search === "" ? Response.json(page([])) : apiError(500, "server_error") : undefined));
    expect(await screen.findByRole("heading", { name: "Nothing needs you here" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Mark all as read" })).toBeDisabled();
    await router.navigate("/inbox?category=money");
    expect(await screen.findByRole("alert")).toHaveTextContent("We could not load your inbox");
  });

  it("goes back to the first page when the asked one does not exist any more", async () => {
    const { router } = renderApp("/inbox?page=9", EVERYONE, serve((_request, url) => url.search === "?page=9" ? apiError(404, "not_found") : undefined));
    expect(await screen.findByRole("list", { name: "Messages" })).toBeInTheDocument();
    expect(router.state.location.search).toBe("");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("explains a shared link to a message that is not in the list", async () => {
    renderApp("/inbox?item=gone", EVERYONE, serve());
    expect(await screen.findByText(/This message is not in this list any more/)).toBeInTheDocument();
  });

  it("is closed without a permission that shows alerts, and asks for no count", async () => {
    const { fetch } = renderApp("/inbox", meWith("servers.view"), serve());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/inbox"))).toEqual([]);
  });

  it("has Arabic for every sentence it writes", () => {
    const source = readFrontendFile("src/features/inbox/InboxPage.tsx") + readFrontendFile("src/features/inbox/InboxTop.tsx");
    const words = [...source.matchAll(/tx\("([^"]+)"\)/g)].map((match) => match[1]!);
    expect(words.length).toBeGreaterThan(15);
    expect([...words, "Messages", "Alerts", "Needs action", "Money", "Platform", "Client", "Server", "Vendor", "For", "Amount", "Month", "Late", "Due", "Open server", "Open client", "Open where it is handled",
      "Base fee", "Support share", "Adjustment", "Service charge", "Credit for reversed orders"].filter((word) => !BOARD_AR[word])).toEqual([]);
  });
});
