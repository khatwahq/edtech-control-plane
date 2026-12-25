from django.urls import path

from . import brand_edit_views as edits
from . import views

urlpatterns = [
    path("onboarding/", views.OnboardingListView.as_view(), name="onboarding-list"),
    path("onboarding/clients/", views.ClientChoicesView.as_view(), name="onboarding-clients"),
    path("onboarding/<uuid:pk>/", views.OnboardingDetailView.as_view(), name="onboarding-detail"),
    path("onboarding/<uuid:pk>/checks/", views.ChecksView.as_view(), name="onboarding-checks"),
    path("onboarding/<uuid:pk>/step/", views.StepView.as_view(), name="onboarding-step"),
    path("onboarding/<uuid:pk>/brand/", views.BrandView.as_view(), name="onboarding-brand"),
    path("onboarding/<uuid:pk>/brand/finish/", views.BrandFinishView.as_view(), name="onboarding-brand-finish"),
    path("onboarding/<uuid:pk>/assets/<str:role>/", views.AssetView.as_view(), name="onboarding-asset"),
    path("onboarding/<uuid:pk>/brand.zip", views.BrandZipView.as_view(), name="onboarding-brand-zip"),
    # W-2, a client's brand edit: clients.brand.edit
    path("brand-edits/", edits.BrandEditListView.as_view(), name="brand-edit-list"),
    path("brand-edits/<uuid:pk>/", edits.BrandEditDetailView.as_view(), name="brand-edit-detail"),
    path("brand-edits/<uuid:pk>/brand/", edits.BrandEditBrandView.as_view(), name="brand-edit-brand"),
    path("brand-edits/<uuid:pk>/assets/<str:role>/", edits.BrandEditAssetView.as_view(), name="brand-edit-asset"),
    path("brand-edits/<uuid:pk>/preview/", edits.BrandEditPreviewView.as_view(), name="brand-edit-preview"),
    path("brand-edits/<uuid:pk>/confirm/", edits.BrandEditConfirmView.as_view(), name="brand-edit-confirm"),
    path("brand-edits/<uuid:pk>/cancel/", edits.BrandEditCancelView.as_view(), name="brand-edit-cancel"),
]
