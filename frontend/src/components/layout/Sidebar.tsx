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
  const visible = items.filter(({ permission, anyPermission }) =>
    (!permission || hasPermission(me, permission)) &&
    (!anyPermission || anyPermission.some((key) => hasPermission(me, key))),
  );
  return (
    <nav aria-label="Main" className="flex h-full w-60 shrink-0 flex-col border-e border-border bg-surface">
      <ul className="flex-1 space-y-1 px-3 py-2">
        {visible.map(({ label, to, icon: Icon }) => (
          <li key={to}>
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
        ))}
      </ul>
    </nav>
  );
}
