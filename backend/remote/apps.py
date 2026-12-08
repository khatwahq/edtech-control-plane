from django.apps import AppConfig


class RemoteConfig(AppConfig):
    name = "remote"
    verbose_name = "Remote (the SSH channel)"

    def ready(self) -> None:
        # The registry's tasks are registered in every process, so fleet can send remote.tasks.registry_sync by name
        # from web (Celery imports a tasks module only when a worker starts). They run only on the ssh queue.
        from . import tasks  # noqa: F401
