from django.apps import AppConfig


class OnboardingConfig(AppConfig):
    """The onboarding wizard (docs: INBOX_CP, owner decisions of 16 Dec): one guided flow per new client, a draft saved
    after each step. W-1 holds the wizard shell and the Brand step. It reads fleet's clients; ``fleet`` never imports
    it. Data only: no network client of its own, and no GitHub call or credential (the brand request stays off)."""

    name = "onboarding"
