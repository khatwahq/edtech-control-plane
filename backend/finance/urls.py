from django.urls import path

from . import cost_views, views

# No DELETE and no PATCH: a contract is never deleted, a version never changed (design/finance.md §1.1).
urlpatterns = [
    path("finance/contracts/", views.ContractListView.as_view(), name="finance-contracts"),
    path("finance/contracts/<uuid:pk>/", views.ContractDetailView.as_view(), name="finance-contract"),
    path("finance/contracts/<uuid:pk>/versions/", views.ContractVersionsView.as_view(), name="finance-versions"),
    path("finance/contracts/<uuid:pk>/end/", views.ContractEndView.as_view(), name="finance-contract-end"),
    # server cost (PR F3): read-only; the cost itself is written by POST /api/servers/<id>/cost/
    path(
        "finance/servers/<uuid:pk>/cost-history/",
        cost_views.ServerCostHistoryView.as_view(),
        name="finance-server-cost-history",
    ),
    path("finance/cost-months/", cost_views.CostMonthsView.as_view(), name="finance-cost-months"),
]
