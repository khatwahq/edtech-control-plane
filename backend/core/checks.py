"""System check: every concrete model built on BaseModel keeps a user-scoped default manager."""

from django.apps import apps
from django.core import checks

from .models import BaseModel
from .querysets import ScopedQuerySet


@checks.register(checks.Tags.models)
def check_scoped_managers(app_configs=None, models=None, **kwargs):
    errors = []
    for model in apps.get_models() if models is None else models:
        if not issubclass(model, BaseModel) or model._meta.abstract:
            continue
        # guard: unscoped-ok: introspects the manager's class; builds no query
        queryset_class = type(model._default_manager.get_queryset())
        if not issubclass(queryset_class, ScopedQuerySet):
            errors.append(
                checks.Error(
                    f"{model._meta.label} has a default manager that is not user-scoped",
                    hint="Use core.querysets.ScopedManager (or a subclass) as the default manager.",
                    obj=model,
                    id="core.E001",
                )
            )
    return errors
