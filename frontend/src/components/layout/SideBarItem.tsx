import { NavLink, useLocation, useMatch } from "react-router";

import { Tooltip } from "@/components/ui/tooltip";

import type { NavItem } from "./navigation";

export function SidebarItem({ item: { icon: Icon, label, to }, showLabel, subItem, matches }: {
  item: NavItem;
  showLabel: boolean;
  subItem?: boolean;
  /** More paths that mark this item active (Settings stays active on every Settings page). */
  matches?: string[];
}) {
  const { pathname } = useLocation();
  const exact = useMatch({ path: to, end: to === "/" });
  // The active state is worked out here and className is a plain string: in the collapsed sidebar the link sits in a
  // Radix Tooltip trigger, whose Slot joins classNames as strings and would turn NavLink's className function into text.
  const isActive = Boolean(exact) || (matches?.some((path) => pathname === path || pathname.startsWith(`${path}/`)) ?? false);
  const content = (
    <NavLink
      to={to}
      end={to === "/"}
      aria-label={label}
      className={`flex justify-between items-center capitalize ${
        showLabel ? "gap-3 px-4" : "justify-center px-2"
      } py-3 ${subItem ? "text-xs" : "text-sm"} font-medium rounded-lg transition-colors ${
        isActive ? "bg-brand-soft text-primary" : "text-gray-600 hover:bg-gray-50 hover:text-primary"
      }`}
    >
      <div className="flex items-center relative z-10">
        <Icon className={subItem ? "h-4 w-4" : "h-5 w-5"} aria-hidden="true" />
        {showLabel && <span className="ml-3">{label}</span>}
      </div>
    </NavLink>
  );
  return showLabel ? content : <Tooltip content={label} side="right">{content}</Tooltip>;
}
