from django.apps import AppConfig


class VideoConfig(AppConfig):
    """Billing of the hosted-video service, client by client: which library is whose, what the service charges us and
    what each client pays. Off unless ``VIDEO_BILLING_ENABLED``. The hourly
    command in web reads each library's use (``usage_reader``, the one place with a credential, which can only read).
    Anything else asked of the service is a job of the ssh-worker (``library_jobs``)."""

    name = "video"
