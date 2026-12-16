import { BriefcaseBusiness, Landmark, Layers, Settings, ShieldCheck } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { BrandMark } from "@/components/brand/BrandMark";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import type { Me } from "@/lib/api/api";
import { PRODUCT_LABEL } from "@/lib/brand";

import { CollapsibleItem } from "./CollapsibleItem";
import { HOME_ITEM, NAV_GROUPS, type NavGroup, settingsPages, visibleNavGroups } from "./navigation";
import { SidebarItem } from "./SideBarItem";

export function Sidebar({ me, groups = NAV_GROUPS, collapsed = false, counts, extras }: {
  me: Me;
  groups?: NavGroup[];
  collapsed?: boolean;
  /** A count beside an entry, by its path (My follow-ups: my due and overdue follow-ups). */
  counts?: Record<string, { value: number; label: string }>;
  /** More under an entry, by its path (Leads: its sub-lists with their counts). */
  extras?: Record<string, ReactNode>;
}) {
  const isOpen = !collapsed;
  const visibleGroups = visibleNavGroups(me, groups);
  const adminPages = visibleGroups.find((group) => group.label === "Admin")?.items ?? [];
  // Settings opens the first Settings page this person may open (Roles, Staff, then Finance settings), else the first
  // Admin page (the audit log).
  const firstSettingsPage = settingsPages(me, groups)[0] ?? adminPages[0];
  const brand = <Link to="/" aria-label={PRODUCT_LABEL}><BrandMark sidebar showLabel={isOpen} /></Link>;
  return (
    <TooltipProvider delayDuration={200}>
      <aside className={`fixed z-20 inset-y-0 left-0 bg-white border-r border-gray-200 transition-all duration-300 flex flex-col ${
        isOpen ? "w-64" : "w-20"
      }`}>
        <div className={`flex-shrink-0 ${isOpen ? "px-6" : "px-4"} py-4 flex items-center ${isOpen ? "" : "justify-center"}`}>
          {isOpen ? brand : <Tooltip content={PRODUCT_LABEL} side="right">{brand}</Tooltip>}
        </div>
        <nav id="main-nav" aria-label="Main" className="h-full flex flex-col justify-between flex-1 overflow-y-auto overflow-x-hidden px-4 py-2">
          <div className="space-y-1">
            <SidebarItem item={HOME_ITEM} showLabel={isOpen} />
            {visibleGroups.map((group) => <CollapsibleItem
              key={group.label} group={group} isOpen={isOpen} counts={counts} extras={extras}
              icon={group.label === "Admin" ? ShieldCheck : group.label === "Business" ? BriefcaseBusiness : group.label === "Finance" ? Landmark : Layers}
            />)}
          </div>
          {firstSettingsPage && <div className="pb-5">
            <SidebarItem item={{ label: "Settings", to: firstSettingsPage.to, icon: Settings }} showLabel={isOpen}
              matches={settingsPages(me, groups).map((page) => page.to)} />
          </div>}
        </nav>
      </aside>
    </TooltipProvider>
  );
}
