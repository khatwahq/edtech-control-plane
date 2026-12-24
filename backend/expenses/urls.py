from django.urls import path

from . import ledger_views, views

# No DELETE: a vendor or a category that is no longer used is switched off.
urlpatterns = [
    path("finance/expense-categories/", views.CategoriesView.as_view(), name="expense-categories"),
    path("finance/expense-categories/<uuid:pk>/", views.CategoryView.as_view(), name="expense-category"),
    path("finance/vendors/", views.VendorsView.as_view(), name="expense-vendors"),
    path("finance/vendors/<uuid:pk>/", views.VendorView.as_view(), name="expense-vendor"),
    # the ledger: never changed or deleted; a mistake is undone by a reversal
    path("finance/expenses/", ledger_views.LedgerView.as_view(), name="expenses"),
    path("finance/expenses/<uuid:pk>/", ledger_views.ExpenseView.as_view(), name="expense"),
    path("finance/expenses/<uuid:pk>/reverse/", ledger_views.ExpenseReverseView.as_view(), name="expense-reverse"),
    path("finance/expense-report/", ledger_views.ExpenseReportView.as_view(), name="expense-report"),
]
