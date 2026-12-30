from django.urls import path

from . import (
    charge_views,
    correction_views,
    cost_views,
    hub_money_views,
    invoice_views,
    payment_list,
    payment_receipt_views,
    payment_views,
    revenue_views,
    share_overview_views,
    views,
)

# No DELETE and no PATCH: a contract is never deleted, a version never changed (design/finance.md §1.1).
urlpatterns = [
    path("finance/contracts/", views.ContractListView.as_view(), name="finance-contracts"),
    path("finance/contracts/<uuid:pk>/", views.ContractDetailView.as_view(), name="finance-contract"),
    path("finance/contracts/<uuid:pk>/versions/", views.ContractVersionsView.as_view(), name="finance-versions"),
    path("finance/contracts/<uuid:pk>/end/", views.ContractEndView.as_view(), name="finance-contract-end"),
    # F2: read only; reports arrive on the hooks host (config/urls.py, /hooks/monthly/) and are never changed here
    path("finance/monthly-reports/", views.MonthlyReportListView.as_view(), name="finance-monthly-reports"),
    # the platform's signed sales events (edtech-sales/1): read only, with sales.view; they arrive on /hooks/sales/
    path("finance/sales-events/", views.SalesEventListView.as_view(), name="finance-sales-events"),
    path(
        "finance/sales-reconciliation/",
        views.SalesReconciliationView.as_view(),
        name="finance-sales-reconciliation",
    ),
    path("finance/report-keys/", views.ReportKeyListView.as_view(), name="finance-report-keys"),
    path("finance/report-keys/<uuid:pk>/trust/", views.ReportKeyTrustView.as_view(), name="finance-report-key-trust"),
    path(
        "finance/report-keys/<uuid:pk>/retire/", views.ReportKeyRetireView.as_view(), name="finance-report-key-retire"
    ),
    path(
        "finance/report-keys/<uuid:pk>/revoke/", views.ReportKeyRevokeView.as_view(), name="finance-report-key-revoke"
    ),
    # conflicting monthly reports (FQ12): read with finance.view; resolved with finance.manage too, never deleted
    path("finance/conflicts/", views.ConflictListView.as_view(), name="finance-conflicts"),
    path("finance/conflicts/<uuid:pk>/", views.ConflictDetailView.as_view(), name="finance-conflict"),
    path("finance/conflicts/<uuid:pk>/resolve/", views.ConflictResolveView.as_view(), name="finance-conflict-resolve"),
    # issued invoices whose month has newer numbers (design/finance.md §2.4): a state, closed by a person's decision
    path("finance/corrections/", correction_views.CorrectionListView.as_view(), name="finance-corrections"),
    path(
        "finance/invoices/<uuid:pk>/correction/close/",
        correction_views.CorrectionCloseView.as_view(),
        name="finance-correction-close",
    ),
    # server cost (PR F3): read-only; the cost itself is written by POST /api/servers/<id>/cost/
    path(
        "finance/servers/<uuid:pk>/cost-history/",
        cost_views.ServerCostHistoryView.as_view(),
        name="finance-server-cost-history",
    ),
    path("finance/cost-months/", cost_views.CostMonthsView.as_view(), name="finance-cost-months"),
    # payments (PR F4): never changed or deleted; a mistake is undone by a reversal
    path(
        "finance/clients/<uuid:pk>/payments/",
        payment_views.ClientPaymentsView.as_view(),
        name="finance-client-payments",
    ),
    path("finance/payments/", payment_list.PaymentListView.as_view(), name="finance-payments"),  # over all clients
    # service charges (design/finance.md §4.6): recorded by other apps, billed on the next invoice, reversed once
    path("finance/clients/<uuid:pk>/charges/", charge_views.ClientChargesView.as_view(), name="finance-client-charges"),
    path("finance/charges/<uuid:pk>/reverse/", charge_views.ChargeReverseView.as_view(), name="finance-charge-reverse"),
    # the client's plan (PR F7b): read only, its commission numbers with clients.business_metrics only
    path("finance/clients/<uuid:pk>/plan/", views.ClientPlanView.as_view(), name="finance-client-plan"),
    # the client hub's two money cards: balance of the upfront value, and this month's revenue share; read only
    path("finance/clients/<uuid:pk>/hub-money/", hub_money_views.HubMoneyView.as_view(), name="finance-hub-money"),
    path("finance/payments/<uuid:pk>/", payment_views.PaymentDetailView.as_view(), name="finance-payment"),
    path(
        "finance/payments/<uuid:pk>/reverse/",
        payment_views.PaymentReverseView.as_view(),
        name="finance-payment-reverse",
    ),
    # its receipts: added or marked withdrawn, never replaced or deleted
    path(
        "finance/payments/<uuid:pk>/receipts/",
        payment_receipt_views.PaymentReceiptsView.as_view(),
        name="payment-receipts",
    ),
    path(
        "finance/payments/<uuid:pk>/receipts/<uuid:receipt_id>/",
        payment_receipt_views.PaymentReceiptView.as_view(),
        name="payment-receipt",
    ),
    path(
        "finance/payments/<uuid:pk>/receipts/<uuid:receipt_id>/withdraw/",
        payment_receipt_views.PaymentReceiptWithdrawView.as_view(),
        name="payment-receipt-withdraw",
    ),
    # which service it is for: a newer tag corrects an older one; the payment itself never changes
    path(
        "finance/payments/<uuid:pk>/service/",
        payment_views.PaymentServiceView.as_view(),
        name="finance-payment-service",
    ),
    path(
        "finance/payments/<uuid:pk>/purpose/",
        payment_views.PaymentPurposeView.as_view(),
        name="finance-payment-purpose",
    ),
    # which invoices it pays (design/finance.md §1.9): append-only rows, always a person's act
    path(
        "finance/payments/<uuid:pk>/allocations/",
        payment_views.PaymentAllocateView.as_view(),
        name="finance-payment-allocate",
    ),
    path(
        "finance/allocations/<uuid:pk>/cancel/",
        payment_views.AllocationCancelView.as_view(),
        name="finance-allocation-cancel",
    ),
    path(
        "finance/clients/<uuid:pk>/currencies/",
        payment_views.ClientCurrenciesView.as_view(),
        name="finance-client-currencies",
    ),
    path(
        "finance/clients/<uuid:pk>/open-invoices/",
        payment_views.OpenInvoicesView.as_view(),
        name="finance-client-open-invoices",
    ),
    # Settings and invoices (PR F5a): an issued invoice is never changed or deleted; a void keeps its number
    path("finance/settings/", invoice_views.SettingsView.as_view(), name="finance-settings"),
    path("finance/invoices/", invoice_views.InvoiceListView.as_view(), name="finance-invoices"),
    path("finance/invoices/<uuid:pk>/", invoice_views.InvoiceDetailView.as_view(), name="finance-invoice"),
    path(
        "finance/invoices/<uuid:pk>/rebuild/",
        invoice_views.InvoiceRebuildView.as_view(),
        name="finance-invoice-rebuild",
    ),
    path(
        "finance/invoices/<uuid:pk>/adjustments/",
        invoice_views.InvoiceAdjustView.as_view(),
        name="finance-invoice-adjustments",
    ),
    path("finance/invoices/<uuid:pk>/issue/", invoice_views.InvoiceIssueView.as_view(), name="finance-invoice-issue"),
    path("finance/invoices/<uuid:pk>/void/", invoice_views.InvoiceVoidView.as_view(), name="finance-invoice-void"),
    path(
        "finance/invoices/<uuid:pk>/credit-notes/",
        invoice_views.InvoiceCreditView.as_view(),
        name="finance-invoice-credit-notes",
    ),
    # delivery (PR F9): the email's body is the invoice; each send is recorded, never changed
    path(
        "finance/invoices/<uuid:pk>/recipients/",
        invoice_views.InvoiceRecipientsView.as_view(),
        name="finance-invoice-recipients",
    ),
    path("finance/invoices/<uuid:pk>/send/", invoice_views.InvoiceSendView.as_view(), name="finance-invoice-send"),
    # the suspension proposal (PR F6): only ever set aside by an Owner; nothing here suspends a client
    path(
        "finance/suspension-proposals/<uuid:pk>/dismiss/",
        invoice_views.ProposalDismissView.as_view(),
        name="finance-proposal-dismiss",
    ),
    # the Finance page: its cards, and our share of the clients' sales per month; read only
    path("finance/overview/", share_overview_views.FinanceOverviewView.as_view(), name="finance-overview"),
    path("finance/revenue-share/", share_overview_views.RevenueShareView.as_view(), name="finance-revenue-share"),
    # the revenue dashboard (PR F8): read-only; the monthly exchange rates: append-only, a new rate replaces the old
    path("finance/revenue/", revenue_views.RevenueView.as_view(), name="finance-revenue"),
    path("finance/fx-rates/", revenue_views.FxRatesView.as_view(), name="finance-fx-rates"),
]
