from django.urls import path

from . import views

# No DELETE route: a prospect is lost, converted or (PR C8) erased, never deleted.
urlpatterns = [
    path("crm/options/", views.OptionsView.as_view(), name="crm-options"),
    path("crm/prospects/", views.ProspectListView.as_view(), name="crm-prospects"),
    path("crm/prospects/assign/", views.ProspectBulkAssignView.as_view(), name="crm-prospects-assign"),
    path("crm/prospects/lookup/", views.ProspectLookupView.as_view(), name="crm-prospects-lookup"),
    path("crm/prospects/<uuid:pk>/", views.ProspectDetailView.as_view(), name="crm-prospect"),
    path("crm/prospects/<uuid:pk>/stage/", views.ProspectStageView.as_view(), name="crm-prospect-stage"),
    path("crm/prospects/<uuid:pk>/lost/", views.ProspectLostView.as_view(), name="crm-prospect-lost"),
    path("crm/prospects/<uuid:pk>/reopen/", views.ProspectReopenView.as_view(), name="crm-prospect-reopen"),
    path("crm/prospects/<uuid:pk>/assign/", views.ProspectAssignView.as_view(), name="crm-prospect-assign"),
    path("crm/prospects/<uuid:pk>/reveal/", views.ProspectRevealView.as_view(), name="crm-prospect-reveal"),
]
