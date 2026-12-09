import {
  Activity, BarChart3, Bell, Boxes, Building2, CalendarClock, Contact, GitBranch, KeyRound, LayoutDashboard, PackageCheck, Rocket, ScrollText,
  Server, Users, type LucideIcon,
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
export const serverReaders = ["servers.view", "servers.manage", "servers.set_host_key"];
export const releaseReaders = ["releases.view", "releases.manage"];
export const deployReaders = ["deploy.uat", "deploy.live"]; // deployments DEPLOY_READERS
export const alertReaders = ["alerts.view", "alerts.ack"]; // notifications ALERT_READERS
export const businessReaders = ["clients.business_metrics"]; // fleet BUSINESS_READERS: no server or client key opens it
// features.manage only (design/phase-3.md §3.3): packaging is a business function; no read-only access for other roles
export const packageManagers = ["features.manage"];
// the sales CRM (docs/design/crm.md §6): the readers the prospects API opens to (crm PROSPECT_READERS)
export const crmReaders = ["crm.view", "crm.manage"];
// the Pipeline settings (PR C7): those who may read the pipeline (crm OptionsView); only pipeline.configure edits it
export const pipelineReaders = ["pipeline.configure", ...crmReaders, "crm.assign"];
export const FOLLOW_UPS_PATH = "/crm/follow-ups";

export const HOME_ITEM: NavItem = { label: "Overview", to: "/", icon: LayoutDashboard };

/**
 * The panel's sections (DECISIONS.md decision 21): Operations, Business, Admin. Feature PRs add their pages to a group with the
 * permissions that open them. Business holds the clients' business numbers (clients.business_metrics only).
 */
export const NAV_GROUPS: NavGroup[] = [
  {
    label: "Operations",
    items: [
      { label: "Clients", to: "/clients", icon: Building2, anyPermission: clientReaders },
      { label: "Servers", to: "/servers", icon: Server, anyPermission: serverReaders },
      { label: "Fleet status", to: "/fleet/status", icon: Activity, anyPermission: serverReaders },
      { label: "Releases", to: "/releases", icon: PackageCheck, anyPermission: releaseReaders },
      { label: "Deployments", to: "/deployments", icon: Rocket, anyPermission: deployReaders },
      { label: "Alerts", to: "/alerts", icon: Bell, anyPermission: alertReaders },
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

function canOpen(me: Me, { permission, anyPermission }: NavItem): boolean {
  return (!permission || hasPermission(me, permission)) &&
    (!anyPermission || anyPermission.some((key) => hasPermission(me, key)));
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

/** The Admin pages shown inside the Settings area (the audit log has its own page, like the CRM's Activity page). */
export const SETTINGS_PATHS = ["/roles", "/staff", "/pipeline"];

export function settingsPages(me: Me, groups: NavGroup[] = NAV_GROUPS): NavItem[] {
  return (visibleNavGroups(me, groups).find((group) => group.label === "Admin")?.items ?? []).filter((item) => SETTINGS_PATHS.includes(item.to));
}
