from django.apps import AppConfig


class CloudflareConfig(AppConfig):
    name = "cloudflare"

    def ready(self):
        from onboarding import services as onboarding

        from . import wizard_check

        onboarding.register_check("domain", wizard_check.check, wizard_check.statuses)
