"""fleet's permissions, discovered by rbac at startup (rbac/catalog.py). Scope ``all`` only: there is no owner field
on a client or a server yet. ``servers.set_host_key`` is dangerous: a server's address and SSH host-key fingerprint
decide where deployments go and which host is trusted (SECURITY_AND_PERMISSIONS.md §6.2), so a new holder waits 24 h
after a step-up, and losing it ends the holder's sessions, like every dangerous permission."""

PERMISSIONS = [
    {"key": "clients.view", "label": "View clients and their contacts"},
    {"key": "clients.manage", "label": "Create, edit, archive and restore clients and their contacts"},
    {
        "key": "clients.business_metrics",
        "label": "See a client's business numbers (counts and sums only), without any server access",
    },
    {"key": "servers.view", "label": "View servers"},
    {
        "key": "servers.manage",
        "label": (
            "Create, edit, assign, archive and restore servers, and put them in maintenance "
            "(not the address or host key once provisioned)"
        ),
    },
    {"key": "servers.costs", "label": "See and edit what each server costs"},
    {
        "key": "servers.set_host_key",
        "label": "Change a server's address or SSH host-key fingerprint after it leaves 'planned'",
        "dangerous": True,
    },
]
