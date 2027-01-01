from django.urls import path

from . import (
    client_last_deploy,
    endpoints_views,
    golive_views,
    panel_checks_views,
    prepare_views,
    server_login_views,
    server_page,
    site_settings_views,
    views,
)

# The API the deploy screen (PR 3g) needs. No route returns deploy.sh's output or a raw line.
urlpatterns = [
    # the wizard's panel-wide checks (clients.onboard); here because onboarding may not import deployments
    path("onboarding/panel-checks/", panel_checks_views.PanelChecksView.as_view(), name="onboarding-panel-checks"),
    path("clients/<uuid:pk>/deployments/", views.ClientJobsView.as_view(), name="deployments-client"),
    path(
        "clients/<uuid:pk>/last-deploy/", client_last_deploy.ClientLastDeployView.as_view(), name="client-last-deploy"
    ),
    path("deployments/", views.DeploymentListView.as_view(), name="deployments"),
    path("servers/<uuid:pk>/page/deploys/", server_page.ServerDeploysView.as_view(), name="server-page-deploys"),
    path("clients/<uuid:pk>/go-live/", golive_views.GoLiveView.as_view(), name="client-go-live"),
    path("clients/<uuid:pk>/go-live/check/", golive_views.GoLiveCheckView.as_view(), name="client-go-live-check"),
    path("clients/<uuid:pk>/go-live/record/", golive_views.GoLiveRecordView.as_view(), name="client-go-live-record"),
    # a site's contact and payment values, read from its servers: payment only for clients.payment_edit
    path("clients/<uuid:pk>/site-settings/", site_settings_views.SiteSettingsView.as_view(), name="site-settings"),
    path(
        "clients/<uuid:pk>/site-settings/refresh/",
        site_settings_views.SiteSettingsRefreshView.as_view(),
        name="site-settings-refresh",
    ),
    path("deployments/<uuid:pk>/", views.DeploymentDetailView.as_view(), name="deployment"),
    path("deployments/<uuid:pk>/confirm/", views.ConfirmView.as_view(), name="deployment-confirm"),
    path("deployments/<uuid:pk>/approve/", views.ApproveView.as_view(), name="deployment-approve"),
    path("deployments/<uuid:pk>/run/", views.RunView.as_view(), name="deployment-run"),
    path("deployments/<uuid:pk>/cancel/", views.CancelView.as_view(), name="deployment-cancel"),
    path("deployments/<uuid:pk>/reconcile/", views.ReconcileView.as_view(), name="deployment-reconcile"),
    # features delivery (PR 3h): no route returns a file's bytes or the installer's output
    path("clients/<uuid:pk>/features/deliveries/", views.ClientDeliveriesView.as_view(), name="features-deliveries"),
    path("features/files/<uuid:pk>/deliver/", views.FileDeliverView.as_view(), name="features-file-deliver"),
    # the suspension's state (PR 3i): the actions are features' clients/<id>/suspend/ and unsuspend/
    path("clients/<uuid:pk>/suspension/", views.ClientSuspensionView.as_view(), name="client-suspension"),
    # GAP 4, prepare a new server (Owners only): no route returns a private key, stdin or an unscrubbed line
    path("servers/<uuid:pk>/access/", server_login_views.ServerLoginsView.as_view(), name="server-logins"),
    path(
        "servers/<uuid:pk>/access/refresh/",
        server_login_views.ServerLoginsRefreshView.as_view(),
        name="server-logins-refresh",
    ),
    path("servers/<uuid:pk>/access/add/", server_login_views.ServerLoginsAddView.as_view(), name="server-logins-add"),
    path(
        "servers/<uuid:pk>/access/remove/",
        server_login_views.ServerLoginsRemoveView.as_view(),
        name="server-logins-remove",
    ),
    path(
        "server-access/<uuid:pk>/remove-everywhere/",
        server_login_views.RemoveEverywhereView.as_view(),
        name="server-access-remove-everywhere",
    ),
    path("servers/<uuid:pk>/prepare/", prepare_views.PrepareView.as_view(), name="server-prepare"),
    path("servers/<uuid:pk>/prepare/keys/", prepare_views.KeysView.as_view(), name="server-prepare-keys"),
    path(
        "servers/<uuid:pk>/prepare/<uuid:prepare_pk>/confirm-host-key/",
        prepare_views.ConfirmHostKeyView.as_view(),
        name="server-prepare-confirm-host-key",
    ),
    path(
        "servers/<uuid:pk>/prepare/<uuid:prepare_pk>/run/", prepare_views.RunView.as_view(), name="server-prepare-run"
    ),
    path(
        "servers/<uuid:pk>/prepare/<uuid:prepare_pk>/remove-key/",
        prepare_views.RemoveKeyView.as_view(),
        name="server-prepare-remove-key",
    ),
    path(
        "servers/<uuid:pk>/prepare/<uuid:prepare_pk>/cancel/",
        prepare_views.CancelView.as_view(),
        name="server-prepare-cancel",
    ),
    # GAP 15, panel endpoints (Owners only): no route takes a value to send, or returns stdin or raw output
    path("servers/<uuid:pk>/endpoints/", endpoints_views.EndpointsView.as_view(), name="server-endpoints"),
    path("servers/<uuid:pk>/endpoints/show/", endpoints_views.ShowView.as_view(), name="server-endpoints-show"),
    path("servers/<uuid:pk>/endpoints/set/", endpoints_views.SetView.as_view(), name="server-endpoints-set"),
]
