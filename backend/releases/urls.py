from django.urls import path

from . import views

# No DELETE route: releases stay in history (a withdrawn release is withdrawn, not removed).
urlpatterns = [
    path("releases/", views.ReleaseListView.as_view(), name="releases-list"),
    path("releases/poll/", views.PollView.as_view(), name="releases-poll"),
    path("releases/<uuid:pk>/", views.ReleaseDetailView.as_view(), name="releases-detail"),
    path("releases/<uuid:pk>/withdraw/", views.WithdrawView.as_view(), name="releases-withdraw"),
    path("releases/<uuid:pk>/restore/", views.RestoreView.as_view(), name="releases-restore"),
    path("releases/<uuid:pk>/mirror/", views.MirrorView.as_view(), name="releases-mirror"),
]
