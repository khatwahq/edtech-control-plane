from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0008_trusted_devices")]

    operations = [
        migrations.AddField(
            model_name="staffuser",
            name="sidebar",
            field=models.CharField(blank=True, default="", max_length=6),
        ),
    ]
