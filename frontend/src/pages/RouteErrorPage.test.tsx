import { screen } from "@testing-library/react";

import { renderApp } from "@/test/renderApp";

const SECRET = "token=abc123 at render (OverviewPage.tsx:12:7)";

vi.mock("@/pages/OverviewPage", () => ({
  OverviewPage: () => {
    throw new Error(SECRET);
  },
}));

describe("route error boundary", () => {
  it("shows a friendly message inside the shell, never the error or its stack", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    vi.spyOn(console, "warn").mockImplementation(() => {});
    renderApp("/overview", { id: "u1", email: "op@example.test", name: "Op", permissions: {} });
    expect(await screen.findByRole("heading", { name: "Something went wrong on this page" })).toBeVisible();
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument(); // the shell stays
    expect(screen.getByRole("link", { name: "Back to Today" })).toHaveAttribute("href", "/");
    expect(document.body.textContent).not.toContain("abc123");
    expect(document.body.textContent).not.toMatch(/OverviewPage\.tsx|Error:|stack/i);
  });
});
