import type { LucideIcon } from "lucide-react";
import { Link, useLocation, useMatch } from "react-router";

import { Num } from "@/components/ds/Num";
import { Tooltip } from "@/components/ui/tooltip";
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

/** One entry of the closed sidebar: its icon in a 36 by 34 px box, with the count at the corner. */
export function RailIcon({ icon: Icon, active, count }: { icon: LucideIcon; active?: boolean; count?: number }) {
  return (
    <span className={cn("relative flex h-[34px] w-9 items-center justify-center rounded-lg transition-colors", active ? "bg-track" : "hover:bg-soft")}>
      <Icon aria-hidden="true" strokeWidth={1.75} className={cn("size-4", active ? "text-t1" : "text-t3")} />
      {count ? <span aria-hidden="true" className="absolute -end-2 -top-1.5 rounded-full bg-canvas px-1 py-0.5 leading-none"><Num className="text-[10px] font-medium text-t2">{count > 99 ? "99+" : count}</Num></span> : null}
    </span>
  );
}

/**
 * One sidebar entry: 30 px tall, radius 7, 13 px/500, a 15 px stroke icon in t3; the current page takes the soft fill and t1
 * text. A count (My follow-ups) is Geist Mono 11.5 px at the end of the line.
 */
export function SidebarItem({ item: { icon, labelKey, to, except }, matches, count, onNavigate, rail }: {
  item: Pick<NavItem, "icon" | "labelKey" | "to" | "except">;
  /** More paths that mark this item active (Settings stays active on every Settings page). */
  matches?: string[];
  /** A count after the label, and what it counts in words for the link's name; nothing at 0. */
  count?: { value: number; label: string };
  onNavigate?: () => void;
  /** The closed sidebar: the icon alone, its name on hover and focus. */
  rail?: boolean;
}) {
  const { t, dir } = useT();
  const Icon: LucideIcon = icon;
  const label = t(labelKey);
  const { pathname } = useLocation();
  const under = useMatch({ path: to, end: to === "/" });
  const exact = under && !except?.some((path) => pathname === path || pathname.startsWith(`${path}/`));
  // every path under `to` is current; an `except` path is another entry's
  const isActive = Boolean(exact) || (matches?.some((path) => pathname === path || pathname.startsWith(`${path}/`)) ?? false);
  const shown = count && count.value > 0 ? count : undefined;
  const link = (
    <Link
      to={to}
      onClick={onNavigate}
      aria-label={shown ? `${label}, ${shown.label}` : label}
      aria-current={isActive ? "page" : undefined}
      className={cn("block", rail ? "rounded-lg" : "rounded-md")}
    >
      {rail ? <RailIcon icon={Icon} active={isActive} count={shown?.value} /> : <SidebarRow icon={Icon} label={label} active={isActive} count={shown?.value} />}
    </Link>
  );
  return rail ? <Tooltip content={label} side={dir === "rtl" ? "left" : "right"}>{link}</Tooltip> : link;
}
