from django.apps import AppConfig


class AuditConfig(AppConfig):
    """The append-only, hash-chained audit log (SECURITY_AND_PERMISSIONS.md §7). Off-host shipping is deferred
    (DECISIONS.md, decision 16; PHASES.md)."""

    name = "audit"

    def ready(self) -> None:
        from django.db import connections
        from django.db.backends.signals import connection_created

        from .services import install_lock_guard

        connection_created.connect(install_lock_guard, dispatch_uid="audit.lock_guard")
        for conn in connections.all(initialized_only=True):
            install_lock_guard(connection=conn)
