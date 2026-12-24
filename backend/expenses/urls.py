from django.urls import path

from . import ledger_views, partner_views, receipt_views, views

# No DELETE: a vendor or a category that is no longer used is switched off.
urlpatterns = [
    path("finance/expense-categories/", views.CategoriesView.as_view(), name="expense-categories"),
    path("finance/expense-categories/<uuid:pk>/", views.CategoryView.as_view(), name="expense-category"),
    path("finance/vendors/", views.VendorsView.as_view(), name="expense-vendors"),
    path("finance/vendors/<uuid:pk>/", views.VendorView.as_view(), name="expense-vendor"),
    path("finance/vendors/due/", views.VendorsDueView.as_view(), name="expense-vendors-due"),
    path("finance/vendor-owners/", views.VendorOwnersView.as_view(), name="expense-vendor-owners"),
    # the ledger: never changed or deleted; a mistake is undone by a reversal
    path("finance/expenses/", ledger_views.LedgerView.as_view(), name="expenses"),
    path("finance/expenses/<uuid:pk>/", ledger_views.ExpenseView.as_view(), name="expense"),
    path("finance/expenses/<uuid:pk>/reverse/", ledger_views.ExpenseReverseView.as_view(), name="expense-reverse"),
    # receipts: added or marked withdrawn, never replaced or deleted
    path("finance/expenses/<uuid:pk>/receipts/", receipt_views.ReceiptsView.as_view(), name="expense-receipts"),
    path(
        "finance/expenses/<uuid:pk>/receipts/<uuid:receipt_id>/",
        receipt_views.ReceiptView.as_view(),
        name="expense-receipt",
    ),
    path(
        "finance/expenses/<uuid:pk>/receipts/<uuid:receipt_id>/withdraw/",
        receipt_views.ReceiptWithdrawView.as_view(),
        name="expense-receipt-withdraw",
    ),
    path("finance/expense-report/", ledger_views.ExpenseReportView.as_view(), name="expense-report"),
    # money received from clients (finance) against the ledger (docs/design/profit-and-loss.md)
    path("finance/profit-and-loss/", ledger_views.ProfitAndLossView.as_view(), name="profit-and-loss"),
    # the partners: never revenue, an expense or a payment (docs/design/partners.md)
    path("finance/partners/", partner_views.PartnersView.as_view(), name="partners"),
    path("finance/partners/<uuid:pk>/", partner_views.PartnerView.as_view(), name="partner"),
    path("finance/partner-shares/", partner_views.SharesView.as_view(), name="partner-shares"),
    path("finance/partner-entries/", partner_views.EntriesView.as_view(), name="partner-entries"),
    path("finance/partner-entries/<uuid:pk>/", partner_views.EntryView.as_view(), name="partner-entry"),
    path(
        "finance/partner-entries/<uuid:pk>/reverse/",
        partner_views.EntryReverseView.as_view(),
        name="partner-entry-reverse",
    ),
    path("finance/partner-balances/", partner_views.BalancesView.as_view(), name="partner-balances"),
]
