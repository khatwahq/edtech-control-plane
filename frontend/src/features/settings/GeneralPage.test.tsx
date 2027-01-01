import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith } from "@/test/api";
import { renderApp } from "@/test/renderApp";

const FINANCE = {
  commission: "shown", commission_terms: null, student_count_source: null, payment_terms_days: 14, overdue_proposal_days: 30, company_name: "Sample Seller", version: 1,
  updated_at: "2026-12-08T10:00:00Z",
};
const settings = (answer?: (body: unknown) => Response | undefined, now: () => object = () => FINANCE) => async (request: Request, url: URL) => {
  if (url.pathname !== "/api/finance/settings/") return undefined;
  return request.method === "GET" ? Response.json(now()) : answer?.(await request.json());
};

describe("General settings", () => {
  it("opens for everyone: their language and theme work, and nothing of finance is asked for or shown", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/settings", meWith("clients.view"));
    const patch = () => fetch.mock.calls.map(([request]) => request).find((request) => request.method === "PATCH");
    const mine = within(await screen.findByRole("region", { name: "My language and display" }));
    expect(mine.getByText("4 Dec 2026")).toBeVisible();
    await user.click(within(mine.getByRole("radiogroup", { name: "Theme" })).getByRole("radio", { name: "Dark" }));
    await waitFor(() => expect(patch()).toBeDefined());
    expect(new URL(patch()!.url).pathname).toBe("/api/me/");
    expect(await patch()!.json()).toEqual({ theme: "dark" });
    expect(screen.queryByLabelText("Company name")).toBeNull();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    expect(fetch.mock.calls.some(([request]) => request.url.includes("finance/settings"))).toBe(false);
  });

  it("draws the notification choices as not built yet", async () => {
    renderApp("/settings", meWith("clients.view"));
    const card = within(await screen.findByRole("region", { name: "Notifications" }));
    expect(card.getByText("Soon")).toBeVisible();
    for (const one of card.getAllByRole("switch")) { expect(one).toBeDisabled(); expect(one).not.toBeChecked(); }
  });

  it("saves the company name on the version it read; after someone else's change it stays to save again", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    renderApp("/settings", meWith("finance.manage"), settings((body) => {
      sent.push(body);
      return sent.length === 1 ? apiError(409, "stale_version")
        : Response.json({ ...FINANCE, ...(body as object), version: 5 });
    }, () => (sent.length ? { ...FINANCE, company_name: "Their name", version: 4 } : FINANCE)));
    const name = await screen.findByLabelText("Company name");
    const save = screen.getByRole("button", { name: "Save" });
    expect(name).toHaveValue("Sample Seller");
    expect(save).toBeDisabled();
    await user.type(name, " Two");
    await user.click(save);
    expect(await screen.findByRole("alert")).toHaveTextContent("Someone else changed this meanwhile.");
    expect(await screen.findByText("The saved name is now: Their name")).toBeVisible();
    expect(name).toHaveValue("Sample Seller Two");
    await user.click(save);
    await waitFor(() => expect(save).toBeDisabled());
    expect(sent).toEqual([{ version: 1, company_name: "Sample Seller Two" }, { version: 4, company_name: "Sample Seller Two" }]);
    expect(name).toHaveValue("Sample Seller Two");
  });

  it("shows the company name read only without finance.manage", async () => {
    renderApp("/settings", meWith("finance.view"), settings());
    expect(await screen.findByLabelText("Company name")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  });

  it("keeps the rest of the page when the company name does not load", async () => {
    renderApp("/settings", meWith("finance.view"), (_request, url) => (url.pathname === "/api/finance/settings/" ? apiError(500, "server_error") : undefined));
    expect(await screen.findByText("Could not load the company name")).toBeVisible();
    expect(screen.getByRole("region", { name: "My language and display" })).toBeVisible();
  });

  it("asks before a new company name is lost, and not when nothing changed", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/settings", meWith("finance.manage"), settings());
    await user.type(await screen.findByLabelText("Company name"), " Two");
    const security = () => within(screen.getByRole("navigation", { name: "Settings" })).getByRole("link", { name: "Security" });
    await user.click(security());
    await user.click(within(await screen.findByRole("alertdialog", { name: "Leave without saving?" })).getByRole("button", { name: "Keep editing" }));
    expect(router.state.location.pathname).toBe("/settings");
    await user.clear(screen.getByLabelText("Company name"));
    await user.type(screen.getByLabelText("Company name"), FINANCE.company_name!);
    await user.click(security());
    await waitFor(() => expect(router.state.location.pathname).toBe("/account"));
  });
});
