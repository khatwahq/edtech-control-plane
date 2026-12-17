import { NavLink, useLocation, useMatch } from "react-router";

import { Tooltip } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

import type { NavItem } from "./navigation";
import { FOCUS } from "./styles";

/**
 * A sidebar row in the platform's v2 look (dashboard/src/components/layout/v2/StaffSideNav.tsx): a rounded row, the
 * active page tinted with aria-current, a count as an accent pill (a dot with the count over the icon when the
 * sidebar is collapsed to icons).
 */
export function SidebarItem({ item: { icon: Icon, label, to, except, sentenceCase }, showLabel, subItem, matches, count, onNavigate }: {
  item: NavItem;
  showLabel: boolean;
  subItem?: boolean;
  /** More paths that mark this item active (Settings stays active on every Settings page). */
  matches?: string[];
  /** A count after the label (the Deal CRM's sidebar `count`, in its notification badge), and what it counts in
   * words for the link's name; nothing at 0. */
  count?: { value: number; label: string };
  /** Called after a click on the link (the mobile drawer closes). */
  onNavigate?: () => void;
}) {
  const { pathname } = useLocation();
  const under = useMatch({ path: to, end: to === "/" });
  const exact = under && !except?.some((path) => pathname === path || pathname.startsWith(`${path}/`));
  // The active state is worked out here and className is a plain string: in the collapsed sidebar the link sits in a
  // Radix Tooltip trigger, whose Slot joins classNames as strings and would turn NavLink's className function into text.
  const isActive = Boolean(exact) || (matches?.some((path) => pathname === path || pathname.startsWith(`${path}/`)) ?? false);
  const shown = count && count.value > 0 ? count : undefined;
  const shownValue = shown ? (shown.value > 99 ? "99+" : shown.value) : null;
  const content = (
    <NavLink
      to={to}
      end={to === "/"}
      onClick={onNavigate}
      aria-label={shown ? `${label}, ${shown.label}` : label}
      // NavLink marks every path under `to` current; an `except` path is another entry's
      aria-current={isActive ? "page" : false}
      className={cn(
        "relative flex items-center rounded-xl no-underline transition-colors", FOCUS,
        sentenceCase ? "" : "capitalize",
        subItem ? "h-10 text-[13.5px]" : "h-11 text-[14px]",
        showLabel ? "justify-between gap-3 px-3" : "justify-center px-0",
        isActive ? "bg-ui-tint-primary font-semibold text-ui-primary-ink" : "text-ui-ink-soft hover:bg-ui-sunken hover:text-ui-ink",
      )}
    >
      <span className="flex min-w-0 items-center gap-3">
        <Icon className={cn("shrink-0", subItem ? "size-4" : "size-[18px]")} aria-hidden="true" />
        {showLabel && <span className="min-w-0 truncate">{label}</span>}
      </span>
      {shown ? (
        <span aria-hidden="true"
          className={cn("rounded-full bg-ui-accent px-1.5 text-[11px] font-bold leading-5 tabular-nums text-ui-on-accent",
            !showLabel && "absolute -top-0.5 end-1 min-w-5 text-center")}>
          {shownValue}
        </span>
      ) : null}
    </NavLink>
  );
  return showLabel ? content : <Tooltip content={shown ? `${label} (${shown.value})` : label} side="right">{content}</Tooltip>;
}
