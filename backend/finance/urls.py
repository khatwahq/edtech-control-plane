from django.urls import path

from . import views

# No DELETE and no PATCH: a contract is never deleted, a version never changed (design/finance.md §1.1).
urlpatterns = [
    path("finance/contracts/", views.ContractListView.as_view(), name="finance-contracts"),
    path("finance/contracts/<uuid:pk>/", views.ContractDetailView.as_view(), name="finance-contract"),
    path("finance/contracts/<uuid:pk>/versions/", views.ContractVersionsView.as_view(), name="finance-versions"),
    path("finance/contracts/<uuid:pk>/end/", views.ContractEndView.as_view(), name="finance-contract-end"),
]
