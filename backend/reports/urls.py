from django.urls import path

from . import views

urlpatterns = [
    path("reports/money/", views.MoneyView.as_view(), name="reports-money"),
    path("reports/client-health/", views.ClientHealthView.as_view(), name="reports-client-health"),
    path("reports/khatwa-ai/", views.KhatwaAiView.as_view(), name="reports-khatwa-ai"),
]
