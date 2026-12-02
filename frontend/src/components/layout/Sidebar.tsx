import { NavLink } from "react-router";

import { hasPermission } from "@/features/auth/permissions";
import type { Me } from "@/lib/api/api";
import { cn } from "@/lib/utils";

import { NAV_ITEMS, type NavItem } from "./navigation";

interface SidebarProps {
  me: Me;
  items?: NavItem[];
}

/** Lists only the entries the server says this user may open. */
export function Sidebar({ me, items = NAV_ITEMS }: SidebarProps) {
  const visible = items.filter((item) => !item.permission || hasPermission(me, item.permission));
  return (
    <nav aria-label="Main" className="flex h-full w-60 shrink-0 flex-col border-r border-border bg-surface">
      <div className="flex h-14 items-center px-5 text-sm font-semibold tracking-wide text-ink">Control Plane</div>
      <ul className="flex-1 space-y-1 px-3 py-2">
        {visible.map(({ label, to, icon: Icon }) => (
          <li key={to}>
            <NavLink
              to={to}
              end={to === "/"}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-3 rounded-md px-3 py-2 text-sm",
                  isActive ? "bg-brand-soft font-medium text-brand-strong" : "text-ink-muted hover:bg-surface-muted hover:text-ink",
                )
              }
            >
              <Icon aria-hidden="true" className="h-4 w-4" />
              {label}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}
