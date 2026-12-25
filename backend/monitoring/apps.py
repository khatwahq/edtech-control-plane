from django.apps import AppConfig


class MonitoringConfig(AppConfig):
    """The monitoring base (design/observability.md, PR O1): each server's health from the outside HTTPS probe, its
    uptime and outage history, and the down, TLS and renewal alerts. ``monitoring.probes`` is the third module of the
    project with network code (decision 18: the registered client servers, HTTPS only, no redirects followed, no
    credentials sent)."""

    name = "monitoring"

    def ready(self):
        from features import screens as feature_screens
        from onboarding import services as onboarding

        from . import screens, server_identity

        onboarding.register_check("server_setup", server_identity.check)
        feature_screens.register_reader(screens.of_client)
