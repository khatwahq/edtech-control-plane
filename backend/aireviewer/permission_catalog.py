"""aireviewer's permissions (decision 52), discovered by rbac at startup (rbac/catalog.py). Scope ``all`` only: a client
has no account-manager field. Owners hold them through the system role; no other role gets them at install.

``manage`` and ``keys`` are dangerous (the 24 h grant wait, Owner notices, a fresh step-up for every write): quota and
extra minutes are money, and a key lets its holder spend a client's minutes."""

PERMISSIONS = [
    {
        "key": "aireviewer.view",
        "label": "See the AI Speaking Reviewer: clients' plans, usage, key list and requests for extra minutes",
    },
    {
        "key": "aireviewer.manage",
        "label": (
            "Set up a client on the AI Speaking Reviewer, change its minutes or suspend it, and approve or reject "
            "requests for extra minutes"
        ),
        "dangerous": True,
    },
    {"key": "aireviewer.keys", "label": "Issue and revoke a client's AI Speaking Reviewer keys", "dangerous": True},
    {"key": "aireviewer.costs", "label": "See what a client's AI Speaking Reviewer usage costs us"},
]
