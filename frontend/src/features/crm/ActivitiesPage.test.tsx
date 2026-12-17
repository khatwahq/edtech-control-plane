import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, chooseOption, page, requestsOf } from "@/test/api";
import { ACTIVITIES, crmServer, LEAD, SALES } from "@/test/crm";
import { renderApp } from "@/test/renderApp";

import type { FeedActivity } from "./activitiesApi";

const PATH = "/crm/activity";
const API_PATH = "/api/crm/activities/";
const CALL: FeedActivity = {
  ...ACTIVITIES[0]!,
  body: "Interested in a <strong>demo</strong>.",
  prospect: "p1",
  prospect_name: "Sample Prospect 1",
  prospect_stage: "contacted",
  prospect_deleted: false,
};

type Handler = Parameters<typeof crmServer>[0];

function open(me = LEAD, override?: Handler, path = PATH) {
  return renderApp(path, me, crmServer(async (request, url) => {
    const response = await override?.(request, url);
    if (response) return response;
    if (url.pathname === API_PATH) return Response.json(page([CALL]));
  }));
}

describe("Activities", () => {
  it("shows the lead link, current stage, call details, plain-text feedback, author and time", async () => {
    const { fetch } = open();
    const card = within(await screen.findByRole("article"));
    expect(card.getByRole("link", { name: "Sample Prospect 1" })).toHaveAttribute("href", "/crm/leads/p1");
    expect(await card.findByText("Contacted")).toBeVisible();
    expect(card.getByText("Call")).toBeVisible();
    expect(card.getByText("Answered")).toHaveClass("text-green-700");
    expect(card.getByText("12 min")).toBeVisible();
    expect(card.getByText("Feedback")).toBeVisible();
    expect(card.getByText("Interested in a <strong>demo</strong>.")).toBeVisible();
    expect(card.getByText("Op Erator")).toBeVisible();
    const time = card.getByText("8 Dec 2026, 12:00");
    expect(time.tagName).toBe("TIME");
    expect(time).toHaveAttribute("datetime", "2026-12-08T10:00:00Z");
    expect(screen.getByRole("combobox", { name: "Time period" })).toHaveTextContent("Today");
    expect(requestsOf(fetch)).toContain(`GET ${API_PATH}`);
  });

  it("writes the filters to the URL, resets the page and sends the new filters to the API", async () => {
    const user = userEvent.setup();
    const { fetch, router } = open(LEAD, undefined, `${PATH}?page=2`);
    await chooseOption(user, await screen.findByRole("combobox", { name: "Time period" }), "Any time");
    await chooseOption(user, await screen.findByRole("combobox", { name: "Person" }), "Sample Seller");
    await chooseOption(user, screen.getByRole("combobox", { name: "Lead type" }), "Cold");
    await chooseOption(user, screen.getByRole("combobox", { name: "Activity type" }), "Call");

    const search = "?period=any&user=u2&lead_type=cold&kind=call";
    await waitFor(() => expect(router.state.location.search).toBe(search));
    await waitFor(() => expect(requestsOf(fetch)).toContain(`GET ${API_PATH}${search}`));
  });

  it("clears an open filter with Escape", async () => {
    const user = userEvent.setup();
    const { fetch, router } = open(LEAD, undefined, `${PATH}?kind=call`);
    await screen.findByRole("article");
    expect(requestsOf(fetch)).toContain(`GET ${API_PATH}?kind=call`);
    await user.click(screen.getByRole("combobox", { name: "Activity type" }));
    await screen.findByRole("listbox");
    await user.keyboard("{Escape}");

    await waitFor(() => expect(router.state.location.search).toBe(""));
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Activity type" })).toHaveTextContent("All"));
    await waitFor(() => expect(requestsOf(fetch)).toContain(`GET ${API_PATH}`));
  });

  it("hides Person when the staff list returns 403", async () => {
    const { fetch } = open(SALES, (_request, url) => (
      url.pathname === "/api/crm/assignees/" ? apiError(403, "forbidden") : undefined
    ), `${PATH}?user=u2`);
    await screen.findByRole("article");
    expect(requestsOf(fetch)).toContain("GET /api/crm/assignees/");
    expect(requestsOf(fetch)).toContain(`GET ${API_PATH}`);
    expect(requestsOf(fetch)).not.toContain(`GET ${API_PATH}?user=u2`);
    expect(screen.queryByRole("combobox", { name: "Person" })).not.toBeInTheDocument();
  });

  it("shows an empty state when there are no activities", async () => {
    open(LEAD, (_request, url) => url.pathname === API_PATH ? Response.json(page([])) : undefined);
    expect(await screen.findByRole("heading", { name: "No activities found" })).toBeVisible();
  });

  it("requests the next page and updates the page indicator", async () => {
    const user = userEvent.setup();
    const { fetch, router } = open(LEAD, (_request, url) => {
      if (url.pathname !== API_PATH) return undefined;
      const second = url.searchParams.get("page") === "2";
      return Response.json({
        count: 51,
        next: second ? null : `${API_PATH}?page=2`,
        previous: second ? API_PATH : null,
        results: [CALL],
      });
    });
    const nav = within(await screen.findByRole("navigation", { name: "Activities pages" }));
    expect(nav.getByText("Page 1 of 2")).toBeVisible();
    expect(nav.getByRole("button", { name: "Previous" })).toBeDisabled();
    await user.click(nav.getByRole("button", { name: "Next" }));

    expect(await screen.findByText("Page 2 of 2")).toBeVisible();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
    expect(router.state.location.search).toBe("?page=2");
    expect(requestsOf(fetch)).toContain(`GET ${API_PATH}?page=2`);
  });

  it("marks a deleted lead with a Deleted pill", async () => {
    open(LEAD, (_request, url) => url.pathname === API_PATH
      ? Response.json(page([{ ...CALL, prospect_deleted: true }]))
      : undefined);
    expect(within(await screen.findByRole("article")).getByText("Deleted")).toBeVisible();
  });
});
