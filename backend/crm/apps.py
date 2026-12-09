from django.apps import AppConfig


class CrmConfig(AppConfig):
    """The sales side (phase 4, docs/design/crm.md): prospective teachers in a pipeline of stages. Personal data only
    where it must be; contacts encrypted under DATA_KEK. ``fleet`` never imports ``crm`` (import-linter)."""

    name = "crm"
