"""The client and the server of an alert, for ``notifications.details``: by the subject's id, read now with the
reader's own fleet permission. A server reader sees the server's client too, as in ``Client.choices``."""

from __future__ import annotations

from .models import CLIENT_READERS, SERVER_READERS, Client, Server


def _named(pk, name) -> dict:
    return {"id": str(pk), "name": name}


def resolve(user, held, alerts) -> dict:
    found: dict = {}
    server_key = next((key for key in SERVER_READERS if key in held), None)
    client_key = next((key for key in (*CLIENT_READERS, *SERVER_READERS) if key in held), None)
    of_servers = [alert for alert in alerts if alert.subject_type == "server"]
    of_clients = [alert for alert in alerts if alert.subject_type == "client"]
    if server_key and of_servers:
        rows = Server.objects.for_user(user, server_key).filter(pk__in={alert.subject_id for alert in of_servers})
        servers = {row[0]: row[1:] for row in rows.values_list("pk", "label", "client_id", "client__name")}
        for alert in of_servers:
            if alert.subject_id in servers:
                label, client_id, client_name = servers[alert.subject_id]
                found[alert.pk] = {
                    "server": _named(alert.subject_id, label),
                    "client": _named(client_id, client_name) if client_id else None,
                }
    if client_key and of_clients:
        rows = Client.choices.for_user(user, client_key).filter(pk__in={alert.subject_id for alert in of_clients})
        names = dict(rows.values_list("pk", "name"))
        for alert in of_clients:
            if alert.subject_id in names:
                found[alert.pk] = {"client": _named(alert.subject_id, names[alert.subject_id])}
    return found


RESOLVERS = [{"kinds": None, "resolve": resolve}]
