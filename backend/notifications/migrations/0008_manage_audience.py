# The audience of the alerts only a finance.manage holder can decide on (design/finance.md §2.4): one value more.

from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("notifications", "0007_alert_message"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="alert",
            name="notifications_alert_audience_known",
        ),
        migrations.AddConstraint(
            model_name="alert",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("audience__in", ["", "finance.view", "finance.manage", "finance.expenses.view", "owners"])
                ),
                name="notifications_alert_audience_known",
            ),
        ),
    ]
