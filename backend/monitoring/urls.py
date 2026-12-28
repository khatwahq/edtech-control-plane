from django.urls import path

from . import client_health, hub_students, server_page_views, views

urlpatterns = [
    path("provider/instances/", views.ProviderInstancesView.as_view(), name="provider-instances"),
    path("provider/refresh/", views.ProviderRefreshView.as_view(), name="provider-refresh"),
    path("servers/<uuid:pk>/provider/", views.ServerProviderView.as_view(), name="server-provider"),
    path("servers/<uuid:pk>/report-tokens/", views.TokenListView.as_view(), name="report-tokens"),
    path("servers/<uuid:pk>/report-tokens/issue/", views.TokenIssueView.as_view(), name="report-token-issue"),
    path("servers/<uuid:pk>/report-tokens/rotate/", views.TokenRotateView.as_view(), name="report-token-rotate"),
    path("servers/<uuid:pk>/report-tokens/revoke/", views.TokenRevokeView.as_view(), name="report-token-revoke"),
    path("business/overview/", views.CompanyBusinessView.as_view(), name="business-overview"),
    path("business/clients/", views.BusinessClientsView.as_view(), name="business-clients"),
    path("clients/<uuid:pk>/business/", views.ClientBusinessView.as_view(), name="client-business"),
    path("clients/<uuid:pk>/students/", hub_students.ClientStudentsView.as_view(), name="client-students"),
    path("monitoring/limits/", views.FleetLimitsView.as_view(), name="limits"),
    path("monitoring/limits/<slug:key>/", views.FleetLimitView.as_view(), name="limit"),
    path("servers/<uuid:pk>/limits/", views.ServerLimitsView.as_view(), name="server-limits"),
    path("servers/<uuid:pk>/limits/<slug:key>/", views.ServerLimitView.as_view(), name="server-limit"),
    path("clients/<uuid:pk>/health/", client_health.ClientHealthView.as_view(), name="client-health"),
    path("monitoring/fleet/", views.FleetStatusView.as_view(), name="fleet-status"),
    path("servers/<uuid:pk>/page/", server_page_views.ServerPageView.as_view(), name="server-page"),
    path(
        "servers/<uuid:pk>/page/backups/",
        server_page_views.ServerPageBackupsView.as_view(),
        name="server-page-backups",
    ),
    path(
        "servers/<uuid:pk>/page/metrics/",
        server_page_views.ServerPageMetricsView.as_view(),
        name="server-page-metrics",
    ),
    path("servers/<uuid:pk>/page/alerts/", server_page_views.ServerPageAlertsView.as_view(), name="server-page-alerts"),
    path(
        "servers/<uuid:pk>/page/activity/",
        server_page_views.ServerPageActivityView.as_view(),
        name="server-page-activity",
    ),
    path("servers/<uuid:pk>/status/", views.ServerStatusView.as_view(), name="server-status"),
    path("servers/<uuid:pk>/status/history/", views.ServerHistoryView.as_view(), name="server-status-history"),
    path("servers/<uuid:pk>/status/routes/", views.ServerRoutesView.as_view(), name="server-status-routes"),
    path("servers/<uuid:pk>/limits/<slug:key>/clear/", views.ServerLimitClearView.as_view(), name="server-limit-clear"),
]
