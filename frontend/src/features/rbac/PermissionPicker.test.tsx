import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { PermissionPicker } from "./PermissionPicker";
import type { Permission } from "./rbacApi";

const catalog: Permission[] = [
  { key: "users.view", label: "View users", scopes: ["own", "all"], dangerous: false },
  { key: "roles.manage", label: "Manage roles", scopes: ["all"], dangerous: true },
];

describe("PermissionPicker", () => {
  it("groups permissions, explains danger and shows pending grants and scope restrictions", async () => {
    const user = userEvent.setup();
    render(
      <PermissionPicker
        value={{ "roles.manage": "all" }}
        onChange={vi.fn()}
        catalog={catalog}
        actorPermissions={{ "roles.manage": "all" }}
        grants={[{ key: "roles.manage", scope: "all", added_at: null, effective_at: "2099-01-01T00:00:00Z" }]}
      />,
    );
    const users = within(screen.getByRole("group", { name: "users" }));
    expect(users.getByRole("heading", { name: "users Permissions" })).toBeVisible();
    expect(users.getByRole("switch", { name: /View users/ })).toBeDisabled();
    expect(users.getByText("You can only grant permissions you have, with the same or more limited access.")).toBeVisible();
    await user.click(screen.getByRole("tab", { name: "roles" }));
    const roles = within(screen.getByRole("group", { name: "roles" }));
    expect(roles.getByText("Dangerous")).toBeVisible();
    expect(roles.getByText("Granting it needs a fresh authenticator code, and holders get it only after a 24-hour wait. All Owners are notified.")).toBeVisible();
    expect(roles.getByText(/Waiting until/)).toHaveTextContent("Waiting until 1 Jan 2099, 02:00");
  });

  it("adds a permission, updates its scope, and removes it without losing other grants", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    const props = { catalog, onChange, actorPermissions: { "users.view": "all" } as const };
    const previous = { "roles.manage": "all" } as const;
    const { rerender } = render(<PermissionPicker {...props} value={previous} />);
    await user.click(screen.getByRole("switch", { name: /View users/ }));
    expect(onChange).toHaveBeenLastCalledWith({ ...previous, "users.view": "own" });
    rerender(<PermissionPicker {...props} value={{ ...previous, "users.view": "own" }} />);
    await user.click(screen.getByRole("radio", { name: "All" }));
    expect(onChange).toHaveBeenLastCalledWith({ ...previous, "users.view": "all" });
    await user.click(screen.getByRole("switch", { name: /View users/ }));
    expect(onChange).toHaveBeenLastCalledWith(previous);
    rerender(<PermissionPicker {...props} value={{ "users.view": "own" }} actorPermissions={{ "users.view": "own" }} />);
    expect(screen.getByRole("radio", { name: "All" })).toBeDisabled();
  });
});
