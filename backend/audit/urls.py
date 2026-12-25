from django.urls import path

from . import views

urlpatterns = [
    path("audit/", views.AuditEventListView.as_view(), name="audit-events"),
    path("audit/actions/", views.AuditActionListView.as_view(), name="audit-actions"),
]
