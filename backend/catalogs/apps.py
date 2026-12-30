from django.apps import AppConfig


class CatalogsConfig(AppConfig):
    """The choices the panel's forms offer: providers, their regions and their plans, OS images and currencies. A
    server keeps its own text (``fleet.models.Server``) and money its own currency; nothing here changes either.
    ``fleet``, ``finance``, ``expenses`` and ``crm`` never import ``catalogs``."""

    name = "catalogs"
