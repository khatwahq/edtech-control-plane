from django.apps import AppConfig


class FleetConfig(AppConfig):
    """Clients and servers as data (phase 2): no SSH, no network call to a server, no credential stored, ever
    (DECISIONS.md, decision 17)."""

    name = "fleet"

    def ready(self):
        from notifications import services as notifications
        from notifications.models import Subject

        from .models import Client, Server

        def named(model, field):
            def name(pk):
                # guard: unscoped-ok: the name of the thing an alert is about, for its readers' mail
                return model.objects.filter(pk=pk).values_list(field, flat=True).first() or ""

            return name

        notifications.register_subject_name(Subject.SERVER, named(Server, "label"))
        notifications.register_subject_name(Subject.CLIENT, named(Client, "name"))
