from django.apps import AppConfig


class ExportsConfig(AppConfig):
    """Data export (DECISIONS.md, decision 56): a fixed registry of datasets, CSV, returned in the answer. No model, no
    migration, and no file kept anywhere."""

    name = "exports"
