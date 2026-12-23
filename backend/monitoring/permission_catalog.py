"""monitoring's permissions, discovered by rbac at startup (rbac/catalog.py). ``servers.secrets`` is dangerous: a
report token lets its holder post reports for a server (design/observability.md §5.1, §9), so it follows the rules of
``servers.set_host_key``: a new holder waits 24 h after the granter's step-up, losing it ends the holder's sessions,
and every use needs a fresh step-up (purpose ``servers.secrets``). Until tokens are delivered over SSH (O2b), issuing
and rotating also need an Owner, who sees the new token once."""

PERMISSIONS = [
    {
        "key": "servers.provider",
        "label": "See what Contabo reports of the tagged servers (with a server permission) and ask for a fresh read",
    },
    {
        "key": "monitoring.limits",
        "label": "Edit alert limits (fleet values and per-server overrides) inside their hard bounds",
    },
    {
        "key": "servers.secrets",
        "label": "Issue, rotate and revoke a server's report token (issue and rotate: Owners only until SSH delivery)",
        "dangerous": True,
    },
]
