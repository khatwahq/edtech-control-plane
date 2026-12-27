import { hasPermission } from "@/features/auth/permissions";
import { expenseReaders, revenueReaders } from "@/components/layout/navigation";
import type { Me } from "@/lib/api/api";

export const OVERVIEW_REPORT_PATH = "/reports/overview";
export const MONEY_REPORT_PATH = "/reports/money";
export const AI_REPORT_PATH = "/reports/khatwa-ai";
export const SALES_REPORT_PATH = "/reports/sales";
export const CRM_ACTIVITY_REPORT_PATH = "/reports/crm-activity";
export const OPERATIONS_REPORT_PATH = "/reports/operations";
export const HEALTH_REPORT_PATH = "/reports/client-health";

export interface ReportTab {
  id: "overview" | "money" | "health" | "learning" | "khatwa-ai" | "sales" | "crm-activity" | "operations" | "library";
  /** The board text key (i18n/designBoardsReports.ts). */
  label: string;
  /** Left out while the page is not built: the tab is drawn, disabled, as "Soon". */
  to?: string;
  /** Who the server answers. UI only: it checks every request itself. */
  open: (me: Me) => boolean;
}

const every = (...keys: string[]) => (me: Me) => keys.every((key) => hasPermission(me, key));
const any = (...keys: string[]) => (me: Me) => keys.some((key) => hasPermission(me, key));

/** The tabs of the Reports section in the board's order (Screens 75 to 84). */
export const REPORT_TABS: ReportTab[] = [
  { id: "overview", label: "Overview · report", to: OVERVIEW_REPORT_PATH, open: every("clients.business_metrics") },
  { id: "money", label: "Money · report", to: MONEY_REPORT_PATH, open: (me) => every(...revenueReaders)(me) && any(...expenseReaders)(me) },
  { id: "health", label: "Client health", to: HEALTH_REPORT_PATH, open: every("clients.business_metrics", "finance.view") },
  { id: "learning", label: "Students and learning", open: every("clients.business_metrics") },
  { id: "khatwa-ai", label: "Khatwa AI", to: AI_REPORT_PATH, open: every("clients.business_metrics", "aireviewer.view", "aireviewer.costs") },
  { id: "sales", label: "CRM sales", to: SALES_REPORT_PATH, open: any("crm.view", "crm.manage") },
  { id: "crm-activity", label: "CRM follow-up", to: CRM_ACTIVITY_REPORT_PATH, open: any("crm.view", "crm.manage") },
  { id: "operations", label: "Operations · report", to: OPERATIONS_REPORT_PATH, open: any("servers.view", "servers.manage", "servers.set_host_key") },
  { id: "library", label: "All reports", open: every("clients.business_metrics") },
];
