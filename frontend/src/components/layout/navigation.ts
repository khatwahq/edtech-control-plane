import {
  Activity, ArrowLeftRight, BarChart3, Bell, Boxes, CalendarClock, ClipboardList, GitBranch, Handshake, KeyRound, KeySquare, Landmark,
  Library, ListChecks, PackageCheck, Pencil, Receipt, Scale, ScrollText, Server, SlidersHorizontal, Store, Sun, Tags, Target,
  TrendingUp, Users, type LucideIcon,
} from "lucide-react";

import { hasPermission } from "@/features/auth/permissions";
import { DeploymentsIcon, LeadsIcon, ReportsIcon, SparkleIcon } from "./boardIcons";
import type { MessageKey } from "@/i18n/core";
import type { Me } from "@/lib/api/api";

export interface NavItem {
  /** The catalogue key of the label (src/i18n): the sidebar, the search and the page eyebrow all read it. */
  labelKey: MessageKey;
  to: string;
  icon: LucideIcon;
  /** Permission code from the catalog (SECURITY_AND_PERMISSIONS.md §6.2); omitted = every signed-in user. */
  permission?: string;
  /** Shown when the user holds any one of these. UI only: the server checks every request. */
  anyPermission?: string[];
  /** And any one of these as well (Deployments: a deploy permission and a client reader). */
  andAny?: string[];
  /** Shown only when the user holds every one of these (the revenue dashboard). UI only: the server checks again. */
  allPermissions?: string[];
  /** Paths under `to` that are another entry's, so this one is not marked active there (/crm/follow-ups under /crm). */
  except?: string[];
  /** More paths that mark this entry current in the sidebar (Finance, over the pages of its tab bar; the Inbox, over the alerts). */
  alsoActive?: string[];
}

/** A heading in the sidebar and its entries. A group with no entry this user may open is not shown at all. */
export interface NavGroup {
  id: "operations" | "business" | "finance" | "admin";
  labelKey: MessageKey;
  items: NavItem[];
}

export const staffReaders = ["users.view", "users.manage"];
export const roleReaders = ["roles.manage", ...staffReaders];
export const auditReaders = ["audit.view"];
/** The people who may log in to the servers over SSH (backend fleet/access_keys.py): one permission reads and changes the list. */
export const serverAccessKeepers = ["servers.access.manage"];
export const SERVER_ACCESS_PATH = "/server-access";
// The same lists the server reads with (fleet CLIENT_READERS / SERVER_READERS, releases RELEASE_READERS).
export const clientReaders = ["clients.view", "clients.manage"];
// the onboarding wizard (W-1): clients.onboard itself; it has no role default, an Owner assigns it
export const onboardReaders = ["clients.onboard"];
// a client's brand edit (W-2): clients.brand.edit itself; no role default, an Owner assigns it
export const brandEditors = ["clients.brand.edit"];
export const serverReaders = ["servers.view", "servers.manage", "servers.set_host_key"];
export const releaseReaders = ["releases.view", "releases.manage"];
export const deployReaders = ["deploy.uat", "deploy.live", "deploy.approve"]; // deployments DEPLOY_READERS
export const alertReaders = ["alerts.view", "alerts.ack"]; // notifications ALERT_READERS
// Who opens the Alerts page: the API's HoldsAny(*ALERT_READERS, *AUDIENCES). A holder of an audience permission only
// (finance.view) sees just the alerts meant for that audience, such as a conflicting monthly report (FQ12).
export const alertPageReaders = [...alertReaders, "finance.view", "finance.expenses.view", "finance.expenses.manage"];
export const businessReaders = ["clients.business_metrics"]; // fleet BUSINESS_READERS: no server or client key opens it
// features.manage only (design/phase-3.md §3.3): packaging is a business function; no read-only access for other roles
export const packageManagers = ["features.manage"];
// the sales CRM (docs/design/crm.md §6): the readers the prospects API opens to (crm PROSPECT_READERS)
export const crmReaders = ["crm.view", "crm.manage"];
// the Pipeline settings (PR C7): those who may read the pipeline (crm OptionsView); only pipeline.configure edits it
export const pipelineReaders = ["pipeline.configure", ...crmReaders, "crm.assign"];
/** My messages; the Alerts page is its second tab. */
export const INBOX_PATH = "/inbox";
export const FOLLOW_UPS_PATH = "/crm/follow-ups";
// finance (docs/design/finance.md §7.1): the readers its contracts and Settings answer (finance READERS); finance.manage
// reads back what it writes. A contract's own terms need nothing more; no other permission opens these pages.
export const financeReaders = ["finance.view", "finance.manage"];
// a client's payments (finance PAYMENT_READERS): finance.view, or finance.record_payment reading back what it records
export const paymentReaders = ["finance.view", "finance.record_payment"];
// a client's finance page (PR F7a): a reader of any of its tabs; each tab then needs its own readers
export const clientFinanceReaders = [...new Set([...financeReaders, ...paymentReaders])];
// expenses (backend finance.expenses.*): reading the ledger, vendors and categories; every write needs ...manage
export const expenseReaders = ["finance.expenses.view", "finance.expenses.manage"];
export const VENDORS_PATH = "/finance/vendors";
export const EXPENSES_PATH = "/finance/expenses";
export const EXPENSE_CATEGORIES_PATH = "/finance/expense-categories";
// the AI Speaking Reviewer (backend aireviewer): reading; amounts also need aireviewer.costs, writes aireviewer.manage
export const aiReaders = ["aireviewer.view"];
export const KHATWA_AI_PATH = "/khatwa-ai";
export const SETTINGS_PATH = "/settings";
export const FINANCE_SETTINGS_PATH = "/finance/settings";
// the revenue dashboard (design/finance.md §6.2): finance.revenue AND clients.business_metrics, both (the API's rule);
// its cost and margin columns also need servers.costs, which the API decides by leaving them out
export const revenueReaders = ["finance.revenue", "clients.business_metrics"];
/** The Reports section (docs/design/reports.md). It opens at the first report this person may read. */
export const REPORTS_PATH = "/reports";
// the monthly exchange rates (§6.3): read by finance readers, entered with finance.manage only
export const FX_RATES_PATH = "/finance/rates";

// the lists the forms choose from (Settings, Lists): a reader of any of them opens the page; each list then needs its own
export const LISTS_PATH = "/lists";
export const SERVER_LISTS_PATH = "/catalogs";
export const serverListManagers = ["servers.manage"];
export const listReaders = [...new Set([...packageManagers, ...serverListManagers, ...expenseReaders, ...pipelineReaders])];

export const HOME_ITEM: NavItem = { labelKey: "nav.today", to: "/", icon: Sun };

/**
 * The panel's sections (DECISIONS.md decision 21): Operations, Business, Finance, Admin. Feature PRs add their pages to a group
 * with the permissions that open them. Business holds the clients' business numbers (clients.business_metrics only);
 * Finance the clients' contracts and the finance Settings (finance.view or finance.manage).
 */
export const NAV_GROUPS: NavGroup[] = [
  {
    id: "operations",
    labelKey: "nav.group.operations",
    items: [
      { labelKey: "nav.clients", to: "/clients", icon: Users, anyPermission: clientReaders },
      { labelKey: "nav.onboard", to: "/onboarding", icon: ClipboardList, anyPermission: onboardReaders },
      { labelKey: "nav.servers", to: "/servers", icon: Server, anyPermission: serverReaders },
      { labelKey: "nav.fleetStatus", to: "/fleet/status", icon: Activity, anyPermission: serverReaders },
      { labelKey: "nav.releases", to: "/releases", icon: PackageCheck, anyPermission: releaseReaders },
      { labelKey: "nav.deployments", to: "/deployments", icon: Pencil, anyPermission: deployReaders, andAny: clientReaders },
      { labelKey: "nav.inbox", to: INBOX_PATH, icon: Bell, alsoActive: ["/alerts"], anyPermission: alertPageReaders },
      { labelKey: "nav.khatwaAi", to: KHATWA_AI_PATH, icon: SparkleIcon, anyPermission: aiReaders },
      { labelKey: "nav.alerts", to: "/alerts", icon: Bell, anyPermission: alertPageReaders },
    ],
  },
  {
    id: "business",
    labelKey: "nav.group.business",
    items: [
      { labelKey: "nav.leads", to: "/crm/leads", icon: Target, anyPermission: crmReaders },
      // its badge counts my due and overdue follow-ups (Sidebar, useFollowUpReminders)
      { labelKey: "nav.followUps", to: FOLLOW_UPS_PATH, icon: CalendarClock, anyPermission: crmReaders },
      { labelKey: "nav.businessNumbers", to: "/business", icon: BarChart3, anyPermission: businessReaders },
      { labelKey: "nav.packages", to: "/packages", icon: Boxes, anyPermission: packageManagers },
      { labelKey: "nav.catalogs", to: SERVER_LISTS_PATH, icon: Library, anyPermission: serverListManagers },
    ],
  },
  {
    id: "finance",
    labelKey: "nav.group.finance",
    items: [
      { labelKey: "nav.contracts", to: "/finance/contracts", icon: Handshake, anyPermission: financeReaders },
      { labelKey: "nav.revenue", to: "/finance/revenue", icon: TrendingUp, allPermissions: revenueReaders },
      { labelKey: "nav.expenses", to: EXPENSES_PATH, icon: Receipt, anyPermission: expenseReaders },
      { labelKey: "nav.vendors", to: VENDORS_PATH, icon: Store, anyPermission: expenseReaders },
      { labelKey: "nav.profitLoss", to: "/finance/profit-and-loss", icon: Scale, anyPermission: expenseReaders, allPermissions: revenueReaders },
      // until the Overview is built (clients.business_metrics alone), the entry needs what Money or Client health needs
      { labelKey: "nav.reports", to: REPORTS_PATH, icon: ReportsIcon, anyPermission: businessReaders },
      { labelKey: "nav.financeSettings", to: FINANCE_SETTINGS_PATH, icon: SlidersHorizontal, anyPermission: financeReaders },
      { labelKey: "nav.exchangeRates", to: FX_RATES_PATH, icon: ArrowLeftRight, anyPermission: financeReaders },
      { labelKey: "nav.expenseCategories", to: EXPENSE_CATEGORIES_PATH, icon: Tags, anyPermission: expenseReaders },
    ],
  },
  {
    id: "admin",
    labelKey: "nav.group.admin",
    items: [
      // everyone's own language and theme (Screen 27), so no permission; the rest of the page asks for its own
      { labelKey: "nav.general", to: SETTINGS_PATH, icon: SlidersHorizontal },
      { labelKey: "nav.roles", to: "/roles", icon: KeyRound, anyPermission: roleReaders },
      { labelKey: "nav.lists", to: LISTS_PATH, icon: ListChecks, anyPermission: listReaders },
      { labelKey: "nav.staff", to: "/staff", icon: Users, anyPermission: staffReaders },
      { labelKey: "nav.serverAccess", to: SERVER_ACCESS_PATH, icon: KeySquare, anyPermission: serverAccessKeepers },
      { labelKey: "nav.pipeline", to: "/pipeline", icon: GitBranch, anyPermission: pipelineReaders },
      { labelKey: "nav.audit", to: "/audit", icon: ScrollText, anyPermission: auditReaders },
    ],
  },
];

/**
 * The sidebar (Panel v2 shell, board "DS Shell"): the board's entries: Today and the Inbox on top, Clients,
 * Leads, Finance and Reports under "Workspace", Servers, Deployments and Khatwa AI under "Fleet", and Settings at the bottom. Every other page
 * (Overview, My follow-ups, Onboard a client, Revenue, Business numbers, Fleet status, Releases, Feature packages, Contracts...)
 * is not listed: it stays reachable by the same permission through the command search (NAV_GROUPS), and the Admin, finance
 * Settings and Audit log pages through the Settings menu. An entry the person may not open is left out, and a group with none is not shown.
 * `labelKey` and `icon` rename an entry for the sidebar only (Contracts is Finance, as the board draws it).
 */
export interface SidebarSection { id: "top" | "workspace" | "fleet"; labelKey?: MessageKey; items: { to: string; labelKey?: MessageKey; icon?: LucideIcon; alsoActive?: string[] }[] }

/** The pages under the Finance tab bar, which all keep Finance marked in the sidebar. */
const FINANCE_PAGES = ["/finance/payments", "/finance/invoices", "/finance/revenue", EXPENSES_PATH, VENDORS_PATH, "/finance/profit-and-loss"];

export const SIDEBAR_SECTIONS: SidebarSection[] = [
  { id: "top", items: [{ to: "/" }, { to: INBOX_PATH }] },
  {
    id: "workspace",
    labelKey: "nav.group.workspace",
    items: [{ to: "/clients" }, { to: "/crm/leads", icon: LeadsIcon, alsoActive: ["/crm/today", "/crm/follow-ups", "/crm/activity"] }, { to: "/finance/contracts", labelKey: "nav.finance", icon: Landmark, alsoActive: FINANCE_PAGES }, { to: EXPENSES_PATH, labelKey: "nav.finance", icon: Landmark, alsoActive: FINANCE_PAGES }, { to: REPORTS_PATH }],
  },
  { id: "fleet", labelKey: "nav.group.fleet", items: [{ to: "/servers" }, { to: "/deployments", icon: DeploymentsIcon, alsoActive: ["/releases"] }, { to: KHATWA_AI_PATH }] },
];

/** The path of the entry at the bottom of the sidebar above Settings (the audit log has no Settings tab of its own). */
export const AUDIT_PATH = "/audit";

/** An entry of the sidebar: the catalogue entry of its path, with the sidebar's own label when it has one. */
export function sidebarItem(to: string, labelKey?: MessageKey, icon?: LucideIcon, alsoActive?: string[]): NavItem | undefined {
  const item = NAV_ITEMS.find((candidate) => candidate.to === to);
  return item && (labelKey || icon || alsoActive) ? { ...item, labelKey: labelKey ?? item.labelKey, icon: icon ?? item.icon, alsoActive: alsoActive ?? item.alsoActive } : item;
}

/** The sections of the sidebar with the entries this user may open; a section with none is dropped. */
export function visibleSidebar(me: Me): { id: SidebarSection["id"]; labelKey?: MessageKey; items: NavItem[] }[] {
  return SIDEBAR_SECTIONS
    .map((section) => ({
      id: section.id,
      labelKey: section.labelKey,
      // two entries may share a label (Finance: contracts for finance readers, else the expenses): the first one this user may open
      items: visibleNavItems(me, section.items.flatMap(({ to, labelKey, icon, alsoActive }) => sidebarItem(to, labelKey, icon, alsoActive) ?? []))
        .filter((item, index, all) => all.findIndex((other) => other.labelKey === item.labelKey) === index),
    }))
    .filter((section) => section.items.length > 0);
}

/** Every entry, home first, in sidebar order. */
export const NAV_ITEMS: NavItem[] = [HOME_ITEM, ...NAV_GROUPS.flatMap((group) => group.items)];

function canOpen(me: Me, { permission, anyPermission, andAny, allPermissions }: NavItem): boolean {
  return (!permission || hasPermission(me, permission)) &&
    (!anyPermission || anyPermission.some((key) => hasPermission(me, key))) &&
    (!andAny || andAny.some((key) => hasPermission(me, key))) &&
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
 * The pages shown inside the Settings area, in its menu's order: General, the Admin pages (the audit log has its own page, like the
 * CRM's Activity page), the lists, the feature packages, the server lists, the CRM's pipeline and the finance Settings.
 */
export const SETTINGS_PATHS = [SETTINGS_PATH, "/staff", "/roles", SERVER_ACCESS_PATH, LISTS_PATH, "/packages", SERVER_LISTS_PATH, "/pipeline", FINANCE_SETTINGS_PATH, FX_RATES_PATH, EXPENSE_CATEGORIES_PATH, "/audit"];

export function settingsPages(me: Me, groups: NavGroup[] = NAV_GROUPS): NavItem[] {
  const open = visibleNavGroups(me, groups).flatMap((group) => group.items);
  return SETTINGS_PATHS.flatMap((path) => open.filter((item) => item.to === path));
}

/** The group an entry sits in, for the page eyebrow above a title (the longest matching path wins; none for the home page). */
export function groupOfPath(pathname: string, groups: NavGroup[] = NAV_GROUPS): NavGroup | undefined {
  let best: { group: NavGroup; length: number } | undefined;
  for (const group of groups) {
    for (const item of group.items) {
      if ((pathname === item.to || pathname.startsWith(`${item.to}/`)) && (!best || item.to.length > best.length)) best = { group, length: item.to.length };
    }
  }
  return best?.group;
}
