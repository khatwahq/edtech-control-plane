import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { apiError, meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { Alert, AlertDetail } from "./alertsApi";

const DOWN: Alert = {
  id: "a1", kind: "health.down", severity: "critical", subject_type: "server", subject_id: "s1",
  text: "Server example-1 is down", link: "", state: "open", opened_at: "2026-12-05T10:00:00Z", last_seen_at: "2026-12-05T10:05:00Z",
  times_seen: 3, resolved_at: null, acknowledged_by: null, acknowledged_by_name: null, acknowledged_at: null, version: 1,
  delivery_failed: false,
};
const TLS: Alert = {
  ...DOWN, id: "a2", kind: "tls.expiring", severity: "warning", text: "Certificate of example-2 expires in 10 days",
  delivery_failed: true,
};
const DETAIL: AlertDetail = {
  ...DOWN,
  delivery: {
    email: { pending: 0, sent: 2, failed: 0, cancelled: 1 },
    telegram: { pending: 1, sent: 0, failed: 0, cancelled: 0 },
  },
};

function serve(overrides: (request: Request, url: URL) => Response | undefined | Promise<Response | undefined> = () => undefined) {
  return async (request: Request, url: URL) => {
    const answer = await overrides(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/alerts/" && request.method === "GET") return Response.json(page([DOWN, TLS]));
    if (url.pathname === "/api/alerts/a1/") return Response.json(DETAIL);
    if (url.pathname === "/api/alerts/a2/") return Response.json({ ...TLS, delivery: {} });
    return undefined;
  };
}

describe("Alerts page", () => {
  it("opens for a finance reader without an alerts permission, as the API does for an alert audience", async () => {
    renderApp("/alerts", meWith("finance.view"), serve());
    expect(await screen.findByRole("heading", { name: "Alerts", level: 1 })).toBeVisible();
    expect(screen.getByRole("link", { name: /^Inbox/ })).toBeInTheDocument();
  });

  it("is closed without an alerts permission, even on a direct URL", async () => {
    const { fetch } = renderApp("/alerts", meWith("servers.view"), serve());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(screen.queryByRole("link", { name: /^Inbox/ })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/alerts"))).toEqual([]);
  });

  it("shows warning in amber and critical in red, clearly distinct, under the page header", async () => {
    renderApp("/alerts", meWith("alerts.view"), serve());
    const down = await screen.findByRole("row", { name: /Server example-1 is down/ });
    const tls = screen.getByRole("row", { name: /Certificate of example-2/ });
    const [critical] = within(down).getAllByText("Critical");
    const [warning] = within(tls).getAllByText("Warning");
    expect(critical).toHaveClass("bg-bad-tint", "text-bad");
    expect(warning).toHaveClass("bg-warn-tint", "text-warn-text");
    // the second page of the Inbox: its title and its tabs, this one current, and the same entry current in the sidebar
    expect(screen.getByRole("heading", { name: "Alerts", level: 1 })).toBeVisible();
    const tabs = within(screen.getByRole("navigation", { name: "Inbox" }));
    expect(tabs.getByRole("link", { name: "Messages" })).toHaveAttribute("href", "/inbox");
    expect(tabs.getByRole("link", { name: "Alerts" })).toHaveAttribute("aria-current", "page");
    expect(within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name: /^Inbox/ })).toHaveAttribute("aria-current", "page");
  });

  it("lists the active alerts with their severity and flags an undelivered message", async () => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-20T10:00:00Z") }); // a row shows a year only when it is another one
    onTestFinished(() => { vi.useRealTimers(); });
    const { fetch } = renderApp("/alerts", meWith("alerts.view"), serve());
    const down = await screen.findByRole("row", { name: /Server example-1 is down/ });
    expect(down).toHaveTextContent("Critical");
    expect(down).toHaveTextContent("Not acknowledged");
    expect(within(down).getAllByText("5 Dec").length).toBeGreaterThan(0); // never "12/5/2026"; the exact Cairo time on hover
    expect(within(down).getByTitle("5 Dec 2026, 12:00")).toBeInTheDocument();
    const tls = screen.getByRole("row", { name: /Certificate of example-2/ });
    expect(tls).toHaveTextContent("Warning");
    expect(tls).toHaveTextContent("A message was not delivered");
    expect(down).not.toHaveTextContent("not delivered");
    expect(screen.getByRole("link", { name: /^Inbox/ })).toBeInTheDocument();
    expect(requestsOf(fetch)).toContain("GET /api/alerts/?state=active");
  });

  it("filters by state in the URL and the request", async () => {
    const user = userEvent.setup();
    const { router, fetch } = renderApp("/alerts", meWith("alerts.view"), serve());
    await screen.findByRole("row", { name: /Server example-1 is down/ });
    await user.click(screen.getByRole("radio", { name: "Resolved" }));
    await waitFor(() => expect(router.state.location.search).toBe("?state=resolved"));
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/alerts/?state=resolved"));
  });

  it("shows each channel's messages, and a viewer gets no acknowledge button", async () => {
    const user = userEvent.setup();
    renderApp("/alerts", meWith("alerts.view"), serve());
    await user.click(await screen.findByRole("button", { name: "Server example-1 is down" }));
    const panel = within(await screen.findByRole("dialog", { name: "Server example-1 is down" }));
    const messages = within(panel.getByRole("list", { name: "Messages" }));
    expect(messages.getByText(/Email:/).closest("li")).toHaveTextContent("2 sent, 1 cancelled");
    expect(messages.getByText(/Telegram:/).closest("li")).toHaveTextContent("1 waiting or being retried");
    expect(panel.queryByRole("button", { name: "Acknowledge" })).toBeNull();
  });

  it("acknowledges on the version seen; a stale answer shows the alert as it is now", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    renderApp("/alerts", meWith("alerts.ack"), serve(async (request, url) => {
      if (url.pathname === "/api/alerts/a1/acknowledge/") {
        sent.push(await request.json());
        return sent.length === 1
          ? apiError(409, "stale_version", { version: 2, current: { ...DOWN, version: 2, times_seen: 9 } })
          : Response.json({ ...DOWN, version: 3, state: "acknowledged" });
      }
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: "Server example-1 is down" }));
    const panel = within(await screen.findByRole("dialog", { name: "Server example-1 is down" }));
    await user.click(panel.getByRole("button", { name: "Acknowledge" }));
    const confirm = within(await screen.findByRole("alertdialog", { name: "Acknowledge this alert?" }));
    expect(confirm.getByText(/It silences nothing/)).toBeVisible();
    await user.click(confirm.getByRole("button", { name: "Acknowledge" }));
    expect(await confirm.findByRole("alert")).toHaveTextContent("This alert changed just now");
    expect(await panel.findByText("9")).toBeInTheDocument(); // the current state, from the 409, no second read
    await user.click(confirm.getByRole("button", { name: "Acknowledge" }));
    await waitFor(() => expect(sent).toEqual([{ version: 1 }, { version: 2 }]));
  });

  it.each([
    ["a colleague acknowledged it first", apiError(409, "stale_version", { version: 2, current: { ...DOWN, version: 2, state: "acknowledged" } }), "Someone else acknowledged it already."],
    ["it closed by itself", apiError(409, "alert_resolved"), "This alert has closed already."],
  ])("says so and closes the question when %s", async (_what, answer, words) => {
    const user = userEvent.setup();
    const said = vi.spyOn(toast, "info");
    const { fetch } = renderApp("/alerts", meWith("alerts.ack"), serve((_request, url) => (url.pathname.endsWith("/acknowledge/") ? answer : undefined)));
    const row = within(await screen.findByRole("row", { name: /example-1 is down/ }));
    const before = requestsOf(fetch).filter((line) => line.startsWith("GET /api/alerts/")).length;
    await user.click(row.getByRole("button", { name: "Acknowledge" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Acknowledge" }));
    await waitFor(() => expect(said).toHaveBeenCalledWith(words));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    await waitFor(() => expect(requestsOf(fetch).filter((line) => line.startsWith("GET /api/alerts/")).length).toBeGreaterThan(before));
  });

  it("an alert that is gone, or not this person's, is said so without a retry that cannot work", async () => {
    renderApp("/alerts?alert=gone", meWith("alerts.view"), serve((_request, url) => (url.pathname === "/api/alerts/gone/" ? apiError(404, "not_found") : undefined)));
    const panel = within(await screen.findByRole("dialog"));
    expect(await panel.findByText(/not here any more, or it is not for your role/)).toBeVisible();
    expect(panel.queryByRole("button", { name: "Try again" })).toBeNull();
  });

  it.each([[["alerts.ack"], false], [["alerts.ack", "servers.view"], true]] as const)("with %j, Fix to a server's page is offered: %s", async (keys, offered) => {
    renderApp("/alerts", meWith(...keys), serve((_request, url) => (url.pathname === "/api/alerts/" ? Response.json(page([{ ...DOWN, link: "/fleet/servers/s1/status" }])) : undefined)));
    await screen.findByRole("row", { name: /example-1 is down/ });
    expect(screen.queryByRole("link", { name: "Fix" }) !== null).toBe(offered);
    expect(screen.queryByRole("button", { name: "Acknowledge" }) !== null).toBe(!offered);
  });

  it("a conflict alert links to its Resolve conflict screen; a link that is not a panel path is not shown", async () => {
    const user = userEvent.setup();
    const conflict = { ...DETAIL, kind: "finance.report_conflict", text: "Two reports claim one version", link: "/finance/conflicts/r1" };
    const { router } = renderApp("/alerts", meWith("alerts.view", "finance.view"), serve((_request, url) => {
      if (url.pathname === "/api/alerts/a1/") return Response.json(conflict);
      if (url.pathname === "/api/alerts/a2/") return Response.json({ ...TLS, link: "//elsewhere.example/x", delivery: {} });
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: "Server example-1 is down" }));
    const panel = within(await screen.findByRole("dialog", { name: "Two reports claim one version" }));
    const link = panel.getByRole("link", { name: "Resolve conflict" });
    expect(link).toHaveAttribute("href", "/finance/conflicts/r1");
    await user.click(link);
    await waitFor(() => expect(router.state.location.pathname).toBe("/finance/conflicts/r1"));
  });

  it("never follows an alert link that is not a path of this panel", async () => {
    const user = userEvent.setup();
    renderApp("/alerts", meWith("alerts.view"), serve((_request, url) =>
      url.pathname === "/api/alerts/a2/" ? Response.json({ ...TLS, link: "//elsewhere.example/x", delivery: {} }) : undefined));
    await user.click(await screen.findByRole("button", { name: TLS.text }));
    const panel = within(await screen.findByRole("dialog", { name: TLS.text }));
    expect(panel.queryByRole("link")).toBeNull();
  });

  it("offers no way to open, resolve, delete or export an alert", async () => {
    const user = userEvent.setup();
    renderApp("/alerts", meWith("alerts.ack"), serve());
    await user.click(await screen.findByRole("button", { name: "Server example-1 is down" }));
    await screen.findByRole("dialog", { name: "Server example-1 is down" });
    for (const name of [/resolve/i, /delete/i, /export/i, /download/i, /new alert/i]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
  });

  it("fixes where the alert is handled, and acknowledges from the row what has no such place", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    const conflict = { ...TLS, kind: "finance.report_conflict", text: "Two reports claim one version", link: "/finance/conflicts/r1" };
    renderApp("/alerts", meWith("alerts.ack", "finance.view"), serve(async (request, url) => {
      if (url.pathname === "/api/alerts/") return Response.json(page([DOWN, conflict, { ...DOWN, id: "a3", text: "Seen already", state: "acknowledged" }]));
      if (url.pathname === "/api/alerts/a1/acknowledge/") { sent.push(await request.json()); return Response.json({ ...DOWN, version: 2, state: "acknowledged" }); }
      return undefined;
    }));
    const row = (name: RegExp) => within(screen.getByRole("row", { name }));
    await screen.findByRole("row", { name: /Two reports/ });
    expect(row(/Two reports/).getByRole("link", { name: "Fix" })).toHaveAttribute("href", "/finance/conflicts/r1");
    expect(row(/Two reports/).queryByRole("button", { name: "Acknowledge" })).toBeNull();
    expect(row(/Seen already/).queryByRole("button", { name: "Acknowledge" })).toBeNull();
    await user.click(row(/example-1 is down/).getByRole("button", { name: "Acknowledge" }));
    expect(screen.queryByRole("dialog")).toBeNull(); // the row's own button does not open the alert
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Acknowledge" }));
    await waitFor(() => expect(sent).toEqual([{ version: 1 }]));
  });

  it("says it all in Arabic: the kind's title, whose it is under it, and the server's own sentence only inside", async () => {
    const user = userEvent.setup();
    const named = { ...DOWN, subject_name: "example-1", state: "acknowledged" as const, acknowledged_at: "2026-12-05T11:00:00Z", acknowledged_by_name: "Sample Person" };
    renderApp("/alerts", { ...meWith("alerts.view"), language: "ar" as const }, serve((_request, url) => {
      if (url.pathname === "/api/alerts/") return Response.json(page([named]));
      return url.pathname === "/api/alerts/a1/" ? Response.json({ ...DETAIL, ...named }) : undefined;
    }));
    const open = await screen.findByRole("button", { name: "السيرفر واقع" });
    const row = open.closest('[role="row"]') as HTMLElement;
    expect(within(row).getByText("example-1")).toBeVisible();
    expect(row).not.toHaveTextContent("is down");
    await user.click(open);
    const panel = within(await screen.findByRole("dialog", { name: "السيرفر واقع" }));
    expect(panel.getByText("Server example-1 is down")).toHaveAttribute("dir", "ltr");
    expect(panel.getByText("Sample Person")).toBeVisible();
    expect(panel.getByRole("list", { name: "الرسايل" })).toHaveTextContent(/2\W* اتبعتت، \W*1\W* اتلغت/);
  });
});
