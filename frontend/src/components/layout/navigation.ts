import { LayoutDashboard, type LucideIcon } from "lucide-react";

export interface NavItem {
  label: string;
  to: string;
  icon: LucideIcon;
  /** Permission code from the catalog (SECURITY_AND_PERMISSIONS.md §6.2); omitted = every signed-in user. */
  permission?: string;
}

/** Sidebar entries. Feature PRs add their pages here with the permission that gates them. */
export const NAV_ITEMS: NavItem[] = [{ label: "Overview", to: "/", icon: LayoutDashboard }];
