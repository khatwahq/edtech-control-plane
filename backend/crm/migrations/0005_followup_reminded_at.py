# PR C5 (docs/design/crm.md §2.4, §5.2): when a follow-up's "due" toast was first shown to its assignee, so it shows
# once across tabs and devices. Nullable with no default: every existing follow-up starts not reminded, and an open
# one that is already due is reminded once the next time its assignee's panel polls.

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("crm", "0004_activity_append_only"),
    ]

    operations = [
        migrations.AddField(
            model_name="followup",
            name="reminded_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
