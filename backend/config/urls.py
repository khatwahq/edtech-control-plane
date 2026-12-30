from django.urls import include, path

from core import views as core_views
from finance import views as finance_views
from learning import views as learning_views
from monitoring import views as monitoring_views

handler404 = "core.views.not_found"
handler500 = "core.views.server_error"

urlpatterns = [
    path("api/health/", core_views.health, name="health"),
    path("api/", include("accounts.urls")),
    path("api/", include("rbac.urls")),
    path("api/", include("audit.urls")),
    path("api/", include("fleet.urls")),
    path("api/", include("releases.urls")),
    path("api/", include("notifications.urls")),
    path("api/", include("monitoring.urls")),
    path("api/", include("features.urls")),
    path("api/", include("deployments.urls")),
    path("api/", include("crm.urls")),
    path("api/", include("finance.urls")),
    path("api/", include("expenses.urls")),
    path("api/", include("onboarding.urls")),
    path("api/", include("envbackup.urls")),
    path("api/", include("aireviewer.urls")),
    path("api/", include("cloudflare.urls")),
    path("api/", include("selfupdate.urls")),
    path("api/", include("exports.urls")),
    path("api/", include("clientlist.urls")),
    path("api/", include("reports.urls")),  # the Reports section: reads that join finance, expenses and reports
    path("api/", include("catalogs.urls")),
    path("api/", include("learning.urls")),
    path("api/", include("video.urls")),
    # the agent's reports (design/observability.md §5): served on the hooks host only (deploy/edge/Caddyfile)
    path("hooks/report/", monitoring_views.report, name="hooks-report"),
    # the signed monthly report (design/finance.md §2.1): the same host, token and source rule, its own path
    path("hooks/monthly/", finance_views.monthly_report, name="hooks-monthly"),
    # the platform's signed sales events (edtech-sales/1): the same host, token and source rule; off by default (410)
    path("hooks/sales/", finance_views.sales_events, name="hooks-sales"),
    # its signed monthly totals (edtech-sales-totals/1): the same switch and rules
    path("hooks/sales-totals/", finance_views.sales_totals_report, name="hooks-sales-totals"),
    # its signed daily learning document (edtech-learning/1): the same rules, its own switches; off by default (410)
    path("hooks/learning/", learning_views.document_report, name="hooks-learning"),
]
