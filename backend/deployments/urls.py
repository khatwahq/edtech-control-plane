from django.urls import path

from . import views

# The API the deploy screen (PR 3g) needs. No route returns deploy.sh's output or a raw line.
urlpatterns = [
    path("clients/<uuid:pk>/deployments/", views.ClientJobsView.as_view(), name="deployments-client"),
    path("deployments/", views.DeploymentListView.as_view(), name="deployments"),
    path("deployments/<uuid:pk>/", views.DeploymentDetailView.as_view(), name="deployment"),
    path("deployments/<uuid:pk>/confirm/", views.ConfirmView.as_view(), name="deployment-confirm"),
    path("deployments/<uuid:pk>/run/", views.RunView.as_view(), name="deployment-run"),
    path("deployments/<uuid:pk>/cancel/", views.CancelView.as_view(), name="deployment-cancel"),
    path("deployments/<uuid:pk>/reconcile/", views.ReconcileView.as_view(), name="deployment-reconcile"),
    # features delivery (PR 3h): no route returns a file's bytes or the installer's output
    path("clients/<uuid:pk>/features/deliveries/", views.ClientDeliveriesView.as_view(), name="features-deliveries"),
    path("features/files/<uuid:pk>/deliver/", views.FileDeliverView.as_view(), name="features-file-deliver"),
    # the suspension's state (PR 3i): the actions are features' clients/<id>/suspend/ and unsuspend/
    path("clients/<uuid:pk>/suspension/", views.ClientSuspensionView.as_view(), name="client-suspension"),
]
