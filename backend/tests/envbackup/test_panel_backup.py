"""The panel's own nightly backup: marked by the script on the host, missed by the hourly look."""

from datetime import timedelta

import pytest
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.utils import timezone

from config.celery import app
from envbackup import panel_backup
from envbackup.models import PanelBackup
from envbackup.tasks import check_panel_backup
from notifications.models import Alert

pytestmark = pytest.mark.django_db
HOUR = timedelta(hours=1)


def alerts(**found):
    return Alert.objects.filter(kind="panel.backup_missing", **found)


def test_a_late_backup_is_said_once_gets_critical_and_ends_with_the_next_one():
    now = timezone.now()
    panel_backup.done(now)
    panel_backup.check(now + 26 * HOUR)
    assert not alerts().exists()
    for late in (27, 28):
        panel_backup.check(now + late * HOUR)
    alert = alerts().get()
    assert (alert.severity, alert.subject_type) == ("warning", "panel")
    assert f"{timezone.localtime(now):%Y-%m-%d %H:%M %Z}" in alert.text and "backup.sh" in alert.text
    panel_backup.check(now + 73 * HOUR)
    grown = alerts().get()  # the same alert: nobody was told that it is resolved
    assert (grown.pk, grown.severity, grown.resolved_at) == (alert.pk, "critical", None)
    panel_backup.done(now + 74 * HOUR)
    panel_backup.check(now + 75 * HOUR)
    assert not alerts(resolved_at=None).exists() and PanelBackup.objects.count() == 1


def test_a_new_panel_gets_its_first_night_and_then_hears_that_it_has_none():
    now = timezone.now()
    panel_backup.check(now)
    panel_backup.check(now + 25 * HOUR)
    assert not alerts().exists()
    panel_backup.check(now + 27 * HOUR)
    assert "no backup that the panel knows of" in alerts().get().text


def test_a_mark_from_the_future_does_not_silence_the_alert():
    now = timezone.now()
    panel_backup.done(now + timedelta(days=90))
    panel_backup.check(now)
    panel_backup.check(now + 27 * HOUR)
    assert alerts(resolved_at=None).exists()


def test_the_script_s_command_and_the_hourly_task(capsys):
    call_command("panel_backup_done")
    assert timezone.now() - PanelBackup.objects.get().newest_at < HOUR and "marked" in capsys.readouterr().out
    check_panel_backup()
    assert not alerts().exists()
    assert app.conf.beat_schedule["panel-backup-check"]["task"] == "envbackup.tasks.check_panel_backup"


def test_there_is_one_row():
    now = timezone.now()
    with pytest.raises(IntegrityError), transaction.atomic():
        PanelBackup.objects.create(only=2, watched_since=now)
