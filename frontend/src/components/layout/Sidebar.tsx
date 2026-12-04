import { ChevronDown } from "lucide-react";
import { useState } from "react";
import { NavLink } from "react-router";

import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import type { Me } from "@/lib/api/api";
import { cn } from "@/lib/utils";

import { HOME_ITEM, NAV_GROUPS, type NavGroup, type NavItem, visibleNavGroups } from "./navigation";

interface SidebarProps {
  me: Me;
  groups?: NavGroup[];
  /** Icons only (labels stay the accessible names, and show as tooltips). Kept in memory by the shell, never stored. */
  collapsed?: boolean;
}

function Entry({ item: { label, to, icon: Icon }, collapsed }: { item: NavItem; collapsed: boolean }) {
  const link = (
    <NavLink
      to={to}
      end={to === "/"}
      aria-label={collapsed ? label : undefined}
      className={({ isActive }) =>
        cn(
          "flex items-center gap-3 rounded-control py-2 text-label transition-colors",
          collapsed ? "justify-center px-2" : "px-3",
          isActive
            ? "bg-primary/10 font-medium text-primary"
            : "text-ink-muted hover:bg-surface-soft hover:text-ink",
        )
      }
    >
      <Icon aria-hidden="true" className="h-4 w-4 shrink-0" />
      {!collapsed && <span className="truncate">{label}</span>}
    </NavLink>
  );
  return <li>{collapsed ? <Tooltip content={label} side="right">{link}</Tooltip> : link}</li>;
}

/**
 * The main navigation (adapted from the reference CRM's SideBar / CollapsibleItem / SideBarItem): Overview, then the
 * groups. Lists only the entries the server says this user may open; a group with nothing to open is not shown. Each
 * group can be folded; folding and the collapsed width live in memory only.
 */
export function Sidebar({ me, groups = NAV_GROUPS, collapsed = false }: SidebarProps) {
  const [folded, setFolded] = useState<Record<string, boolean>>({});
  return (
    <TooltipProvider delayDuration={200}>
      <nav id="main-nav" aria-label="Main"
        className={cn("flex h-full shrink-0 flex-col overflow-y-auto border-e border-border bg-surface transition-[width]",
          collapsed ? "w-16" : "w-60")}>
        <ul className="space-y-1 px-3 py-3">
          <Entry item={HOME_ITEM} collapsed={collapsed} />
        </ul>
        {visibleNavGroups(me, groups).map((group) => {
          const id = `nav-${group.label.toLowerCase()}`;
          const open = collapsed || !folded[group.label];
          return (
            <section key={group.label} aria-labelledby={id} className="px-3 py-2">
              <h2 id={id} className={cn(collapsed && "sr-only")}>
                <button type="button" aria-expanded={open} aria-controls={`${id}-items`}
                  onClick={() => setFolded((current) => ({ ...current, [group.label]: !current[group.label] }))}
                  className="flex w-full items-center justify-between rounded-control px-3 pb-1 text-caption font-semibold uppercase tracking-wide text-ink-muted hover:text-ink">
                  {group.label}
                  <ChevronDown aria-hidden="true" className={cn("h-3.5 w-3.5 transition-transform", !open && "-rotate-90 rtl:rotate-90")} />
                </button>
              </h2>
              {collapsed && <div aria-hidden="true" className="mx-2 mb-2 h-px bg-border" />}
              <ul id={`${id}-items`} hidden={!open} className="space-y-1">
                {group.items.map((item) => <Entry key={item.to} item={item} collapsed={collapsed} />)}
              </ul>
            </section>
          );
        })}
      </nav>
    </TooltipProvider>
  );
}
