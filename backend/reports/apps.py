from django.apps import AppConfig


class ReportsConfig(AppConfig):
    """The Reports section (docs/design/reports.md): one read per page, joined from what each app answers about a
    period. No model, no migration, no permission of its own, read only."""

    name = "reports"
