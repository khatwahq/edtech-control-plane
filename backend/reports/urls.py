from django.urls import path

from . import views

urlpatterns = [path("reports/money/", views.MoneyView.as_view(), name="reports-money")]
