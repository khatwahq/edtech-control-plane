from django.apps import AppConfig


class DeploymentsConfig(AppConfig):
    """The deploy engine (design/phase-3.md §5, PR 3f): jobs, deployments, pre-checks, the dry-run, the confirmation,
    the run, deploy.sh's exit map, verify and reconcile. It never opens SSH itself: the ssh-worker's tasks
    (``remote.deploy_jobs``) call ``remote`` and report back through ``deployments.services``."""

    name = "deployments"

    def ready(self):
        from onboarding import services as onboarding

        from . import prepare_check

        onboarding.register_check("prepare", prepare_check.check)
