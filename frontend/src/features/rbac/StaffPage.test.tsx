import { chooseOption } from "@/test/api";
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
  activated_at: null, invited_at: "2025-01-02", roles_version: 1,
};

function renderStaff(path = "/staff", target = ann, current: typeof ann | null = null) {
  let staff = target;
  let puts = 0; // with `current`, the first PUT of roles is refused as stale and carries it
  const fetch = vi.fn(async (request: Request) => {
    const pathname = new URL(request.url).pathname;
    if (request.method === "PUT" && current && puts++ === 0) {
      return Response.json({ status: 409, code: "stale_version", message: "Changed.", fields: {}, version: current.roles_version, current }, { status: 409 });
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
      "/api/users/ann/": staff,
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
  it("sends the version it opened; a stale save shows the roles as they are now with the person's change kept", async () => {
    const support = { ...roles[1]!, id: "support", name: "Support" };
    roles.push(support);
    try {
      // another administrator gave Ann the Support role after this page loaded
      const assignedMeanwhile = {
        ...ann, roles_version: 2, roles: [...ann.roles, { ...support, assigned_at: "2025-01-03", effective_at: "2025-01-03" }],
      };
      const { fetch } = renderStaff("/staff?user=ann", ann, assignedMeanwhile);
      const user = userEvent.setup();
      const panel = within(await screen.findByRole("dialog"));
      const save = await panel.findByRole("button", { name: "Save roles" });
      expect(save).toBeDisabled();
      await user.click(await panel.findByRole("checkbox", { name: "Tutor" }));
      expect(save).toBeEnabled();
      const readsBefore = fetch.mock.calls.filter(([call]) => call.method === "GET").length;
      await user.click(save);
      expect(await panel.findByRole("alert")).toHaveTextContent("Someone else changed this meanwhile. It has been reloaded with your changes kept");
      const puts = () => fetch.mock.calls.map(([call]) => call).filter((call) => call.method === "PUT");
      expect(await puts()[0]!.json()).toEqual({ roles: [], version: 1 });
      // the panel shows the current roles (from the 409, no second request), and the person's change stays selected
      expect(fetch.mock.calls.filter(([call]) => call.method === "GET")).toHaveLength(readsBefore);
      expect(panel.getByRole("checkbox", { name: "Tutor" })).not.toBeChecked();
      expect(panel.getByRole("checkbox", { name: "Support" })).toBeChecked();
      await waitFor(() => expect(panel.getByText("Roles", { selector: "dt" }).nextElementSibling).toHaveTextContent("Tutor, Support"));
      await user.click(save);
      await waitFor(() => expect(puts()).toHaveLength(2));
      expect(await puts()[1]!.json()).toEqual({ roles: ["support"], version: 2 });
    } finally {
      roles.pop();
    }
  });

  it("keeps the Owner role out of invitation and assignment and explains a rejected role change", async () => {
    const { fetch } = renderStaff();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Invite person" }));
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
    expect(await request.json()).toEqual({ roles: [], version: 1 });
  });

  it("confirms re-invitation with an Owner-free selection and refreshes the panel", async () => {
    const { fetch } = renderStaff("/staff?user=ann", { ...ann, status: "inactive", roles: [] });
    const user = userEvent.setup();
    await user.click(await within(await screen.findByRole("dialog")).findByRole("button", { name: "Re-invite" }));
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
    await user.click(await within(await screen.findByRole("dialog")).findByRole("button", { name: "Deactivate" }));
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
    expect(await panel.findByText("Owners are added and removed only on the panel's own server, not from here.")).toBeInTheDocument();
    // an instant shown as its Cairo day, never "1/2/25"
    expect(panel.getByText("Invited on", { selector: "dt" }).nextElementSibling).toHaveTextContent(/^2 Jan 2025$/);
    expect(panel.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(panel.queryByRole("button", { name: /invitation|deactivate|save roles/i })).not.toBeInTheDocument();
  });

  it("reads filters on entry and writes changes while preserving other filters", async () => {
    const { router } = renderStaff("/staff?status=invited&q=ann");
    const user = userEvent.setup();
    expect(await screen.findByRole("button", { name: "Ann" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Lee" })).not.toBeInTheDocument();
    expect(screen.getByLabelText("Search")).toHaveValue("ann");
    const status = within(screen.getByRole("radiogroup", { name: "Status" }));
    expect(status.getByRole("radio", { name: "Invited 1" })).toBeChecked();
    await chooseOption(user, screen.getByRole("combobox", { name: "Role" }), "Tutor");
    await user.clear(screen.getByLabelText("Search"));
    await user.click(status.getByRole("radio", { name: /^Everyone/ }));
    await waitFor(() => expect(router.state.location.search).toBe("?role=tutor"));
    expect(await screen.findByRole("button", { name: "Lee" })).toBeInTheDocument(); // the list re-renders after the URL
  });

  it("offers from a row's menu only what the server allows for that person", async () => {
    renderStaff();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Actions Ann" }));
    expect(screen.getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["Details and roles", "Resend invitation", "Cancel invitation"]);
    await user.click(screen.getByRole("menuitem", { name: "Cancel invitation" }));
    expect(await screen.findByRole("alertdialog", { name: "Cancel invitation for Ann?" })).toBeVisible();
  });

  it("draws the board's server access as not built yet, and claims nothing works", async () => {
    renderStaff();
    expect(await screen.findByRole("switch", { name: "Ann can work on servers" })).toBeDisabled();
    expect(screen.getByRole("region", { name: "Server access per person" })).toHaveTextContent("SoonNot built yet.");
  });

  it.each([["under a name", "Ann", "ann@example.test"], ["as the name of someone who has none yet", "", "ann.with.a.long.address@example.test"]])("shows an address %s whole, and names it on hover", async (_, name, email) => {
    renderStaff("/staff", { ...ann, name, email });
    const address = await screen.findByTitle(email);
    expect(address).toHaveTextContent(email);
    expect(address).toHaveClass("wrap-anywhere");
    expect(address).not.toHaveClass("truncate");
  });

  it("closing a person's sheet puts the focus back on what opened it", async () => {
    renderStaff();
    const user = userEvent.setup();
    const name = await screen.findByRole("button", { name: "Ann" });
    await user.click(name);
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(name).toHaveFocus());
  });
});
