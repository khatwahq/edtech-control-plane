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
]
