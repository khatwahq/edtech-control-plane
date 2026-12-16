"""crm's permissions, discovered by rbac at startup (rbac/catalog.py; docs/design/crm.md §4.2). None is dangerous.

- ``crm.view`` / ``crm.manage`` allow ``own``: the prospects whose ``assignee`` is the user (§4.1; the creator is not
  an owner). Contact data is read only through the audited, throttled reveal, which needs ``crm.manage``.
- ``crm.assign`` is ``all`` only: assignment is a grant (SECURITY_AND_PERMISSIONS.md §6.1 rule 10), checked on every
  path with the three checks of §4.1.
- ``crm.erase`` (erasure on request, with a step-up at each use) is registered now and built by a later PR.
- ``pipeline.configure`` (``all`` only): adding, renaming, reordering, recolouring, deactivating and reactivating
  stages, lost reasons and sources (PR C7, ``crm.pipeline``). Its holders also read the pipeline
  (``/api/crm/options/``).
- PR C-A, the lead lists' actions, each its OWN key and none a default of any role (the owner assigns them; the system
  Owner role holds every catalog key, as always). ``archive``, ``delete``, ``restore``, ``view_deleted`` and
  ``view_rotated`` allow ``own`` (the leads assigned to the holder); ``purge``, ``duplicates`` and
  ``rotation_settings`` are ``all`` only. ``purge`` is typed-confirm and audited, not a step-up one: see §12.
"""

PERMISSIONS = [
    {"key": "crm.view", "label": "View leads (without contact data)", "scopes": ("all", "own")},
    {
        "key": "crm.manage",
        "label": "Create and edit leads, move their stage, mark them lost or reopen them, reveal their contacts",
        "scopes": ("all", "own"),
    },
    {"key": "crm.assign", "label": "Assign, reassign and unassign leads (also in bulk)"},
    {
        "key": "crm.erase",
        "label": "Erase a lead's personal data on request (step-up at each use)",
        "reserved": "erasure on request is built by PR C8 (docs/design/crm.md §2.7), waiting for CQ4",
    },
    {"key": "crm.archive", "label": "Archive and unarchive leads (single and bulk)", "scopes": ("all", "own")},
    {
        "key": "crm.delete",
        "label": "Delete leads (they move to Deleted and can be restored)",
        "scopes": ("all", "own"),
    },
    {"key": "crm.restore", "label": "Restore deleted leads", "scopes": ("all", "own")},
    {"key": "crm.view_deleted", "label": "See the Deleted list", "scopes": ("all", "own")},
    {"key": "crm.view_rotated", "label": "See the Rotated list", "scopes": ("all", "own")},
    {"key": "crm.purge", "label": "Delete deleted leads for good (typed confirmation, no way back)"},
    {"key": "crm.duplicates", "label": "See the duplicate cases, find them and decide each one"},
    {"key": "crm.rotation_settings", "label": "Turn the lead rotation on or off and set its minutes"},
    {
        "key": "pipeline.configure",
        "label": "Edit the sales pipeline: stages, lost reasons and sources",
    },
]
