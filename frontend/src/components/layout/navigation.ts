import {
  Activity, ArrowLeftRight, BarChart3, Bell, Boxes, Building2, CalendarClock, ClipboardList, Contact, GitBranch, Handshake, KeyRound, LayoutDashboard,
  PackageCheck, Rocket, ScrollText, Server, SlidersHorizontal, TrendingUp, Users, type LucideIcon,
} from "lucide-react";

import { hasPermission } from "@/features/auth/permissions";
import type { Me } from "@/lib/api/api";

export interface NavItem {
  label: string;
  to: string;
  icon: LucideIcon;
  /** Permission code from the catalog (SECURITY_AND_PERMISSIONS.md §6.2); omitted = every signed-in user. */
  permission?: string;
  /** Shown when the user holds any one of these. UI only: the server checks every request. */
  anyPermission?: string[];
  /** Shown only when the user holds every one of these (the revenue dashboard). UI only: the server checks again. */
  allPermissions?: string[];
  /** Paths under `to` that are another entry's, so this one is not marked active there (/crm/follow-ups under /crm). */
  except?: string[];
  /** The label is shown as written ("My follow-ups"), not with each word capitalised. */
  sentenceCase?: boolean;
}

/** A heading in the sidebar and its entries. A group with no entry this user may open is not shown at all. */
export interface NavGroup {
  label: string;
  items: NavItem[];
}

export const staffReaders = ["users.view", "users.manage"];
export const roleReaders = ["roles.manage", ...staffReaders];
export const auditReaders = ["audit.view"];
// The same lists the server reads with (fleet CLIENT_READERS / SERVER_READERS, releases RELEASE_READERS).
export const clientReaders = ["clients.view", "clients.manage"];
// the onboarding wizard (W-1): clients.onboard itself; it has no role default, an Owner assigns it
export const onboardReaders = ["clients.onboard"];
export const serverReaders = ["servers.view", "servers.manage", "servers.set_host_key"];
export const releaseReaders = ["releases.view", "releases.manage"];
export const deployReaders = ["deploy.uat", "deploy.live"]; // deployments DEPLOY_READERS
export const alertReaders = ["alerts.view", "alerts.ack"]; // notifications ALERT_READERS
// Who opens the Alerts page: the API's HoldsAny(*ALERT_READERS, *AUDIENCES). A holder of an audience permission only
// (finance.view) sees just the alerts meant for that audience, such as a conflicting monthly report (FQ12).
export const alertPageReaders = [...alertReaders, "finance.view"];
export const businessReaders = ["clients.business_metrics"]; // fleet BUSINESS_READERS: no server or client key opens it
// features.manage only (design/phase-3.md §3.3): packaging is a business function; no read-only access for other roles
export const packageManagers = ["features.manage"];
// the sales CRM (docs/design/crm.md §6): the readers the prospects API opens to (crm PROSPECT_READERS)
export const crmReaders = ["crm.view", "crm.manage"];
// the Pipeline settings (PR C7): those who may read the pipeline (crm OptionsView); only pipeline.configure edits it
export const pipelineReaders = ["pipeline.configure", ...crmReaders, "crm.assign"];
export const FOLLOW_UPS_PATH = "/crm/follow-ups";
// finance (docs/design/finance.md §7.1): the readers its contracts and Settings answer (finance READERS); finance.manage
// reads back what it writes. A contract's own terms need nothing more; no other permission opens these pages.
export const financeReaders = ["finance.view", "finance.manage"];
// a client's payments (finance PAYMENT_READERS): finance.view, or finance.record_payment reading back what it records
export const paymentReaders = ["finance.view", "finance.record_payment"];
// a client's finance page (PR F7a): a reader of any of its tabs; each tab then needs its own readers
export const clientFinanceReaders = [...new Set([...financeReaders, ...paymentReaders])];
export const FINANCE_SETTINGS_PATH = "/finance/settings";
// the revenue dashboard (design/finance.md §6.2): finance.revenue AND clients.business_metrics, both (the API's rule);
// its cost and margin columns also need servers.costs, which the API decides by leaving them out
export const revenueReaders = ["finance.revenue", "clients.business_metrics"];
// the monthly exchange rates (§6.3): read by finance readers, entered with finance.manage only
export const FX_RATES_PATH = "/finance/rates";

export const HOME_ITEM: NavItem = { label: "Overview", to: "/", icon: LayoutDashboard };

/**
 * The panel's sections (DECISIONS.md decision 21): Operations, Business, Finance, Admin. Feature PRs add their pages to a group
 * with the permissions that open them. Business holds the clients' business numbers (clients.business_metrics only);
 * Finance the clients' contracts and the finance Settings (finance.view or finance.manage).
 */
export const NAV_GROUPS: NavGroup[] = [
  {
    label: "Operations",
    items: [
      { label: "Clients", to: "/clients", icon: Building2, anyPermission: clientReaders },
      { label: "Onboard a client", to: "/onboarding", icon: ClipboardList, anyPermission: onboardReaders, sentenceCase: true },
      { label: "Servers", to: "/servers", icon: Server, anyPermission: serverReaders },
      { label: "Fleet status", to: "/fleet/status", icon: Activity, anyPermission: serverReaders },
      { label: "Releases", to: "/releases", icon: PackageCheck, anyPermission: releaseReaders },
      { label: "Deployments", to: "/deployments", icon: Rocket, anyPermission: deployReaders },
      { label: "Alerts", to: "/alerts", icon: Bell, anyPermission: alertPageReaders },
    ],
  },
  {
    label: "Business",
    items: [
      { label: "Leads", to: "/crm/leads", icon: Contact, anyPermission: crmReaders },
      // its badge counts my due and overdue follow-ups (Sidebar, useFollowUpReminders)
      { label: "My follow-ups", to: FOLLOW_UPS_PATH, icon: CalendarClock, anyPermission: crmReaders, sentenceCase: true },
      { label: "Business numbers", to: "/business", icon: BarChart3, anyPermission: businessReaders },
      { label: "Feature packages", to: "/packages", icon: Boxes, anyPermission: packageManagers },
    ],
  },
  {
    label: "Finance",
    items: [
      { label: "Contracts", to: "/finance/contracts", icon: Handshake, anyPermission: financeReaders },
      { label: "Revenue", to: "/finance/revenue", icon: TrendingUp, allPermissions: revenueReaders },
      { label: "Finance settings", to: FINANCE_SETTINGS_PATH, icon: SlidersHorizontal, anyPermission: financeReaders },
      { label: "Exchange rates", to: FX_RATES_PATH, icon: ArrowLeftRight, anyPermission: financeReaders },
    ],
  },
  {
    label: "Admin",
    items: [
      { label: "Roles", to: "/roles", icon: KeyRound, anyPermission: roleReaders },
      { label: "Staff", to: "/staff", icon: Users, anyPermission: staffReaders },
      { label: "Pipeline", to: "/pipeline", icon: GitBranch, anyPermission: pipelineReaders },
      { label: "Audit log", to: "/audit", icon: ScrollText, anyPermission: auditReaders },
    ],
  },
];

/** Every entry, home first, in sidebar order. */
export const NAV_ITEMS: NavItem[] = [HOME_ITEM, ...NAV_GROUPS.flatMap((group) => group.items)];

function canOpen(me: Me, { permission, anyPermission, allPermissions }: NavItem): boolean {
  return (!permission || hasPermission(me, permission)) &&
    (!anyPermission || anyPermission.some((key) => hasPermission(me, key))) &&
    (!allPermissions || allPermissions.every((key) => hasPermission(me, key)));
}

/** The entries this user may open, as the server reported their permissions. UI only: the server checks again. */
export function visibleNavItems(me: Me, items: NavItem[] = NAV_ITEMS): NavItem[] {
  return items.filter((item) => canOpen(me, item));
}

/** The groups with at least one entry this user may open, each with only those entries. */
export function visibleNavGroups(me: Me, groups: NavGroup[] = NAV_GROUPS): NavGroup[] {
  return groups
    .map((group) => ({ ...group, items: visibleNavItems(me, group.items) }))
    .filter((group) => group.items.length > 0);
}

/**
 * The pages shown inside the Settings area, in its menu's order: the Admin pages (the audit log has its own page, like the
 * CRM's Activity page), the CRM's pipeline and the finance Settings.
 */
export const SETTINGS_PATHS = ["/roles", "/staff", "/pipeline", FINANCE_SETTINGS_PATH, FX_RATES_PATH];

export function settingsPages(me: Me, groups: NavGroup[] = NAV_GROUPS): NavItem[] {
  const open = visibleNavGroups(me, groups).flatMap((group) => group.items);
  return SETTINGS_PATHS.flatMap((path) => open.filter((item) => item.to === path));
}

/**
 * Where the current page sits in the menu, for the header's title area: the entry whose path is the longest match for the
 * address (a client's finance page under Contracts) with its group. The account page is not in the menu.
 */
export function pageContext(pathname: string): { group?: string; label: string } | null {
  if (pathname === "/account" || pathname.startsWith("/account/")) return { label: "My account" };
  if (pathname === "/") return { label: HOME_ITEM.label };
  let best: { group: string; label: string; length: number } | null = null;
  for (const group of NAV_GROUPS) {
    for (const item of group.items) {
      const under = pathname === item.to || pathname.startsWith(`${item.to}/`);
      const excepted = item.except?.some((path) => pathname === path || pathname.startsWith(`${path}/`));
      if (under && !excepted && (!best || item.to.length > best.length)) best = { group: group.label, label: item.label, length: item.to.length };
    }
  }
  return best ? { group: best.group, label: best.label } : null;
}
