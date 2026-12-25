from django.urls import path

from . import views

urlpatterns = [
    path("clients/summary/", views.ClientSummaryView.as_view(), name="clientlist-summary"),
    path("clients/counts/", views.ClientCountsView.as_view(), name="clientlist-counts"),
]
