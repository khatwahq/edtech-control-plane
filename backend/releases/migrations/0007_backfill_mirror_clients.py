"""R2 review F1(b): the clients each release mirrored before 0006 covered, from its recorded images. Without it the first
poll after the update would see every listed client as missing on the newest verified release and re-run it."""

from django.db import migrations


def backfill(apps, schema_editor):
    Release = apps.get_model("releases", "Release")
    ReleaseImage = apps.get_model("releases", "ReleaseImage")
    for release in Release.objects.filter(mirror_state="mirrored", mirror_clients=[]).only("pk"):
        slugs = (
            ReleaseImage.objects.filter(release_id=release.pk, client__isnull=False)
            .values_list("client__slug", flat=True)
            .distinct()
        )
        covered = sorted(set(slugs))
        if covered:
            Release.objects.filter(pk=release.pk).update(mirror_clients=covered)


class Migration(migrations.Migration):
    dependencies = [
        ("releases", "0006_auto_mirror"),
    ]

    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
