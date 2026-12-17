from django.urls import path

from . import cost_views, invoice_views, payment_views, revenue_views, views

# No DELETE and no PATCH: a contract is never deleted, a version never changed (design/finance.md §1.1).
urlpatterns = [
    path("finance/contracts/", views.ContractListView.as_view(), name="finance-contracts"),
    path("finance/contracts/<uuid:pk>/", views.ContractDetailView.as_view(), name="finance-contract"),
    path("finance/contracts/<uuid:pk>/versions/", views.ContractVersionsView.as_view(), name="finance-versions"),
    path("finance/contracts/<uuid:pk>/end/", views.ContractEndView.as_view(), name="finance-contract-end"),
    # F2: read only; reports arrive on the hooks host (config/urls.py, /hooks/monthly/) and are never changed here
    path("finance/monthly-reports/", views.MonthlyReportListView.as_view(), name="finance-monthly-reports"),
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
    # the client's plan (PR F7b): read only, its commission numbers with clients.business_metrics only
    path("finance/clients/<uuid:pk>/plan/", views.ClientPlanView.as_view(), name="finance-client-plan"),
    path("finance/payments/<uuid:pk>/", payment_views.PaymentDetailView.as_view(), name="finance-payment"),
    path(
        "finance/payments/<uuid:pk>/reverse/",
        payment_views.PaymentReverseView.as_view(),
        name="finance-payment-reverse",
    ),
    # which invoice a payment pays (PR F4b): its own append-only record, ended by an unlink, never deleted
    path("finance/payments/<uuid:pk>/link/", payment_views.PaymentLinkView.as_view(), name="finance-payment-link"),
    path(
        "finance/payments/<uuid:pk>/unlink/", payment_views.PaymentUnlinkView.as_view(), name="finance-payment-unlink"
    ),
    path(
        "finance/payments/<uuid:pk>/invoice-options/",
        payment_views.PaymentInvoiceOptionsView.as_view(),
        name="finance-payment-invoice-options",
    ),
    path(
        "finance/invoices/<uuid:pk>/payment-options/",
        invoice_views.InvoicePaymentOptionsView.as_view(),
        name="finance-invoice-payment-options",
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
    # the revenue dashboard (PR F8): read-only; the monthly exchange rates: append-only, a new rate replaces the old
    path("finance/revenue/", revenue_views.RevenueView.as_view(), name="finance-revenue"),
    path("finance/fx-rates/", revenue_views.FxRatesView.as_view(), name="finance-fx-rates"),
]
