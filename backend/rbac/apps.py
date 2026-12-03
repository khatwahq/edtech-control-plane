from django.apps import AppConfig, apps
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


class RbacConfig(AppConfig):
    name = "rbac"

    def ready(self):
        from core.querysets import set_scope_resolver

        from . import catalog, checks, services

        catalog.discover(apps.get_app_configs())
        set_scope_resolver(services.scope_of)
        # Fail at startup (every process, not only manage.py check): a model listable with an 'own'-scoped permission
        # must declare its owner field, and every permission a queryset names must be in the catalog.
        errors = checks.scoped_model_errors(apps.get_models())
        if errors:
            raise ImproperlyConfigured("rbac: " + "; ".join(errors))
        if settings.RBAC["GRANT_DELAY_HOURS"] < 1:
            raise ImproperlyConfigured("RBAC GRANT_DELAY_HOURS must be at least 1")
