from django.apps import AppConfig


class ClientListConfig(AppConfig):
    """The clients list's joined reads: what fleet, monitoring, finance and features each answer about a client, side by
    side. No model, no migration, no permission of its own, read only."""

    name = "clientlist"
