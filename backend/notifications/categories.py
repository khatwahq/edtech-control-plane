"""The inbox tab of every alert kind: one table for the whole panel.

- ``needs_action``: someone has to do or decide something, because a client's site is or will be hurt, a server or a
  change was left half done, or the panel waits for a person.
- ``money``: billing, reports the billing needs, and what the company itself pays.
- ``platform``: how the servers, the monitoring and the releases are doing, and the news that work is done
  (``services.tell``): nobody has to act on it, so it is never under ``needs_action``.

A new kind needs a line here: ``tests/guards/test_alert_kinds.py`` finds every kind the code can raise, in every app,
and fails for one that is missing and for a line nothing raises. A row whose kind is not in the table any more (an old
alert of a kind since removed) shows under ``platform``.
"""

from __future__ import annotations

from django.db.models import Q

NEEDS_ACTION, MONEY, PLATFORM = "needs_action", "money", "platform"
CATEGORIES = (NEEDS_ACTION, MONEY, PLATFORM)

KINDS: dict[str, str] = {
    # a client's site and its server
    "health.down": NEEDS_ACTION,
    "tls.expiry": NEEDS_ACTION,
    "tls.names": NEEDS_ACTION,
    "backup.failed": NEEDS_ACTION,
    "backup.stale": NEEDS_ACTION,
    "backup.offsite": NEEDS_ACTION,
    "env_backup.drill_overdue": NEEDS_ACTION,
    "env_backup.copy_missing": NEEDS_ACTION,
    "server.host_key_mismatch": NEEDS_ACTION,
    "server.prepare_failed": NEEDS_ACTION,
    "server.prepare_root_key_left": NEEDS_ACTION,
    "server.endpoints_failed": NEEDS_ACTION,
    "server.access_added": NEEDS_ACTION,  # until an Owner marks it seen
    "server.access_not_removed": NEEDS_ACTION,  # somebody who left may still log in
    "server.site_settings_unsure": NEEDS_ACTION,  # students may see a payment number nobody is sure of
    "maintenance.excess": NEEDS_ACTION,
    "video.library_unsure": NEEDS_ACTION,  # a library may be at the video service and with no client
    "video.settings_not_applied": NEEDS_ACTION,  # a client's lectures may be less protected than they must be
    "video.reading_missing": NEEDS_ACTION,  # the storage of a day nobody read cannot be filled in later
    # deployments, features files, suspension
    "deploy.failed": NEEDS_ACTION,
    "deploy.verify_failed": NEEDS_ACTION,
    "deploy.unknown": NEEDS_ACTION,
    "deploy.pull_password_not_revoked": NEEDS_ACTION,
    "deploy.live_without_second_person": NEEDS_ACTION,
    "deployment.first_gated_features_failed": NEEDS_ACTION,
    "features.hold": NEEDS_ACTION,
    "features.sign_refused": NEEDS_ACTION,
    "features.delivery_failed": NEEDS_ACTION,
    "features.file_mismatch": NEEDS_ACTION,
    "features.renewal_not_confirmed": NEEDS_ACTION,
    "features.expired": NEEDS_ACTION,
    "features.mac_key_expiring": NEEDS_ACTION,
    "features.screens_off": NEEDS_ACTION,
    "clients.suspension_pending": NEEDS_ACTION,
    "clients.golive_partial": NEEDS_ACTION,  # some servers of a client are Live and the client is not
    "release.client_rebuild_pending": NEEDS_ACTION,  # an Owner accepts the rebuild
    # the panel itself
    "releases.github_token_ending": NEEDS_ACTION,  # without it no new release reaches the panel
    "panel.update_failed": NEEDS_ACTION,
    "panel.update_without_second_person": NEEDS_ACTION,
    "notifications.channel_failing": NEEDS_ACTION,
    # money
    "finance.invoice_overdue": MONEY,
    "finance.suspension_proposal": MONEY,
    "finance.report_missing": MONEY,
    "finance.report_conflict": MONEY,
    "finance.sales_conflict": MONEY,
    "finance.sales_gap": MONEY,
    "finance.sales_other_server": MONEY,
    "finance.sales_totals_conflict": MONEY,
    "finance.sales_mismatch": MONEY,
    "finance.sales_totals_pending": MONEY,
    "finance.sales_checks": MONEY,
    "finance.sales_undelivered": MONEY,
    "finance.charge_waiting": MONEY,  # a service charge no contract can bill yet
    "finance.invoice_corrected": MONEY,  # an issued invoice's month has newer numbers: a person decides
    "finance.vendor_due": MONEY,
    "aireviewer.budget_exceeded": MONEY,
    "aireviewer.budget_near": MONEY,
    "aireviewer.wallet_low": MONEY,
    "aireviewer.wallet_reconcile": MONEY,
    "aireviewer.free_minutes_low": MONEY,
    "aireviewer.azure_free_key": MONEY,  # everything is paid until it is mended
    "aireviewer.recordings_waiting": NEEDS_ACTION,
    "aireviewer.azure_throttled": PLATFORM,
    "renewal.due": MONEY,  # a server's provider has to be paid
    # the daily learning documents
    "learning.conflict": PLATFORM,
    "learning.many_revisions": PLATFORM,
    "learning.other_server": NEEDS_ACTION,
    # the monitoring agent and its reports
    "agent.silent": PLATFORM,
    "agent.refused": PLATFORM,
    "agent.ignored": PLATFORM,
    "agent.reset": PLATFORM,
    "clock.skew": PLATFORM,
    "ingest.guessing": PLATFORM,
    "probe.no_target": PLATFORM,
    "provider.snapshot_empty": PLATFORM,
    "report.source": PLATFORM,
    "token.rotation": PLATFORM,
    # what the servers report (monitoring.rules)
    "rule.app_5xx": PLATFORM,
    "rule.app_exceptions": PLATFORM,
    "rule.app_p95": PLATFORM,
    "rule.app_timeouts": PLATFORM,
    "rule.backup_overdue": PLATFORM,
    "rule.backup_role": PLATFORM,
    "rule.backup_session": PLATFORM,
    "rule.container_memory": PLATFORM,
    "rule.container_restarts": PLATFORM,
    "rule.containers_down": PLATFORM,
    "rule.cpu": PLATFORM,
    "rule.db_cache_hit": PLATFORM,
    "rule.db_connections": PLATFORM,
    "rule.db_deadlocks": PLATFORM,
    "rule.db_down": PLATFORM,
    "rule.db_locks": PLATFORM,
    "rule.db_long_queries": PLATFORM,
    "rule.db_ms": PLATFORM,
    "rule.db_oldest_tx": PLATFORM,
    "rule.disk": PLATFORM,
    "rule.disk_busy": PLATFORM,
    "rule.inodes": PLATFORM,
    "rule.jobs_failed": PLATFORM,
    "rule.load": PLATFORM,
    "rule.memory": PLATFORM,
    "rule.public_port": PLATFORM,
    "rule.reboot": PLATFORM,
    "rule.security_updates": PLATFORM,
    # releases and their mirror
    "release.client_rebuilt": PLATFORM,
    "release.mirror_failed": PLATFORM,
    "release.mirror_refused": PLATFORM,
    # work that finished well (services.tell)
    "server.prepared": PLATFORM,
    "deploy.succeeded": PLATFORM,
    "clients.domain_connected": PLATFORM,
}


def category_of(kind: str) -> str:
    return KINDS.get(kind, PLATFORM)


def in_category(category: str) -> Q:
    """The alerts of one tab, by kind."""
    if category == PLATFORM:  # and any kind the table does not know, as ``category_of``
        return ~Q(kind__in=[kind for kind, found in KINDS.items() if found != PLATFORM])
    return Q(kind__in=[kind for kind, found in KINDS.items() if found == category])
