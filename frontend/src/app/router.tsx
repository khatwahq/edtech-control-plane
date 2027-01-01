import { Navigate, type RouteObject } from "react-router";

import {
  aiReaders, alertPageReaders, auditReaders, brandEditors, onboardReaders, businessReaders, clientFinanceReaders, clientReaders, crmReaders, deployReaders, expenseReaders, financeReaders, listReaders, paymentReaders, packageManagers, serverListManagers,
  pipelineReaders,
  releaseReaders, revenueReaders,
  roleReaders, serverAccessKeepers, serverReaders, staffReaders,
} from "@/components/layout/navigation";
import { AppShell } from "@/components/layout/AppShell";
import { AccountPage } from "@/features/account/AccountPage";
import { AlertsPage } from "@/features/alerts/AlertsPage";
import { InboxPage } from "@/features/inbox/InboxPage";
import { AuditPage } from "@/features/audit/AuditPage";
import { ServerAccessPage } from "@/features/server-access/ServerAccessPage";
import { BusinessPage, ClientBusinessPage } from "@/features/business/BusinessPage";
import { EnrolPage } from "@/features/auth/EnrolPage";
import { ForgotPasswordPage } from "@/features/auth/ForgotPasswordPage";
import { LoginPage } from "@/features/auth/LoginPage";
import { ResetPasswordPage } from "@/features/auth/ResetPasswordPage";
import { RequireAuth } from "@/features/auth/RequireAuth";
import { RequirePermission } from "@/features/auth/RequirePermission";
import { LegacyCrmRedirect } from "@/features/crm/LegacyCrmRedirect";
import { CrmActivityPage } from "@/features/crm/CrmActivityPage";
import { FollowUpsPage } from "@/features/crm/FollowUpsPage";
import { SalesTodayPage } from "@/features/crm/SalesTodayPage";
import { PipelineSettingsPage } from "@/features/crm/PipelineSettingsPage";
import { ProspectPage } from "@/features/crm/ProspectPage";
import { ProspectsPage } from "@/features/crm/ProspectsPage";
import { DeploymentPage } from "@/features/deployments/DeploymentPage";
import { DeploymentsPage } from "@/features/deployments/DeploymentsPage";
import { ClientFinanceRoute } from "@/features/finance/ClientFinanceRoute";
import { ContractsPage } from "@/features/finance/page/ContractsPage";
import { InvoicesPage } from "@/features/finance/page/InvoicesPage";
import { PaymentsPage } from "@/features/finance/page/PaymentsPage";
import { RevenueRoute } from "@/features/finance/page/RevenueSharePage";
import { FinanceSettingsPage } from "@/features/finance/FinanceSettingsPage";
import { FxRatesPage } from "@/features/finance/FxRatesPage";
import { RevenuePage } from "@/features/finance/RevenuePage";
import { ExpenseCategoriesPage } from "@/features/finance/expenses/ExpenseCategoriesPage";
import { ExpenseDetailPage } from "@/features/finance/expenses/ExpenseDetailPage";
import { ExpensesPage } from "@/features/finance/expenses/ExpensesPage";
import { ProfitLossPage } from "@/features/finance/expenses/ProfitLossPage";
import { AiReportPage } from "@/features/reports/ai/AiReportPage";
import { CrmActivityReportPage } from "@/features/reports/crm/CrmActivityReportPage";
import { OperationsReportPage } from "@/features/reports/operations/OperationsReportPage";
import { SalesReportPage } from "@/features/reports/sales/SalesReportPage";
import { ReportsIndex } from "@/features/reports/ReportsIndex";
import { HealthReportPage } from "@/features/reports/health/HealthReportPage";
import { MoneyReportPage } from "@/features/reports/money/MoneyReportPage";
import { ReportsOverviewPage } from "@/features/reports/overview/OverviewPage";
import { VendorsPage } from "@/features/finance/expenses/VendorsPage";
import { ClientHubPage } from "@/features/fleet/hub/ClientHubPage";
import { ClientsPage } from "@/features/fleet/ClientsPage";
import { BrandEditPage } from "@/features/onboarding/BrandEditPage";
import { OnboardingListPage } from "@/features/onboarding/OnboardingListPage";
import { OnboardingPage } from "@/features/onboarding/OnboardingPage";
import { KhatwaAiPage } from "@/features/khatwa-ai/KhatwaAiPage";
import { ListsPage } from "@/features/lists/ListsPage";
import { ServersPage } from "@/features/fleet/ServersPage";
import { CatalogsPage } from "@/features/catalogs/CatalogsPage";
import { PackageEditorPage } from "@/features/packages/PackageEditorPage";
import { PackagesPage } from "@/features/packages/PackagesPage";
import { ConflictPage } from "@/features/finance/ConflictPage";
import { FleetStatusPage } from "@/features/status/FleetStatusPage";
import { ServerStatusPage } from "@/features/status/ServerStatusPage";
import { GeneralPage } from "@/features/settings/GeneralPage";
import { RolesPage } from "@/features/rbac/RolesPage";
import { ReleasesPage } from "@/features/releases/ReleasesPage";
import { StaffPage } from "@/features/rbac/StaffPage";
import { DesignSheetPage } from "@/pages/DesignSheetPage";
import { DesignV2Page } from "@/pages/DesignV2Page";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { TodayPage } from "@/features/today/TodayPage";
import { RouteErrorPage } from "@/pages/RouteErrorPage";

export const routes: RouteObject[] = [
  { path: "/login", element: <LoginPage />, errorElement: <RouteErrorPage /> },
  { path: "/enrol", element: <EnrolPage />, errorElement: <RouteErrorPage /> },
  { path: "/forgot-password", element: <ForgotPasswordPage />, errorElement: <RouteErrorPage /> },
  { path: "/reset-password", element: <ResetPasswordPage />, errorElement: <RouteErrorPage /> },
  {
    element: <RequireAuth />,
    errorElement: <RouteErrorPage />,
    children: [
      {
        element: <AppShell />,
        children: [
          {
            // Inside the shell: a page that throws shows the error page there, the sidebar and header stay.
            errorElement: <RouteErrorPage />,
            children: [
              // the page after sign-in: the staff's daily work
              { index: true, element: <TodayPage /> },
              { path: "overview", element: <Navigate to="/" replace /> },
              { path: "account", element: <AccountPage /> },
              // the v3 building blocks on one page, for reviewing both languages and both themes (no data, no permission)
              { path: "design", element: <DesignSheetPage /> },
              // the Panel v2 design boards, on their own page so they are not mixed with the v3 sheet
              { path: "design/v2", element: <DesignV2Page /> },
              { path: "account/security", element: <Navigate to="/account" replace /> },
              // Operations
              { path: "clients", element: <RequirePermission anyOf={clientReaders}><ClientsPage /></RequirePermission> },
              // a client's own page (panel v2 hub; an alert's link, PR F6): clients.view or clients.manage, as the API asks
              { path: "clients/:clientId", element: <RequirePermission anyOf={clientReaders}><ClientHubPage /></RequirePermission> },
              // a client's brand edit (W-2): clients.brand.edit, as the API asks
              { path: "clients/:clientId/brand", element: <RequirePermission anyOf={brandEditors}><BrandEditPage /></RequirePermission> },
              // the onboarding wizard (W-1): clients.onboard, as the API asks
              { path: "onboarding", element: <RequirePermission anyOf={onboardReaders}><OnboardingListPage /></RequirePermission> },
              { path: "onboarding/:onboardingId", element: <RequirePermission anyOf={onboardReaders}><OnboardingPage /></RequirePermission> },
              { path: "servers", element: <RequirePermission anyOf={serverReaders}><ServersPage /></RequirePermission> },
              { path: "fleet/status", element: <RequirePermission anyOf={serverReaders}><FleetStatusPage /></RequirePermission> },
              { path: "fleet/servers/:id/status", element: <RequirePermission anyOf={serverReaders}><ServerStatusPage /></RequirePermission> },
              { path: "releases", element: <RequirePermission anyOf={releaseReaders}><ReleasesPage /></RequirePermission> },
              // the deploy screens (PR 3g): a deploy permission and a client reader, as the API asks
              { path: "deployments", element: <RequirePermission anyOf={deployReaders}><RequirePermission anyOf={clientReaders}><DeploymentsPage /></RequirePermission></RequirePermission> },
              { path: "deployments/:id", element: <RequirePermission anyOf={deployReaders}><RequirePermission anyOf={clientReaders}><DeploymentPage /></RequirePermission></RequirePermission> },
              // the Inbox (Screen 26): my messages, and beside them every alert
              { path: "inbox", element: <RequirePermission anyOf={alertPageReaders}><InboxPage /></RequirePermission> },
              // the AI Speaking Reviewer: aireviewer.view, as the API asks
              { path: "khatwa-ai", element: <RequirePermission anyOf={aiReaders}><KhatwaAiPage /></RequirePermission> },
              { path: "alerts", element: <RequirePermission anyOf={alertPageReaders}><AlertsPage /></RequirePermission> },
              // Business (decision 21): clients.business_metrics only, no server or client permission needed
              { path: "business", element: <RequirePermission anyOf={businessReaders}><BusinessPage /></RequirePermission> },
              // the sales CRM (phase 4): crm.view or crm.manage, as the API asks
              { path: "crm/leads", element: <RequirePermission anyOf={crmReaders}><ProspectsPage /></RequirePermission> },
              { path: "crm/leads/:id", element: <RequirePermission anyOf={crmReaders}><ProspectPage /></RequirePermission> },
              { path: "crm/follow-ups", element: <RequirePermission anyOf={crmReaders}><FollowUpsPage /></RequirePermission> },
              { path: "crm/today", element: <RequirePermission anyOf={crmReaders}><SalesTodayPage /></RequirePermission> },
              { path: "crm/activity", element: <RequirePermission anyOf={crmReaders}><CrmActivityPage /></RequirePermission> },
              // the old "Prospects" paths (before the rename to Leads): old links and bookmarks still land
              { path: "crm", element: <LegacyCrmRedirect /> },
              { path: "crm/:id", element: <LegacyCrmRedirect /> },
              // a conflicting monthly report (FQ12): finance.view itself, as the API asks; reached from its alert's link
              { path: "finance/conflicts/:id", element: <RequirePermission permission="finance.view"><ConflictPage /></RequirePermission> },
              { path: "lists", element: <RequirePermission anyOf={listReaders}><ListsPage /></RequirePermission> },
              { path: "catalogs", element: <RequirePermission anyOf={serverListManagers}><CatalogsPage /></RequirePermission> },
              { path: "settings", element: <GeneralPage /> },
              { path: "finance/settings", element: <RequirePermission anyOf={financeReaders}><FinanceSettingsPage /></RequirePermission> },
              { path: "finance/rates", element: <RequirePermission anyOf={financeReaders}><FxRatesPage /></RequirePermission> },
              { path: "roles", element: <RequirePermission anyOf={roleReaders}><RolesPage /></RequirePermission> },
              { path: "staff", element: <RequirePermission anyOf={staffReaders}><StaffPage /></RequirePermission> },
              { path: "packages", element: <RequirePermission anyOf={packageManagers}><PackagesPage /></RequirePermission> },
              { path: "packages/:id", element: <RequirePermission anyOf={packageManagers}><PackageEditorPage /></RequirePermission> },
              {
                path: "clients/:clientId/business",
                element: <RequirePermission anyOf={businessReaders}><ClientBusinessPage /></RequirePermission>,
              },
              // Finance (F5b): finance.view or finance.manage, as the API asks; no client permission needed
              { path: "finance/contracts", element: <RequirePermission anyOf={financeReaders}><ContractsPage /></RequirePermission> },
              { path: "finance/payments", element: <RequirePermission anyOf={paymentReaders}><PaymentsPage /></RequirePermission> },
              { path: "finance/invoices", element: <RequirePermission anyOf={financeReaders}><InvoicesPage /></RequirePermission> },
              // someone who reads clients goes to the client's Money tab (panel v2); a finance role alone keeps this page.
              // a client's finance page (F7a: Contract, Invoices, Payments; ?tab=), kept at F5b's address so its links
              // still land: a reader of any tab (finance.record_payment reads Payments alone)
              {
                path: "finance/contracts/:clientId",
                element: <RequirePermission anyOf={clientFinanceReaders}><ClientFinanceRoute /></RequirePermission>,
              },
              // our share of each client's sales (finance.view; the API hides the amounts without sales.view and business metrics),
              // and the monthly revenue, cost and margin (PR F8): finance.revenue AND clients.business_metrics, as the API asks
              { path: "finance/revenue", element: <RevenueRoute /> },
              { path: "finance/revenue/by-month", element: <RequirePermission allOf={revenueReaders}><RevenuePage /></RequirePermission> },
              // expenses (backend finance.expenses.view / .manage): the ledger, one expense, the vendors and the profit and loss
              { path: "reports", element: <ReportsIndex /> },
              { path: "reports/overview", element: <RequirePermission permission="clients.business_metrics"><ReportsOverviewPage /></RequirePermission> },
              { path: "reports/client-health", element: <RequirePermission allOf={["clients.business_metrics", "finance.view"]}><HealthReportPage /></RequirePermission> },
              { path: "reports/khatwa-ai", element: <RequirePermission allOf={["clients.business_metrics", "aireviewer.view", "aireviewer.costs"]}><AiReportPage /></RequirePermission> },
              { path: "reports/sales", element: <RequirePermission anyOf={crmReaders}><SalesReportPage /></RequirePermission> },
              { path: "reports/crm-activity", element: <RequirePermission anyOf={crmReaders}><CrmActivityReportPage /></RequirePermission> },
              { path: "reports/operations", element: <RequirePermission anyOf={serverReaders}><OperationsReportPage /></RequirePermission> },
              { path: "reports/money", element: <RequirePermission allOf={revenueReaders}><RequirePermission anyOf={expenseReaders}><MoneyReportPage /></RequirePermission></RequirePermission> },
              { path: "finance/expenses", element: <RequirePermission anyOf={expenseReaders}><ExpensesPage /></RequirePermission> },
              { path: "finance/expenses/:expenseId", element: <RequirePermission anyOf={expenseReaders}><ExpenseDetailPage /></RequirePermission> },
              { path: "finance/vendors", element: <RequirePermission anyOf={expenseReaders}><VendorsPage /></RequirePermission> },
              { path: "finance/profit-and-loss", element: <RequirePermission allOf={revenueReaders}><RequirePermission anyOf={expenseReaders}><ProfitLossPage /></RequirePermission></RequirePermission> },
              // the CRM's pipeline: read by CRM readers, edited with pipeline.configure only
              { path: "pipeline", element: <RequirePermission anyOf={pipelineReaders}><PipelineSettingsPage /></RequirePermission> },
              { path: "finance/expense-categories", element: <RequirePermission anyOf={expenseReaders}><ExpenseCategoriesPage /></RequirePermission> },
              // the SSH keys of the people who can log in to the servers: under Team
              { path: "server-access", element: <RequirePermission anyOf={serverAccessKeepers}><ServerAccessPage /></RequirePermission> },
              // the audit log: the last tab of Settings
              { path: "audit", element: <RequirePermission anyOf={auditReaders}><AuditPage /></RequirePermission> },
              { path: "*", element: <NotFoundPage /> },
            ],
          },
        ],
      },
    ],
  },
];
