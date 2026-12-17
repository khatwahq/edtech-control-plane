import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";

import { PageHeader } from "./PageHeader";

function renderAt(path: string, ui = <PageHeader title="Fleet status" />) {
  return render(<MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>);
}

describe("PageHeader (Design System v3)", () => {
  it("is an eyebrow, a 34 px title and nothing else: no banner, no picture, no colour", () => {
    const { container } = renderAt("/fleet/status");
    const title = screen.getByRole("heading", { name: "Fleet status", level: 2 });
    expect(title).toHaveClass("text-title", "font-semibold", "tracking-title", "text-t1");
    expect(container.querySelector("img")).toBeNull();
    const header = container.querySelector("header")!;
    expect(header.className).not.toMatch(/gradient|bg-|rounded|h-32/);
    expect(screen.getByText("Operations")).toHaveClass("text-eyebrow", "font-medium", "uppercase", "tracking-eyebrow", "text-t3");
  });

  it("takes the sidebar group of the page as its eyebrow, and none for a page outside every group", () => {
    renderAt("/finance/contracts/c1", <PageHeader title="Client finance" />);
    expect(screen.getByText("Finance")).toBeInTheDocument();
    renderAt("/account", <PageHeader title="My account" />);
    expect(screen.queryByText("Operations")).toBeNull();
  });

  it("shows a lead, the page's actions and an eyebrow of its own, and a title at the level it is told", () => {
    renderAt("/", <PageHeader level={1} title="Good morning" eyebrow="THU 17 DEC 2026" subtitle={<>What <b>needs you</b></>} actions={<button type="button">New lead</button>} />);
    expect(screen.getByRole("heading", { name: "Good morning", level: 1 })).toBeInTheDocument();
    expect(screen.getByText("THU 17 DEC 2026")).toBeInTheDocument();
    expect(screen.getByText("needs you").closest("p")).toHaveClass("text-lead", "text-t3");
    expect(screen.getByRole("button", { name: "New lead" }).parentElement).toHaveClass("ms-auto");
  });
});
