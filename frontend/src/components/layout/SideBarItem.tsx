import { NavLink, useLocation, useMatch } from "react-router";

import { Badge } from "@/components/ui/badge";
import { Tooltip } from "@/components/ui/tooltip";

import type { NavItem } from "./navigation";

export function SidebarItem({ item: { icon: Icon, label, to, except, sentenceCase }, showLabel, subItem, matches, count }: {
  item: NavItem;
  showLabel: boolean;
  subItem?: boolean;
  /** More paths that mark this item active (Settings stays active on every Settings page). */
  matches?: string[];
  /** A count after the label (the Deal CRM's sidebar `count`, in its notification badge), and what it counts in
   * words for the link's name; nothing at 0. */
  count?: { value: number; label: string };
}) {
  const { pathname } = useLocation();
  const under = useMatch({ path: to, end: to === "/" });
  const exact = under && !except?.some((path) => pathname === path || pathname.startsWith(`${path}/`));
  // The active state is worked out here and className is a plain string: in the collapsed sidebar the link sits in a
  // Radix Tooltip trigger, whose Slot joins classNames as strings and would turn NavLink's className function into text.
  const isActive = Boolean(exact) || (matches?.some((path) => pathname === path || pathname.startsWith(`${path}/`)) ?? false);
  const shown = count && count.value > 0 ? count : undefined;
  const content = (
    <NavLink
      to={to}
      end={to === "/"}
      aria-label={shown ? `${label}, ${shown.label}` : label}
      // NavLink marks every path under `to` current; an `except` path is another entry's
      aria-current={isActive ? "page" : false}
      className={`flex justify-between items-center ${sentenceCase ? "" : "capitalize"} ${
        showLabel ? "gap-3 px-4" : "justify-center px-2"
      } py-3 ${subItem ? "text-xs" : "text-sm"} font-medium rounded-lg transition-colors ${
        isActive ? "bg-brand-soft text-primary" : "text-gray-600 hover:bg-gray-50 hover:text-primary"
      }`}
    >
      <div className="flex items-center relative z-10">
        <Icon className={subItem ? "h-4 w-4" : "h-5 w-5"} aria-hidden="true" />
        {showLabel && <span className="ml-3">{label}</span>}
      </div>
      {showLabel && shown ? <Badge variant="destructive" aria-hidden="true" className="relative z-10 -my-1 px-2">{shown.value}</Badge> : null}
    </NavLink>
  );
  return showLabel ? content : <Tooltip content={shown ? `${label} (${shown.value})` : label} side="right">{content}</Tooltip>;
}
