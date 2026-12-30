from django.apps import AppConfig


class VideoConfig(AppConfig):
    """Billing of the hosted-video service, client by client: which library is whose, what the service charges us and
    what each client pays. Off unless ``VIDEO_BILLING_ENABLED``. It calls no server and holds no credential."""

    name = "video"
