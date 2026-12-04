import { NavLink } from "react-router";

import type { Me } from "@/lib/api/api";
import { cn } from "@/lib/utils";

import { HOME_ITEM, NAV_GROUPS, type NavGroup, type NavItem, visibleNavGroups } from "./navigation";

interface SidebarProps {
  me: Me;
  groups?: NavGroup[];
}

function Entry({ item: { label, to, icon: Icon } }: { item: NavItem }) {
  return (
    <li>
      <NavLink
        to={to}
        end={to === "/"}
        className={({ isActive }) =>
          cn(
            "flex items-center gap-3 rounded-control border-s-2 px-3 py-2 text-label",
            isActive
              ? "border-primary bg-surface-soft font-medium text-primary"
              : "border-transparent text-ink-muted hover:bg-surface-soft hover:text-ink",
          )
        }
      >
        <Icon aria-hidden="true" className="h-4 w-4" />
        {label}
      </NavLink>
    </li>
  );
}

/** Lists only the entries the server says this user may open, by group; an empty group is not shown. */
export function Sidebar({ me, groups = NAV_GROUPS }: SidebarProps) {
  return (
    <nav aria-label="Main" className="flex h-full w-60 shrink-0 flex-col overflow-y-auto border-e border-border bg-surface">
      <ul className="space-y-1 px-3 py-2">
        <Entry item={HOME_ITEM} />
      </ul>
      {visibleNavGroups(me, groups).map((group) => {
        const id = `nav-${group.label.toLowerCase()}`;
        return (
          <section key={group.label} aria-labelledby={id} className="px-3 py-2">
            <h2 id={id} className="px-3 pb-1 text-caption font-semibold uppercase tracking-wide text-ink-muted">{group.label}</h2>
            <ul className="space-y-1">
              {group.items.map((item) => <Entry key={item.to} item={item} />)}
            </ul>
          </section>
        );
      })}
    </nav>
  );
}
