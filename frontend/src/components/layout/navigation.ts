import { KeyRound, LayoutDashboard, ScrollText, Users, type LucideIcon } from "lucide-react";

import { hasPermission } from "@/features/auth/permissions";
import type { Me } from "@/lib/api/api";

export interface NavItem {
  label: string;
  to: string;
  icon: LucideIcon;
  /** Permission code from the catalog (SECURITY_AND_PERMISSIONS.md §6.2); omitted = every signed-in user. */
  permission?: string;
  /** Shown when the user holds any one of these. UI only: the server checks every request. */
  anyPermission?: string[];
}

export const staffReaders = ["users.view", "users.manage"];
export const roleReaders = ["roles.manage", ...staffReaders];
export const auditReaders = ["audit.view"];

/** Sidebar entries. Feature PRs add their pages here with the permission that gates them. */
export const NAV_ITEMS: NavItem[] = [
  { label: "Overview", to: "/", icon: LayoutDashboard },
  { label: "Roles", to: "/roles", icon: KeyRound, anyPermission: roleReaders },
  { label: "Staff", to: "/staff", icon: Users, anyPermission: staffReaders },
  { label: "Audit log", to: "/audit", icon: ScrollText, anyPermission: auditReaders },
];

/** The entries this user may open, as the server reported their permissions. UI only: the server checks again. */
export function visibleNavItems(me: Me, items: NavItem[] = NAV_ITEMS): NavItem[] {
  return items.filter(({ permission, anyPermission }) =>
    (!permission || hasPermission(me, permission)) &&
    (!anyPermission || anyPermission.some((key) => hasPermission(me, key))),
  );
}
