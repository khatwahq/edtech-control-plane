import type { Me } from "@/lib/api/api";
import type { StaffUser } from "./rbacApi";
import { availableActions } from "./staffActions";

const manager: Me = {
  id: "manager", name: "", email: "manager@example.test", permissions: { "users.manage": "all" },
  step_up: { grace_seconds: 0, grace_until: null, always_ask: [] },
};
const user: StaffUser = {
  id: "staff", name: "", email: "staff@example.test", roles: [], status: "active", is_active: true,
  invited_at: null, activated_at: null, roles_version: 1,
};

describe("availableActions", () => {
  it.each([
    ["invited", ["resend", "cancel", "assign"]],
    ["active", ["deactivate", "assign"]],
    ["inactive", ["reinvite"]],
  ] as const)("offers the actions for %s staff", (status, actions) => {
    expect(availableActions(manager, { ...user, status }).sort()).toEqual([...actions].sort());
  });

  it("offers no actions for self, an Owner, or a viewer", () => {
    expect(availableActions(manager, { ...user, id: manager.id })).toEqual([]);
    expect(availableActions(manager, { ...user, roles: [
      { id: "owner", name: "Owner", is_system: true, assigned_at: "2025-01-01", effective_at: "2025-01-01" },
    ] })).toEqual([]);
    expect(availableActions({ ...manager, permissions: { "users.view": "all" } }, user)).toEqual([]);
  });
});
