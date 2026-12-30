from django.apps import AppConfig


class CloudflareConfig(AppConfig):
    name = "cloudflare"

    def ready(self):
        from fleet import services as fleet
        from onboarding import services as onboarding

        from . import services, wizard_check

        onboarding.register_check("domain", wizard_check.check, wizard_check.statuses)
        fleet.register_domain_hold(services.domain_hold)
