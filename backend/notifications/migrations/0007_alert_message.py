from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [("notifications", "0006_inbox_state")]

    operations = [
        migrations.AddField(
            model_name="alert",
            name="message",
            field=models.BooleanField(db_default=False, default=False),
        ),
        migrations.AddConstraint(
            model_name="alert",
            constraint=models.CheckConstraint(
                condition=Q(message=False)
                | Q(severity="info", resolved_at__isnull=False, acknowledged_at__isnull=True),
                name="notifications_alert_message_is_no_problem",
            ),
        ),
        migrations.AddConstraint(
            model_name="alert",
            constraint=models.UniqueConstraint(
                fields=["dedupe"], condition=Q(message=True), name="notifications_alert_one_message_per_dedupe"
            ),
        ),
    ]
