from django.urls import path

from . import inbox, inbox_views, views

# No route opens, resolves or deletes an alert: the code that watches a condition does that.
urlpatterns = [
    path("alerts/", views.AlertListView.as_view(), name="alerts-list"),
    path("alerts/<uuid:pk>/", views.AlertDetailView.as_view(), name="alerts-detail"),
    path("alerts/<uuid:pk>/acknowledge/", views.AcknowledgeView.as_view(), name="alerts-acknowledge"),
    path("inbox/", inbox_views.InboxListView.as_view(), name="inbox-list"),
    path("inbox/count/", inbox_views.InboxCountView.as_view(), name="inbox-count"),
    path("inbox/read-all/", inbox_views.InboxReadAllView.as_view(), name="inbox-read-all"),
    path("inbox/<uuid:pk>/", inbox_views.InboxItemView.as_view(), name="inbox-item"),
    path("inbox/<uuid:pk>/read/", inbox_views.InboxMarkView.as_view(mark=inbox.mark_read), name="inbox-read"),
    path("inbox/<uuid:pk>/done/", inbox_views.InboxMarkView.as_view(mark=inbox.mark_done), name="inbox-done"),
    path("inbox/<uuid:pk>/restore/", inbox_views.InboxMarkView.as_view(mark=inbox.restore), name="inbox-restore"),
]
