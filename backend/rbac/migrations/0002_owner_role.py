"""Creates the Owner role (the one system role) and moves every user flagged with the temporary
``StaffUser.is_owner`` (phase 1 PR 2) onto it. accounts 0002 then drops the flag."""

from django.db import migrations
from django.utils import timezone


def forwards(apps, schema_editor):
    Role = apps.get_model("rbac", "Role")
    UserRole = apps.get_model("rbac", "UserRole")
    StaffUser = apps.get_model("accounts", "StaffUser")
    owner, _ = Role.objects.get_or_create(
        is_system=True, defaults={"name": "Owner", "description": "Holds every permission. Managed on the host only."}
    )
    now = timezone.now()
    for user in StaffUser.objects.filter(is_owner=True):
        UserRole.objects.update_or_create(
            user=user,
            defaults={
                "role": owner,
                "granted_by": None,
                "granted_at": now,
                "effective_at": now,
                "effective_recorded_at": now,
            },
        )


def backwards(apps, schema_editor):
    Role = apps.get_model("rbac", "Role")
    UserRole = apps.get_model("rbac", "UserRole")
    StaffUser = apps.get_model("accounts", "StaffUser")
    owner_ids = UserRole.objects.filter(role__is_system=True).values_list("user_id", flat=True)
    StaffUser.objects.filter(pk__in=list(owner_ids)).update(is_owner=True)
    UserRole.objects.filter(role__is_system=True).delete()
    Role.objects.filter(is_system=True).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("rbac", "0001_initial"),
        ("accounts", "0001_initial"),
    ]

    operations = [migrations.RunPython(forwards, backwards)]
