from django.apps import AppConfig


class CatalogsConfig(AppConfig):
    """The choices the panel's forms offer: providers, their regions and their plans, OS images and currencies. A
    server keeps its own text (``fleet.models.Server``) and money its own currency; nothing here changes either.
    ``fleet``, ``finance``, ``expenses`` and ``crm`` never import ``catalogs``: they ask ``core.currencies`` whether new
    money may use a currency, and this app answers."""

    name = "catalogs"

    def ready(self) -> None:
        from core import currencies

        from . import services

        currencies.answered_by(services.offered)
