import { BriefcaseBusiness, Landmark, Layers, Settings, ShieldCheck } from "lucide-react";
import { Link } from "react-router";

import { BrandMark } from "@/components/brand/BrandMark";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import type { Me } from "@/lib/api/api";
import { PRODUCT_LABEL } from "@/lib/brand";
import { cn } from "@/lib/utils";

import { CollapsibleItem } from "./CollapsibleItem";
import { HOME_ITEM, NAV_GROUPS, type NavGroup, settingsPages, visibleNavGroups } from "./navigation";
import { SidebarItem } from "./SideBarItem";
import { FOCUS } from "./styles";

interface SidebarProps {
  me: Me;
  groups?: NavGroup[];
  /** A count beside an entry, by its path (My follow-ups: my due and overdue follow-ups). */
  counts?: Record<string, { value: number; label: string }>;
}

/** The brand row and the menu: the same in the docked sidebar and in the mobile drawer. */
function SidebarBody({ me, groups = NAV_GROUPS, counts, open, navId, onNavigate }: SidebarProps & {
  /** Labels shown (false: collapsed to icons). */
  open: boolean;
  navId: string;
  onNavigate?: () => void;
}) {
  const visibleGroups = visibleNavGroups(me, groups);
  const adminPages = visibleGroups.find((group) => group.label === "Admin")?.items ?? [];
  // Settings opens the first Settings page this person may open (Roles, Staff, then Finance settings), else the first
  // Admin page (the audit log).
  const firstSettingsPage = settingsPages(me, groups)[0] ?? adminPages[0];
  const brand = (
    <Link to="/" aria-label={PRODUCT_LABEL} onClick={onNavigate} className={cn("rounded-xl", FOCUS)}>
      <BrandMark sidebar showLabel={open} />
    </Link>
  );
  return (
    <>
      <div className={cn("flex h-16 shrink-0 items-center border-b border-ui-line", open ? "px-5" : "justify-center px-2")}>
        {open ? brand : <Tooltip content={PRODUCT_LABEL} side="right">{brand}</Tooltip>}
      </div>
      <nav id={navId} aria-label="Main" className="flex flex-1 flex-col justify-between overflow-y-auto overflow-x-hidden px-3 py-4">
        <div className="space-y-1">
          <SidebarItem item={HOME_ITEM} showLabel={open} onNavigate={onNavigate} />
          {visibleGroups.map((group) => <CollapsibleItem
            key={group.label} group={group} isOpen={open} counts={counts} onNavigate={onNavigate}
            icon={group.label === "Admin" ? ShieldCheck : group.label === "Business" ? BriefcaseBusiness : group.label === "Finance" ? Landmark : Layers}
          />)}
        </div>
        {firstSettingsPage && <div className="border-t border-ui-line pt-3">
          <SidebarItem item={{ label: "Settings", to: firstSettingsPage.to, icon: Settings }} showLabel={open} onNavigate={onNavigate}
            matches={settingsPages(me, groups).map((page) => page.to)} />
        </div>}
      </nav>
    </>
  );
}

/** The docked sidebar (from the md breakpoint up): full width, or collapsed to icons. Below md the drawer is used. */
export function Sidebar({ collapsed = false, ...rest }: SidebarProps & { collapsed?: boolean }) {
  return (
    <TooltipProvider delayDuration={200}>
      <aside className={cn(
        "fixed inset-y-0 left-0 z-20 hidden flex-col border-r border-ui-line bg-ui-card text-ui-ink transition-all duration-300 md:flex",
        collapsed ? "w-20" : "w-64",
      )}>
        <SidebarBody {...rest} open={!collapsed} navId="main-nav" />
      </aside>
    </TooltipProvider>
  );
}

/** The same menu in a drawer for phones: opened from the header's menu button, it traps focus, Escape and a link close it. */
export function SidebarDrawer({ open, onOpenChange, ...rest }: SidebarProps & { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="left" className="flex w-72 max-w-[85vw] flex-col gap-0 border-ui-line bg-ui-card p-0 text-ui-ink md:hidden">
        <SheetTitle className="sr-only">Menu</SheetTitle>
        <SheetDescription className="sr-only">The panel's pages</SheetDescription>
        <TooltipProvider delayDuration={200}>
          <SidebarBody {...rest} open navId="drawer-nav" onNavigate={() => onOpenChange(false)} />
        </TooltipProvider>
      </SheetContent>
    </Sheet>
  );
}
