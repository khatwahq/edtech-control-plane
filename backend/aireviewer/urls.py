from django.urls import path

from . import providers_views, views

urlpatterns = [
    path("ai-reviewer/providers/", providers_views.ProviderListView.as_view(), name="ai-reviewer-providers"),
    path("ai-reviewer/providers/<slug:provider>/", providers_views.ProviderView.as_view(), name="ai-reviewer-provider"),
    path(
        "ai-reviewer/providers/<slug:provider>/test/",
        providers_views.ProviderTestView.as_view(),
        name="ai-reviewer-provider-test",
    ),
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
