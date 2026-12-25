from django.apps import AppConfig, apps


class NotificationsConfig(AppConfig):
    """Alerts and the channels that carry them (phase 3 PR 3a; design/phase-3.md §6.1, decision 12): in-app (the alert
    rows themselves), email for every alert, Telegram for critical ones, and the scheduled audit-anchor message.
    Callers decide the severity; this app decides who is told and makes sure it is delivered or seen to fail.
    ``notifications.telegram`` is the second module of the project with network code (the first is
    ``releases.github``)."""

    name = "notifications"

    def ready(self):
        from . import details

        details.discover(apps.get_app_configs())
