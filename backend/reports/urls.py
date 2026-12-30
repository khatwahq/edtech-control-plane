from django.urls import path

from . import library_views, views

urlpatterns = [
    path("reports/library/", library_views.LibraryView.as_view(), name="reports-library"),
    path("reports/overview/", views.OverviewView.as_view(), name="reports-overview"),
    path("reports/money/", views.MoneyView.as_view(), name="reports-money"),
    path("reports/client-health/", views.ClientHealthView.as_view(), name="reports-client-health"),
    path("reports/khatwa-ai/", views.KhatwaAiView.as_view(), name="reports-khatwa-ai"),
    path("reports/operations/", views.OperationsView.as_view(), name="reports-operations"),
    path("reports/sales/", views.SalesView.as_view(), name="reports-sales"),
    path("reports/crm-activity/", views.CrmActivityView.as_view(), name="reports-crm-activity"),
]
