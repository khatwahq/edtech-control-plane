from django.urls import path

from . import clients_tab_views, money_views, providers_views, service_settings_views, views, wallets_views

urlpatterns = [
    path("ai-reviewer/providers/", providers_views.ProviderListView.as_view(), name="ai-reviewer-providers"),
    path("ai-reviewer/providers/<slug:provider>/", providers_views.ProviderView.as_view(), name="ai-reviewer-provider"),
    path(
        "ai-reviewer/providers/<slug:provider>/test/",
        providers_views.ProviderTestView.as_view(),
        name="ai-reviewer-provider-test",
    ),
    path("ai-reviewer/wallets/", wallets_views.WalletListView.as_view(), name="ai-reviewer-wallets"),
    path(
        "ai-reviewer/wallets/<slug:provider>/entries/",
        wallets_views.WalletEntriesView.as_view(),
        name="ai-reviewer-wallet-entries",
    ),
    path(
        "ai-reviewer/wallets/<slug:provider>/topups/",
        wallets_views.TopUpView.as_view(),
        name="ai-reviewer-wallet-topups",
    ),
    path(
        "ai-reviewer/wallets/<slug:provider>/reconcile/",
        wallets_views.ReconcileView.as_view(),
        name="ai-reviewer-wallet-reconcile",
    ),
    path("ai-reviewer/money/", money_views.MoneyView.as_view(), name="ai-reviewer-money"),
    path("ai-reviewer/settings/", money_views.SettingsView.as_view(), name="ai-reviewer-settings"),
    path(
        "ai-reviewer/service-settings/",
        service_settings_views.ServiceSettingsView.as_view(),
        name="ai-reviewer-service-settings",
    ),
    path(
        "ai-reviewer/service-settings/history/",
        service_settings_views.ServiceSettingsHistoryView.as_view(),
        name="ai-reviewer-service-settings-history",
    ),
    path("ai-reviewer/tenants/", views.TenantListView.as_view(), name="ai-reviewer-tenants"),
    path("ai-reviewer/clients/<uuid:pk>/", views.ClientView.as_view(), name="ai-reviewer-client"),
    path("ai-reviewer/clients/<uuid:pk>/keys/", views.ClientKeysView.as_view(), name="ai-reviewer-keys"),
    path(
        "ai-reviewer/clients/<uuid:pk>/keys/<uuid:key_id>/revoke/",
        views.ClientKeyRevokeView.as_view(),
        name="ai-reviewer-key-revoke",
    ),
    path("ai-reviewer/overview/", clients_tab_views.OverviewView.as_view(), name="ai-reviewer-overview"),
    path("ai-reviewer/clients/<uuid:pk>/plan/", clients_tab_views.ClientPlanView.as_view(), name="ai-reviewer-plan"),
    path("ai-reviewer/clients/<uuid:pk>/packs/", clients_tab_views.ClientPacksView.as_view(), name="ai-reviewer-packs"),
    path(
        "ai-reviewer/extra-requests/",
        clients_tab_views.ExtraRequestListView.as_view(),
        name="ai-reviewer-extra-requests",
    ),
    path(
        "ai-reviewer/extra-requests/<uuid:pk>/approve/",
        clients_tab_views.ExtraRequestDecisionView.as_view(decision="approve"),
        name="ai-reviewer-extra-approve",
    ),
    path(
        "ai-reviewer/extra-requests/<uuid:pk>/reject/",
        clients_tab_views.ExtraRequestDecisionView.as_view(decision="reject"),
        name="ai-reviewer-extra-reject",
    ),
]
