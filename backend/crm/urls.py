from django.urls import path

from . import views

# No DELETE route: a prospect is lost, converted or (PR C8) erased, never deleted.
urlpatterns = [
    path("crm/options/", views.OptionsView.as_view(), name="crm-options"),
    # PR C7: the pipeline's settings (pipeline.configure): add, edit (rename, recolour, (de)activate), reorder
    *[
        route
        for name in views.PIPELINE_LISTS
        for route in (
            path(f"crm/pipeline/{name}/", views.PipelineCreateView.as_view(list_name=name), name=f"crm-{name}"),
            path(
                f"crm/pipeline/{name}/order/",
                views.PipelineOrderView.as_view(list_name=name),
                name=f"crm-{name}-order",
            ),
            path(
                f"crm/pipeline/{name}/<uuid:pk>/",
                views.PipelineDetailView.as_view(list_name=name),
                name=f"crm-{name}-detail",
            ),
        )
    ],
    path("crm/prospects/", views.ProspectListView.as_view(), name="crm-prospects"),
    # PR C3: the list's pill counts and the assignee picker
    path("crm/prospects/counts/", views.ProspectCountsView.as_view(), name="crm-prospects-counts"),
    path("crm/assignees/", views.AssigneesView.as_view(), name="crm-assignees"),
    path("crm/prospects/assign/", views.ProspectBulkAssignView.as_view(), name="crm-prospects-assign"),
    path("crm/prospects/lookup/", views.ProspectLookupView.as_view(), name="crm-prospects-lookup"),
    # PR C6: "Sales history" on a client's page (the prospect it was converted from), and the conversion
    path(
        "crm/prospects/by-client/<uuid:client_id>/",
        views.ProspectByClientView.as_view(),
        name="crm-prospect-by-client",
    ),
    # PR C-A: the sub-lists' counts, the lists' actions (each its own permission), duplicate cases, rotation settings
    path("crm/prospects/lists/", views.ProspectListsView.as_view(), name="crm-prospects-lists"),
    path("crm/prospects/archive/", views.ProspectArchiveView.as_view(), name="crm-prospects-archive"),
    path("crm/prospects/unarchive/", views.ProspectUnarchiveView.as_view(), name="crm-prospects-unarchive"),
    path("crm/prospects/delete/", views.ProspectDeleteView.as_view(), name="crm-prospects-delete"),
    path("crm/prospects/restore/", views.ProspectRestoreView.as_view(), name="crm-prospects-restore"),
    path("crm/prospects/purge/", views.ProspectPurgeView.as_view(), name="crm-prospects-purge"),
    path("crm/duplicates/", views.DuplicateCasesView.as_view(), name="crm-duplicates"),
    path("crm/duplicates/scan/", views.DuplicateScanView.as_view(), name="crm-duplicates-scan"),
    path("crm/duplicates/<uuid:pk>/resolve/", views.DuplicateResolveView.as_view(), name="crm-duplicate-resolve"),
    path("crm/rotation/", views.RotationSettingsView.as_view(), name="crm-rotation"),
    path("crm/prospects/<uuid:pk>/", views.ProspectDetailView.as_view(), name="crm-prospect"),
    path("crm/prospects/<uuid:pk>/stage/", views.ProspectStageView.as_view(), name="crm-prospect-stage"),
    path("crm/prospects/<uuid:pk>/lost/", views.ProspectLostView.as_view(), name="crm-prospect-lost"),
    path("crm/prospects/<uuid:pk>/reopen/", views.ProspectReopenView.as_view(), name="crm-prospect-reopen"),
    path("crm/prospects/<uuid:pk>/assign/", views.ProspectAssignView.as_view(), name="crm-prospect-assign"),
    path("crm/prospects/<uuid:pk>/reveal/", views.ProspectRevealView.as_view(), name="crm-prospect-reveal"),
    path("crm/prospects/<uuid:pk>/convert/", views.ProspectConvertView.as_view(), name="crm-prospect-convert"),
    # PR C2: the timeline, activities and notes, follow-ups. No route edits or deletes an activity (append-only).
    path("crm/prospects/<uuid:pk>/timeline/", views.ProspectTimelineView.as_view(), name="crm-prospect-timeline"),
    path("crm/prospects/<uuid:pk>/activities/", views.ProspectActivitiesView.as_view(), name="crm-prospect-activities"),
    path("crm/prospects/<uuid:pk>/notes/", views.ProspectNotesView.as_view(), name="crm-prospect-notes"),
    path("crm/prospects/<uuid:pk>/follow-ups/", views.ProspectFollowUpsView.as_view(), name="crm-prospect-followups"),
    # PR C-B: the Activities page and my own sound switch
    path("crm/activities/", views.ActivitiesFeedView.as_view(), name="crm-activities"),
    path("crm/preferences/", views.PreferencesView.as_view(), name="crm-preferences"),
    path("crm/follow-ups/", views.MyFollowUpsView.as_view(), name="crm-followups"),
    # PR C5: the pills and the 7-day strip, the sidebar badge and its toasts, and the once-only reminded mark
    path("crm/follow-ups/counts/", views.FollowUpCountsView.as_view(), name="crm-followups-counts"),
    path("crm/follow-ups/reminders/", views.FollowUpRemindersView.as_view(), name="crm-followups-reminders"),
    path("crm/follow-ups/<uuid:pk>/reminded/", views.FollowUpRemindedView.as_view(), name="crm-followup-reminded"),
    path("crm/follow-ups/<uuid:pk>/complete/", views.FollowUpCompleteView.as_view(), name="crm-followup-complete"),
    path(
        "crm/follow-ups/<uuid:pk>/reschedule/", views.FollowUpRescheduleView.as_view(), name="crm-followup-reschedule"
    ),
    path("crm/follow-ups/<uuid:pk>/cancel/", views.FollowUpCancelView.as_view(), name="crm-followup-cancel"),
]
