"""Test-only permissions, discovered by rbac like any app's (rbac/catalog.py). Never in a real deployment: the app is
installed by config/settings/test.py only."""

PERMISSIONS = [
    {"key": "scopedapp.notes_view", "label": "View notes (test app)", "scopes": ("all", "own")},
]
