import { KeyRound, LayoutDashboard, Users, type LucideIcon } from "lucide-react";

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

/** Sidebar entries. Feature PRs add their pages here with the permission that gates them. */
export const NAV_ITEMS: NavItem[] = [
  { label: "Overview", to: "/", icon: LayoutDashboard },
  { label: "Roles", to: "/roles", icon: KeyRound, anyPermission: roleReaders },
  { label: "Staff", to: "/staff", icon: Users, anyPermission: staffReaders },
];
