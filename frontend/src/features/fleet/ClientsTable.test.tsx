import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { Client } from "./fleetApi";

function client(id: string, name: string, extra: Partial<Client> = {}): Client {
  return {
    id, name, slug: name.toLowerCase().replace(/\s+/g, "-"), kind: "customer", stage: "uat", status: "active", support_policy: "stop",
    support_until: null, contract_start: null, contract_end: null, notes: "", domain: "", version: 1, pinned_release: null, pinned_release_tag: null,
    pin_attention: null, update_eligibility: { allowed: true, reason: "support_active" },
    created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z", ...extra,
  };
}

const ROWS = [client("c1", "Beta"), client("c2", "Alpha", { version: 4 }), client("c3", "Gamma", { version: 7 })];

function serve(override: (request: Request, url: URL) => Promise<Response | undefined> | Response | undefined = () => undefined) {
  return async (request: Request, url: URL) => {
    const answer = await override(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/clients/" && request.method === "GET") {
      return Response.json(url.searchParams.get("status") === "archived" ? page(ROWS.map((row) => ({ ...row, status: "archived" }))) : page(ROWS));
    }
    return undefined;
  };
}

const names = () => within(screen.getByRole("table", { name: "Clients" })).getAllByRole("button", { name: /^(Alpha|Beta|Gamma)$/ }).map((b) => b.textContent);

describe("Clients table", () => {
  it("sorts by name, both ways, and says so to assistive technology", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view"), serve());
    await screen.findByRole("button", { name: "Alpha" });
    expect(names()).toEqual(["Beta", "Alpha", "Gamma"]); // the server's order
    await user.click(screen.getByRole("button", { name: "Sort by Name" }));
    expect(names()).toEqual(["Alpha", "Beta", "Gamma"]);
    expect(screen.getByRole("columnheader", { name: /Name/ })).toHaveAttribute("aria-sort", "ascending");
    await user.click(screen.getByRole("button", { name: "Sort by Name" }));
    expect(names()).toEqual(["Gamma", "Beta", "Alpha"]);
  });

  it("hides and shows a column from the Columns menu, in memory only", async () => {
    const user = userEvent.setup();
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    renderApp("/clients", meWith("clients.view"), serve());
    await screen.findByRole("button", { name: "Alpha" });
    expect(screen.getByRole("columnheader", { name: /Support policy/ })).toBeInTheDocument();
    // The menu is modal (the page behind is hidden from assistive technology while it is open): close it to look.
    const toggle = async () => {
      await user.click(screen.getByRole("button", { name: "Columns" }));
      await user.click(await screen.findByRole("menuitemcheckbox", { name: "Support policy" }));
      await user.keyboard("{Escape}");
      await waitFor(() => expect(screen.queryByRole("menu")).toBeNull());
    };
    await toggle();
    expect(screen.queryByRole("columnheader", { name: /Support policy/ })).toBeNull();
    expect(screen.getByRole("columnheader", { name: /Kind/ })).toBeInTheDocument(); // the others stay
    await toggle();
    expect(screen.getByRole("columnheader", { name: /Support policy/ })).toBeInTheDocument();
    expect(setItem).not.toHaveBeenCalled();
  });

  it("clients.view: no selection and no bulk action", async () => {
    renderApp("/clients", meWith("clients.view"), serve());
    await screen.findByRole("button", { name: "Alpha" });
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByRole("region", { name: "Selected rows" })).toBeNull();
  });

  it("archives the selected clients one request each, on the version shown, after confirming; a refusal is reported, not retried", async () => {
    const user = userEvent.setup();
    const archived: [string, unknown][] = [];
    const { fetch } = renderApp("/clients", meWith("clients.manage"), serve(async (request, url) => {
      const match = /^\/api\/clients\/(c\d)\/archive\/$/.exec(url.pathname);
      if (!match) return undefined;
      archived.push([match[1]!, await request.json()]);
      return match[1] === "c3" ? apiError(409, "stale_version", { version: 8, current: { ...ROWS[2], version: 8 } }) : Response.json({});
    }));
    await screen.findByRole("button", { name: "Alpha" });
    await user.click(screen.getByRole("checkbox", { name: "Select Alpha" }));
    await user.click(screen.getByRole("checkbox", { name: "Select Gamma" }));
    const bar = within(screen.getByRole("region", { name: "Selected rows" }));
    expect(bar.getByText("2 clients selected")).toBeInTheDocument();
    await user.click(bar.getByRole("button", { name: "Archive 2" }));
    const confirm = within(await screen.findByRole("alertdialog", { name: "Archive 2 clients?" }));
    expect(requestsOf(fetch).some((line) => line.includes("/archive/"))).toBe(false);
    await user.click(confirm.getByRole("button", { name: "Archive clients" }));
    await waitFor(() => expect(archived).toEqual([["c2", { version: 4 }], ["c3", { version: 7 }]]));
    expect(await confirm.findByRole("alert")).toHaveTextContent("Gamma");
    expect(archived).toHaveLength(2); // the refused one is not sent again on the newer version
  });

  it("selects all rows on the page, and the archived tab offers Restore instead", async () => {
    const user = userEvent.setup();
    renderApp("/clients?status=archived", meWith("clients.manage"), serve());
    await screen.findByRole("button", { name: "Alpha" });
    await user.click(screen.getByRole("checkbox", { name: "Select all rows on this page" }));
    const bar = within(screen.getByRole("region", { name: "Selected rows" }));
    expect(bar.getByText("3 clients selected")).toBeInTheDocument();
    expect(bar.getByRole("button", { name: "Restore 3" })).toBeInTheDocument();
    expect(bar.queryByRole("button", { name: /Archive/ })).toBeNull();
    await user.click(bar.getByRole("button", { name: /^Clear the selection/ }));
    expect(screen.queryByRole("region", { name: "Selected rows" })).toBeNull();
  });

  it("offers no export, download or copy-all anywhere on the page (decision 29)", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.manage"), serve());
    await screen.findByRole("button", { name: "Alpha" });
    await user.click(screen.getByRole("checkbox", { name: "Select all rows on this page" }));
    expect(document.body.textContent).not.toMatch(/export|download|excel|csv|copy all/i);
  });
});
