from django.apps import AppConfig


class AiReviewerConfig(AppConfig):
    """The panel's side of the AI Speaking Reviewer's admin API (decision 52). The service is a separate product on its
    own server: it keeps the tenants, keys, quotas and usage. The panel stores which of its clients a tenant belongs to
    and a history of the usage it has read (the service answers for the current cycle only); it reads everything else
    live. No key is ever stored here."""

    name = "aireviewer"
