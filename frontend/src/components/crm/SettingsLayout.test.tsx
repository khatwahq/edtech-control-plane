import { screen, within } from "@testing-library/react";

import { meWith } from "@/test/api";
import { renderApp } from "@/test/renderApp";

describe("The Settings layout", () => {
  it("stacks the menu above the content below md (a row of tabs that scrolls), and puts it beside from md", async () => {
    renderApp("/finance/expense-categories", meWith("finance.expenses.view"));
    const nav = await screen.findByRole("navigation", { name: "Settings" });
    // the menu's card comes before the content's card in the page, so stacked it sits above
    const menu = nav.closest(".md\\:w-64")!;
    expect(menu.nextElementSibling).toHaveClass("flex-1", "min-w-0");
    expect(nav).toHaveClass("flex-row", "overflow-x-auto", "md:flex-col", "md:overflow-visible");
    const frame = nav.closest(".flex-col")!;
    expect(frame).toHaveClass("flex", "flex-col", "md:flex-row");
    expect(menu).toHaveClass("w-full", "md:w-64");
    for (const link of within(nav).getAllByRole("link")) expect(link).toHaveClass("flex-shrink-0", "whitespace-nowrap");
  });

  it("marks the open page aria-current, for the keyboard and a screen reader", async () => {
    renderApp("/finance/expense-categories", meWith("finance.expenses.view", "finance.expenses.manage"));
    const nav = await screen.findByRole("navigation", { name: "Settings" });
    const current = within(nav).getAllByRole("link").filter((link) => link.getAttribute("aria-current") === "page");
    expect(current.map((link) => link.getAttribute("href"))).toEqual(["/finance/expense-categories"]);
  });
});
