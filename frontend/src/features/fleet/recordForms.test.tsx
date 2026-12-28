import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

const handler = (refusal?: () => Response) => (request: Request, url: URL) => {
  if (request.method === "POST") return refusal?.() ?? Response.json({ id: "new", version: 1 }, { status: 201 });
  return url.pathname === "/api/clients/" || url.pathname === "/api/servers/" ? Response.json(page([])) : undefined;
};
const posts = (fetch: Parameters<typeof requestsOf>[0]) => requestsOf(fetch).filter((line) => line.startsWith("POST"));

describe("the client and server forms", () => {
  it("a client: a wrong slug is said under its field and nothing is sent", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/clients", meWith("clients.view", "clients.manage"), handler());
    await user.click((await screen.findAllByRole("button", { name: "New client" }))[0]!);
    const form = within(await screen.findByRole("dialog", { name: "Create client" }));
    await user.type(form.getByLabelText(/^Name/), "Demo Client");
    await user.type(form.getByLabelText(/^Slug/), "Demo Client");
    await user.click(form.getByRole("button", { name: "Create client" }));
    expect(await form.findByText("Use only lower-case letters, digits and single dashes.")).toBeVisible();
    expect(posts(fetch)).toEqual([]);
    await user.clear(form.getByLabelText(/^Slug/));
    await user.type(form.getByLabelText(/^Slug/), "demo-client");
    await user.click(form.getByRole("button", { name: "Create client" }));
    await waitFor(() => expect(posts(fetch)).toHaveLength(1));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("a server: a size that is not a whole number is said under its field and nothing is sent", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/servers", meWith("servers.view", "servers.manage"), handler());
    await user.click((await screen.findAllByRole("button", { name: /^(Create|New) server$/ }))[0]!);
    const form = within(await screen.findByRole("dialog", { name: "Create server" }));
    await user.type(form.getByLabelText(/^Label/), "demo-1");
    await user.type(form.getByLabelText("RAM (MB)"), "8.5");
    await user.type(form.getByLabelText("vCPU"), "2000");
    await user.type(form.getByLabelText("Disk (GB)"), "٢٠٠");
    expect(form.getByLabelText("Disk (GB)")).toHaveValue("200"); // Arabic digits are taken
    await user.click(form.getByRole("button", { name: "Create server" }));
    expect(await form.findByText("Write a whole number above zero.")).toBeVisible();
    expect(form.getByText("No more than 1024 processors.")).toBeVisible();
    expect(posts(fetch)).toEqual([]);
  });

  it("in Arabic the client form and a refusal have no English left", async () => {
    const user = userEvent.setup();
    const me = { ...meWith("clients.view", "clients.manage"), language: "ar" as const };
    renderApp("/clients", me, handler(() => apiError(409, "slug_taken")));
    await user.click((await screen.findAllByRole("button", { name: "عميل جديد" }))[0]!);
    const dialog = await screen.findByRole("dialog", { name: "إنشاء عميل" });
    const words = (dialog.textContent ?? "").replace(/\(slug\)|example\.org|chat\.whatsapp\.com|https|api|dashboard/g, "").match(/[A-Za-z]{2,}/g) ?? [];
    expect(words).toEqual([]);
    const form = within(dialog);
    await user.type(form.getByLabelText(/^الاسم(?! المختصر)/), "Demo Client");
    await user.type(form.getByLabelText(/^الرابط المختصر/), "demo-client");
    await user.click(form.getByRole("button", { name: "إنشاء عميل" }));
    expect(await form.findByText("فيه عميل تاني بالرابط المختصر ده.")).toBeVisible();
  });
});
