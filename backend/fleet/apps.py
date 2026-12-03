from django.apps import AppConfig


class FleetConfig(AppConfig):
    """Clients and servers as data (phase 2): no SSH, no network call to a server, no credential stored, ever
    (DECISIONS.md, decision 17)."""

    name = "fleet"
