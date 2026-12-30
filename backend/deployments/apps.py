from django.apps import AppConfig


class DeploymentsConfig(AppConfig):
    """The deploy engine (design/phase-3.md §5, PR 3f): jobs, deployments, pre-checks, the dry-run, the confirmation,
    the run, deploy.sh's exit map, verify and reconcile. It never opens SSH itself: the ssh-worker's tasks
    (``remote.deploy_jobs``) call ``remote`` and report back through ``deployments.services``."""

    name = "deployments"

    def ready(self):
        from fleet import services as fleet
        from onboarding import services as onboarding

        from . import deploy_check, prepare_check, provisioning

        onboarding.register_check("prepare", prepare_check.check, prepare_check.statuses)
        onboarding.register_check("deploy", deploy_check.check, deploy_check.statuses)
        fleet.register_domain_hold(provisioning.domain_hold)
