from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("fleet", "0012_client_offsite_backup_waived")]

    operations = [
        migrations.AddField(
            model_name="client",
            name="powered_by_khatwa",
            field=models.BooleanField(db_default=True, default=True),
        ),
    ]
