from django.apps import AppConfig


class ReleasesConfig(AppConfig):
    """The platform's releases, read from GitHub by polling and recorded only (DECISIONS.md, decision 18): nothing here
    trusts a release for a deployment. ``releases.github`` is the only module of the project with network code."""

    name = "releases"
