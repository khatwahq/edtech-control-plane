from django.urls import path

from . import views

urlpatterns = [
    path("onboarding/", views.OnboardingListView.as_view(), name="onboarding-list"),
    path("onboarding/clients/", views.ClientChoicesView.as_view(), name="onboarding-clients"),
    path("onboarding/preview/", views.PreviewView.as_view(), name="onboarding-preview"),
    path("onboarding/<uuid:pk>/", views.OnboardingDetailView.as_view(), name="onboarding-detail"),
    path("onboarding/<uuid:pk>/brand/", views.BrandView.as_view(), name="onboarding-brand"),
    path("onboarding/<uuid:pk>/brand/finish/", views.BrandFinishView.as_view(), name="onboarding-brand-finish"),
    path("onboarding/<uuid:pk>/assets/<str:role>/", views.AssetView.as_view(), name="onboarding-asset"),
    path("onboarding/<uuid:pk>/brand.zip", views.BrandZipView.as_view(), name="onboarding-brand-zip"),
]
