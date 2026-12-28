import { cleanup, screen, within } from "@testing-library/react";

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

  it("says it in Arabic on an Arabic panel", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    vi.spyOn(console, "warn").mockImplementation(() => {});
    renderApp("/overview", { id: "u1", email: "op@example.test", name: "Op", permissions: {}, language: "ar" });
    expect(await screen.findByRole("heading", { name: "حصلت مشكلة في الصفحة دي" })).toBeVisible();
    expect(screen.getByRole("link", { name: "ارجع لصفحة اليوم" })).toHaveAttribute("href", "/");
  });
});

describe("not found", () => {
  it("offers Go back only when there is a page before this one", async () => {
    const history = vi.spyOn(window.history, "length", "get").mockReturnValue(1);
    renderApp("/no-such-page", { id: "u1", email: "op@example.test", name: "Op", permissions: {} });
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Go back" })).toBeNull();
    cleanup();
    history.mockReturnValue(2);
    renderApp("/no-such-page", { id: "u1", email: "op@example.test", name: "Op", permissions: {} });
    expect(await screen.findByRole("button", { name: "Go back" })).toBeVisible();
  });

  it("offers only pages this person may open, in the panel's language", async () => {
    renderApp("/no-such-page", { id: "u1", email: "op@example.test", name: "Op", permissions: { "clients.view": "all" }, language: "ar" });
    expect(await screen.findByRole("heading", { name: "الصفحة دي مش موجودة" })).toBeVisible();
    const pages = within(screen.getByRole("navigation", { name: "صفحات تقدر تفتحها" }));
    expect(pages.getByRole("link", { name: "العملاء" })).toBeVisible();
    expect(pages.queryByRole("link", { name: "المالية" })).toBeNull();
  });
});
