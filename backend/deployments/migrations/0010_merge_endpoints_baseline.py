# Joins GAP 15's and GAP 4b's migrations (both 0009 after GAP 7's 0008).

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("deployments", "0009_endpoints_job"),
        ("deployments", "0009_prepare_baseline"),
    ]

    operations = []
