"""video's permissions, discovered by rbac at startup (rbac/catalog.py). Scope ``all`` only: a client has no
account-manager field. Owners hold them through the system role; no other role gets them at install.

``manage`` is dangerous (the 24 h grant wait, Owner notices, a fresh step-up for every write but the typed GPU
minutes): a plan is what a client pays. A new cost list or selling price list needs ``costs`` and an Owner; so does a
plan with no margin (``manage`` and an Owner)."""

PERMISSIONS = [
    {"key": "video.view", "label": "See the clients' video libraries and video plans, without prices"},
    {"key": "video.manage", "label": "Link a client's video library and set its video plan", "dangerous": True},
    {"key": "video.costs", "label": "See what the video service costs us, and what each client pays for it"},
]
