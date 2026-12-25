"""Guard: every alert kind the code can raise, in every app, has its inbox tab in ``notifications.categories``."""

from __future__ import annotations

from pathlib import Path

from monitoring import rules
from notifications import categories
from notifications import services as alerts

from . import alert_kinds


def test_every_kind_in_the_code_has_a_category_and_every_line_of_the_table_is_a_kind():
    found = alert_kinds.raised()
    assert found.unresolved == []  # name the kind by a constant, or teach alert_kinds the new way
    missing = {kind: where for kind, where in found.kinds.items() if kind not in categories.KINDS}
    assert not missing, "add these alert kinds to notifications/categories.py"
    assert sorted(set(categories.KINDS) - set(found.kinds)) == []  # no line for a kind nothing raises
    assert set(categories.KINDS.values()) == set(categories.CATEGORIES)


def test_the_finder_sees_every_way_the_apps_name_a_kind():
    """One known kind per way, so a finder that went blind cannot pass the guard above."""
    kinds = alert_kinds.raised().kinds
    assert "finance.invoice_overdue" in kinds  # a constant given to open_alert
    assert "deploy.pull_password_not_revoked" in kinds  # a tuple handed to an outbox row
    assert "features.hold" in kinds  # an outbox row's column
    assert "features.expired" in kinds  # a local name with two values
    assert "backup.offsite" in kinds  # a loop over constants
    assert set(rules.KINDS) <= set(kinds)  # an object's property
    assert "notifications.channel_failing" in kinds  # inside notifications itself


def _finder(source: str) -> alert_kinds.Finder:
    namespace = {"alerts": alerts, "KNOWN": "example.constant", "Alert": object}
    return alert_kinds.Finder([alert_kinds.module_of(source, "example.module", Path("example.py"), namespace)]).run()


def test_proof_the_finder_collects_new_kinds_and_reports_what_it_cannot_trace():
    good = _finder(
        "def f(late):\n"
        "    kind = 'example.late' if late else KNOWN\n"
        "    alerts.open_alert(kind, 'info')\n"
        "    alerts.open_alert('example.direct', 'info')\n"
        "    alerts.tell('example.news')\n"
        "    Row.objects.create(alert_kind='example.stored')\n"
        "    Alert.objects.create(kind='example.row')\n"
    )
    assert good.unresolved == []
    assert set(good.kinds) == {
        "example.late",
        "example.constant",
        "example.direct",
        "example.news",
        "example.stored",
        "example.row",
    }
    bad = _finder(
        "def f(name, words):\n"
        "    alerts.open_alert(f'example.{name}', 'info')\n"
        "    alerts.open_alert(make(name), 'info')\n"
        "    alerts.open_alert(*words)\n"
        "    alerts.open_alert(**words)\n"
        "    alerts.open_alert(name.kind, 'info')\n"
    )
    assert len(bad.unresolved) == 5 and not bad.kinds
