import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { PermissionPicker } from "./PermissionPicker";
import { setAll } from "./permissionRules";
import type { Permission } from "./rbacApi";

const catalog: Permission[] = [
  { key: "crm.view", label: "server label", scopes: ["own", "all"], dangerous: false },
  { key: "roles.manage", label: "server label", scopes: ["all"], dangerous: true },
  { key: "made.up", label: "A permission of a newer server", scopes: ["all"], dangerous: false },
];

describe("PermissionPicker", () => {
  it("shows plain sentences in groups, which ones ask each time, a waiting grant and what this person cannot give", () => {
    render(
      <PermissionPicker value={{ "roles.manage": "all" }} onChange={vi.fn()} catalog={catalog} actorPermissions={{ "roles.manage": "all" }}
        grants={[{ key: "roles.manage", scope: "all", added_at: null, effective_at: "2099-01-01T00:00:00Z" }]} />,
    );
    const crm = within(screen.getByRole("region", { name: "CRM" }));
    expect(crm.getByRole("switch", { name: "View leads without contact data" })).toBeDisabled();
    expect(crm.getByText("You can only give what you hold yourself.")).toBeVisible();
    expect(crm.queryByText("Asks each time")).toBeNull();
    const team = within(screen.getByRole("region", { name: "Team" }));
    expect(team.getByRole("switch", { name: "Create, edit and delete roles" })).toBeChecked();
    expect(team.getByText("Asks each time")).toBeVisible();
    expect(team.getByText(/^Starts/)).toHaveTextContent("Starts 1 Jan 2099, 02:00");
    // a permission this version has no sentence for is still shown, with the server's words
    expect(within(screen.getByRole("region", { name: "Other" })).getByRole("switch", { name: "A permission of a newer server" })).toBeVisible();
  });

  it("adds a permission at the narrowest reach, widens it, and removes it without losing other grants", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    const props = { catalog, onChange, actorPermissions: { "crm.view": "all" } as const };
    const previous = { "roles.manage": "all" } as const;
    const { rerender } = render(<PermissionPicker {...props} value={previous} />);
    const view = () => screen.getByRole("switch", { name: "View leads without contact data" });
    await user.click(view());
    expect(onChange).toHaveBeenLastCalledWith({ ...previous, "crm.view": "own" });
    rerender(<PermissionPicker {...props} value={{ ...previous, "crm.view": "own" }} />);
    await user.click(screen.getByRole("radio", { name: "All" }));
    expect(onChange).toHaveBeenLastCalledWith({ ...previous, "crm.view": "all" });
    await user.click(view());
    expect(onChange).toHaveBeenLastCalledWith(previous);
    onChange.mockClear();
    rerender(<PermissionPicker {...props} value={{ "crm.view": "own" }} actorPermissions={{ "crm.view": "own" }} />);
    await user.click(screen.getByRole("radio", { name: /^All/ }));
    expect(onChange).not.toHaveBeenCalled();
  });

  it("is read only without onChange", () => {
    render(<PermissionPicker value={{ "crm.view": "own" }} catalog={catalog} actorPermissions={{ "crm.view": "all", "roles.manage": "all", "made.up": "all" }} />);
    for (const one of screen.getAllByRole("switch")) expect(one).toBeDisabled();
    expect(screen.queryByText("You can only give what you hold yourself.")).toBeNull();
  });

  it("Select all and Clear all change only what this person may change", () => {
    expect(setAll(catalog, { "roles.manage": "all" }, { "crm.view": "own" }, true)).toEqual({ "roles.manage": "all", "crm.view": "own" });
    expect(setAll(catalog, { "roles.manage": "all", "crm.view": "own" }, { "crm.view": "own" }, false)).toEqual({ "roles.manage": "all" });
    expect(setAll(catalog, { "crm.view": "all" }, { "crm.view": "own" }, false)).toEqual({ "crm.view": "all" });
  });
});
