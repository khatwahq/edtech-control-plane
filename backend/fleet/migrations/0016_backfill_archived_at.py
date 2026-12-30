"""The day of clients archived before ``archived_at`` existed: their newest ``clients.archived`` in the audit log, unless
a restore came after it. Without an event the last change of the row stands in: a day too late counts days that nobody
is billed for, and no day at all counts them for ever."""

from django.db import migrations
from django.db.models import Max


def backfill(apps, schema_editor):
    using = schema_editor.connection.alias
    clients = apps.get_model("fleet", "Client").objects.using(using)
    events = apps.get_model("audit", "AuditEvent").objects.using(using).filter(target_type="client", outcome="success")
    for client in clients.filter(status="archived", archived_at=None).only("pk", "updated_at"):
        mine = events.filter(target_id=str(client.pk))
        archived = mine.filter(action="clients.archived").aggregate(at=Max("created_at"))["at"]
        restored = mine.filter(action="clients.restored").aggregate(at=Max("created_at"))["at"]
        if archived is None or (restored is not None and restored > archived):
            archived = client.updated_at
        clients.filter(pk=client.pk).update(archived_at=archived)


class Migration(migrations.Migration):
    dependencies = [
        ("audit", "0002_append_only_triggers"),
        ("fleet", "0015_client_archived_at"),
    ]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop, elidable=True)]
