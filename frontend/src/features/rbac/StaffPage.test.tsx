import { configureStore } from "@reduxjs/toolkit";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Provider } from "react-redux";
import { createMemoryRouter, Outlet, RouterProvider } from "react-router";

import { StepUpDialog } from "@/features/auth/StepUpDialog";
import { api } from "@/lib/api/api";
import { StaffPage } from "./StaffPage";

const manager = { id: "manager", email: "manager@example.test", name: "Manager", permissions: { "users.manage": "all" } };
const roles = [
  { id: "owner", name: "Owner", is_system: true, permissions: [] },
  { id: "tutor", name: "Tutor", is_system: false, permissions: [] },
];
const ann = {
  id: "ann", name: "Ann", email: "ann@example.test", status: "invited", is_active: true,
  roles: [{ ...roles[1], assigned_at: "2025-01-02", effective_at: "2025-01-02" }],
  activated_at: null, invited_at: "2025-01-02",
};

function renderStaff(path = "/staff", target = ann, now: typeof ann | "fail" | null = null) {
  let staff = target;
  let reads = 0; // `now`, when given, is what every read of Ann after the first returns ("fail": a 503)
  const fetch = vi.fn(async (request: Request) => {
    const pathname = new URL(request.url).pathname;
    const laterRead = pathname === "/api/users/ann/" && request.method === "GET" && reads++ > 0;
    if (laterRead && now === "fail") {
      return Response.json({ code: "server_error", message: "Down.", fields: {} }, { status: 503 });
    }
    if (request.method === "POST" && pathname.endsWith("/reinvite/")) {
      staff = { ...staff, status: "invited" };
      return Response.json(staff);
    }
    if (request.method === "POST" && pathname.endsWith("/deactivate/")) {
      return Response.json({ code: "step_up_required", message: "", purpose: "users.deactivate" }, { status: 403 });
    }
    const data: Record<string, unknown> = {
      "/api/users/": [staff, { ...ann, id: "lee", name: "Lee", email: "lee@example.test", status: "active" }],
      "/api/users/ann/": laterRead && now ? now : staff,
      "/api/roles/": roles,
      "/api/permissions/": [],
    };
    const body = request.method === "PUT" ? { code: "escalation", message: "Denied.", fields: {} } : data[pathname];
    return Response.json(body, { status: request.method === "PUT" ? 403 : 200 });
  });
  vi.stubGlobal("fetch", fetch);
  const store = configureStore({
    reducer: { [api.reducerPath]: api.reducer },
    middleware: (getDefault) => getDefault().concat(api.middleware),
  });
  const router = createMemoryRouter([
    { element: <Outlet context={manager} />, children: [{ path: "/staff", element: <StaffPage /> }] },
  ], { initialEntries: [path] });
  render(<Provider store={store}><RouterProvider router={router} /><StepUpDialog /></Provider>);
  return { router, fetch };
}

describe("Staff", () => {
  it("saves roles only after a change, replayed on the user's roles as they are now", async () => {
    const support = { ...roles[1]!, id: "support", name: "Support" };
    roles.push(support);
    try {
      // another administrator gave Ann the Support role after this page loaded
      const assignedMeanwhile = { ...ann, roles: [...ann.roles, { ...support, assigned_at: "2025-01-03", effective_at: "2025-01-03" }] };
      const { fetch } = renderStaff("/staff?user=ann", ann, assignedMeanwhile);
      const user = userEvent.setup();
      const panel = within(await screen.findByRole("dialog"));
      const save = await panel.findByRole("button", { name: "Save roles" });
      expect(save).toBeDisabled();
      await user.click(await panel.findByRole("checkbox", { name: "Tutor" }));
      expect(save).toBeEnabled();
      await user.click(save);
      await panel.findByRole("alert");
      const request = fetch.mock.calls.map(([call]) => call).find((call) => call.method === "PUT")!;
      expect(await request.json()).toEqual({ roles: ["support"] });
    } finally {
      roles.pop();
    }
  });

  it("sends no role list when the fresh read fails, even with the panel's copy cached", async () => {
    const { fetch } = renderStaff("/staff?user=ann", ann, "fail");
    const user = userEvent.setup();
    const panel = within(await screen.findByRole("dialog"));
    await user.click(await panel.findByRole("checkbox", { name: "Tutor" }));
    await user.click(panel.getByRole("button", { name: "Save roles" }));
    // the failed refresh replaces the panel with its error state; nothing is written
    expect(await screen.findByText("Could not load staff details")).toBeVisible();
    expect(fetch.mock.calls.some(([call]) => call.method === "PUT")).toBe(false);
  });

  it("keeps the Owner role out of invitation and assignment and explains a rejected role change", async () => {
    const { fetch } = renderStaff();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Invite" }));
    const invite = within(await screen.findByRole("dialog"));
    expect(await invite.findByRole("checkbox", { name: "Tutor" })).not.toBeChecked();
    expect(invite.queryByRole("checkbox", { name: /owner/i })).not.toBeInTheDocument();
    await user.click(invite.getByRole("button", { name: "Close" }));
    await user.click(screen.getByRole("button", { name: "Ann" }));
    const panel = within(await screen.findByRole("dialog"));
    const tutor = await panel.findByRole("checkbox", { name: "Tutor" });
    expect(tutor).toBeChecked();
    expect(panel.queryByRole("checkbox", { name: /owner/i })).not.toBeInTheDocument();
    await user.click(tutor);
    await user.click(panel.getByRole("button", { name: "Save roles" }));
    expect(await panel.findByRole("alert")).toHaveTextContent("You can't grant a permission you don't hold at that scope.");
    const request = fetch.mock.calls.map(([call]) => call).find((call) => call.method === "PUT")!;
    expect(new URL(request.url).pathname).toBe("/api/users/ann/roles/");
    expect(await request.json()).toEqual({ roles: [] });
  });

  it("confirms re-invitation with an Owner-free selection and refreshes the panel", async () => {
    const { fetch } = renderStaff("/staff?user=ann", { ...ann, status: "inactive", roles: [] });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Re-invite" }));
    const confirm = within(screen.getByRole("alertdialog"));
    expect(confirm.queryByRole("checkbox", { name: /owner/i })).not.toBeInTheDocument();
    await user.click(confirm.getByRole("checkbox", { name: "Tutor" }));
    await user.click(confirm.getByRole("button", { name: "Re-invite" }));
    expect(await screen.findByRole("button", { name: "Resend invitation" })).toBeInTheDocument();
    const request = fetch.mock.calls.map(([call]) => call).find((call) => call.method === "POST")!;
    expect(new URL(request.url).pathname).toBe("/api/users/ann/reinvite/");
    expect(await request.json()).toEqual({ roles: ["tutor"] });
  });

  it("explains a cancelled authenticator confirmation inside the deactivation dialog", async () => {
    const { fetch } = renderStaff("/staff?user=ann", { ...ann, status: "active" });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Deactivate" }));
    const confirm = within(screen.getByRole("alertdialog"));
    expect(confirm.getByText(/They are signed out everywhere/)).toBeInTheDocument();
    await user.click(confirm.getByRole("button", { name: "Deactivate" }));
    const stepUp = await screen.findByRole("dialog", { name: "Confirm it is you" });
    await user.click(within(stepUp).getByRole("button", { name: "Cancel" }));
    expect(await confirm.findByRole("alert")).toHaveTextContent("Confirmation with your authenticator is required. Try again and enter a code.");
    expect(fetch.mock.calls.filter(([request]) => request.method === "POST")).toHaveLength(1);
  });

  it("keeps an Owner's account read only", async () => {
    renderStaff("/staff?user=ann", { ...ann, roles: [{ ...roles[0]!, assigned_at: "2025-01-02", effective_at: "2025-01-02" }] });
    const panel = within(await screen.findByRole("dialog"));
    expect(await panel.findByText("Owners are managed with the host commands.")).toBeInTheDocument();
    expect(panel.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(panel.queryByRole("button", { name: /invitation|deactivate|save roles/i })).not.toBeInTheDocument();
  });

  it("reads filters on entry and writes changes while preserving other filters", async () => {
    const { router } = renderStaff("/staff?status=invited&q=ann");
    const user = userEvent.setup();
    expect(await screen.findByRole("button", { name: "Ann" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Lee" })).not.toBeInTheDocument();
    expect(screen.getByLabelText("Search")).toHaveValue("ann");
    expect(screen.getByLabelText("Status")).toHaveValue("invited");
    await user.selectOptions(screen.getByLabelText("Role"), "tutor");
    await user.clear(screen.getByLabelText("Search"));
    await user.selectOptions(screen.getByLabelText("Status"), "all");
    await waitFor(() => expect(router.state.location.search).toBe("?role=tutor"));
    expect(screen.getByRole("button", { name: "Lee" })).toBeInTheDocument();
  });
});
