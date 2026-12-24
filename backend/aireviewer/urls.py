from django.urls import path

from . import money_views, views

urlpatterns = [
    path("ai-reviewer/money/", money_views.MoneyView.as_view(), name="ai-reviewer-money"),
    path("ai-reviewer/settings/", money_views.SettingsView.as_view(), name="ai-reviewer-settings"),
    path("ai-reviewer/tenants/", views.TenantListView.as_view(), name="ai-reviewer-tenants"),
    path("ai-reviewer/clients/<uuid:pk>/", views.ClientView.as_view(), name="ai-reviewer-client"),
    path("ai-reviewer/clients/<uuid:pk>/keys/", views.ClientKeysView.as_view(), name="ai-reviewer-keys"),
    path(
        "ai-reviewer/clients/<uuid:pk>/keys/<uuid:key_id>/revoke/",
        views.ClientKeyRevokeView.as_view(),
        name="ai-reviewer-key-revoke",
    ),
    path("ai-reviewer/extra-requests/", views.ExtraRequestListView.as_view(), name="ai-reviewer-extra-requests"),
    path(
        "ai-reviewer/extra-requests/<uuid:pk>/approve/",
        views.ExtraRequestDecisionView.as_view(decision="approve"),
        name="ai-reviewer-extra-approve",
    ),
    path(
        "ai-reviewer/extra-requests/<uuid:pk>/reject/",
        views.ExtraRequestDecisionView.as_view(decision="reject"),
        name="ai-reviewer-extra-reject",
    ),
]
