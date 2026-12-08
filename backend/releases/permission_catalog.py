"""releases' permissions, discovered by rbac at startup (rbac/catalog.py). Scope ``all`` only, not dangerous: a
release is a record, not something deployments trust yet (SECURITY_AND_PERMISSIONS.md §6.2b)."""

PERMISSIONS = [
    {"key": "releases.view", "label": "View releases and the state of the release poll"},
    {
        "key": "releases.manage",
        "label": "Poll GitHub for releases now, withdraw and restore releases, mirror a release into the registry",
    },
]
