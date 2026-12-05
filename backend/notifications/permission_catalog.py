"""notifications' permissions, discovered by rbac at startup (rbac/catalog.py). Scope ``all`` only: an alert has no
owner field (its subject is a server, a client or the panel), so there are no "own" alerts yet. Neither is dangerous:
reading an alert changes nothing, and acknowledging one only records who has seen it (it silences nothing)."""

PERMISSIONS = [
    {"key": "alerts.view", "label": "View alerts, and receive them by email"},
    {"key": "alerts.ack", "label": "View and acknowledge alerts, and receive them by email"},
]
