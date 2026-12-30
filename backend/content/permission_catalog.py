"""content's permissions, discovered by rbac at startup (rbac/catalog.py). Scope ``all`` only: a client has no
account-manager field. Owners hold them through the system role; no other role gets them at install.

``publish`` is dangerous: it decides what a client's public website says, its phone numbers included."""

PERMISSIONS = [
    {"key": "content.view", "label": "See a client's website content: its draft, pictures and versions"},
    {"key": "content.edit", "label": "Edit the draft of a client's website content and upload its pictures"},
    {"key": "content.publish", "label": "Publish a client's website content to its servers", "dangerous": True},
]
