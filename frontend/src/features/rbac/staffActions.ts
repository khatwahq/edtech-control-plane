import { hasPermission } from "@/features/auth/permissions";
import type { Me } from "@/lib/api/api";
import type { StaffUser } from "./rbacApi";

export type StaffAction = "resend" | "cancel" | "deactivate" | "reinvite" | "assign";

export function availableActions(me: Me, user: StaffUser): StaffAction[] {
  if (!hasPermission(me, "users.manage") || me.id === user.id || user.roles.some((role) => role.is_system)) return [];
  switch (user.status) {
    case "invited": return ["assign", "resend", "cancel"];
    case "active": return ["assign", "deactivate"];
    case "inactive": return ["reinvite"];
  }
}
