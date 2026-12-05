from django.urls import path

from . import views

# No route opens, resolves or deletes an alert: the code that watches a condition does that.
urlpatterns = [
    path("alerts/", views.AlertListView.as_view(), name="alerts-list"),
    path("alerts/<uuid:pk>/", views.AlertDetailView.as_view(), name="alerts-detail"),
    path("alerts/<uuid:pk>/acknowledge/", views.AcknowledgeView.as_view(), name="alerts-acknowledge"),
]
