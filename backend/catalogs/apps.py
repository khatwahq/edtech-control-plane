from django.apps import AppConfig


class CatalogsConfig(AppConfig):
    """The choices the panel's forms offer for a server: providers, their regions and their plans. A server keeps its
    own text (``fleet.models.Server``); nothing here changes a server. ``fleet`` never imports ``catalogs``."""

    name = "catalogs"
