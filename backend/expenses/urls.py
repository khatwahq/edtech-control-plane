from django.urls import path

from . import views

# No DELETE: a vendor or a category that is no longer used is switched off.
urlpatterns = [
    path("finance/expense-categories/", views.CategoriesView.as_view(), name="expense-categories"),
    path("finance/expense-categories/<uuid:pk>/", views.CategoryView.as_view(), name="expense-category"),
    path("finance/vendors/", views.VendorsView.as_view(), name="expense-vendors"),
    path("finance/vendors/<uuid:pk>/", views.VendorView.as_view(), name="expense-vendor"),
]
