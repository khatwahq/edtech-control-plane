from django.urls import path

from . import views

urlpatterns = [
    path("clients/<uuid:pk>/learning/", views.ClientLearningView.as_view(), name="client-learning"),
]
