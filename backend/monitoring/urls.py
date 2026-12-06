from django.urls import path

from . import views

urlpatterns = [
    path("servers/<uuid:pk>/report-tokens/", views.TokenListView.as_view(), name="report-tokens"),
    path("servers/<uuid:pk>/report-tokens/issue/", views.TokenIssueView.as_view(), name="report-token-issue"),
    path("servers/<uuid:pk>/report-tokens/rotate/", views.TokenRotateView.as_view(), name="report-token-rotate"),
    path("servers/<uuid:pk>/report-tokens/revoke/", views.TokenRevokeView.as_view(), name="report-token-revoke"),
]
