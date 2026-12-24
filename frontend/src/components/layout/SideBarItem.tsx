import type { LucideIcon } from "lucide-react";
import { NavLink, useLocation, useMatch } from "react-router";

import { Num } from "@/components/ds/Num";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";

import type { NavItem } from "./navigation";

/** The look of one sidebar entry, with no router in it: the live entry and the Shell design board both draw it. */
export function SidebarRow({ icon: Icon, label, active, hover, count, className }: {
  icon: LucideIcon;
  label: string;
  active?: boolean;
  /** Draw the hover fill (the design board shows it at rest). */
  hover?: boolean;
  count?: number;
  className?: string;
}) {
  return (
    <span className={cn(
      "flex h-[30px] items-center gap-2.5 rounded-md px-2.5 text-nav font-medium leading-[normal] transition-colors",
      active ? "bg-track text-t1" : hover ? "bg-soft text-t2" : "text-t2 hover:bg-soft hover:text-t1",
      className,
    )}>
      <Icon aria-hidden="true" strokeWidth={1.75} className={cn("size-[15px] shrink-0", active ? "text-t1" : "text-t3")} />
      <span className="truncate">{label}</span>
      {count ? <span aria-hidden="true" className="ms-auto"><Num className="text-[11.5px] text-t3-canvas">{count}</Num></span> : null}
    </span>
  );
}

/**
 * One sidebar entry: 30 px tall, radius 7, 13 px/500, a 15 px stroke icon in t3; the current page takes the soft fill and t1
 * text. A count (My follow-ups) is Geist Mono 11.5 px at the end of the line.
 */
export function SidebarItem({ item: { icon, labelKey, to, except }, matches, count, onNavigate }: {
  item: Pick<NavItem, "icon" | "labelKey" | "to" | "except">;
  /** More paths that mark this item active (Settings stays active on every Settings page). */
  matches?: string[];
  /** A count after the label, and what it counts in words for the link's name; nothing at 0. */
  count?: { value: number; label: string };
  onNavigate?: () => void;
}) {
  const { t } = useT();
  const Icon: LucideIcon = icon;
  const label = t(labelKey);
  const { pathname } = useLocation();
  const under = useMatch({ path: to, end: to === "/" });
  const exact = under && !except?.some((path) => pathname === path || pathname.startsWith(`${path}/`));
  // NavLink marks every path under `to` current; an `except` path is another entry's
  const isActive = Boolean(exact) || (matches?.some((path) => pathname === path || pathname.startsWith(`${path}/`)) ?? false);
  const shown = count && count.value > 0 ? count : undefined;
  return (
    <NavLink
      to={to}
      end={to === "/"}
      onClick={onNavigate}
      aria-label={shown ? `${label}, ${shown.label}` : label}
      aria-current={isActive ? "page" : false}
      className="block rounded-md"
    >
      <SidebarRow icon={Icon} label={label} active={isActive} count={shown?.value} />
    </NavLink>
  );
}
