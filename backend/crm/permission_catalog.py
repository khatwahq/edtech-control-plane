"""crm's permissions, discovered by rbac at startup (rbac/catalog.py; docs/design/crm.md §4.2). None is dangerous.

- ``crm.view`` / ``crm.manage`` allow ``own``: the prospects whose ``assignee`` is the user (§4.1; the creator is not
  an owner). Contact data is read only through the audited, throttled reveal, which needs ``crm.manage``.
- ``crm.assign`` is ``all`` only: assignment is a grant (SECURITY_AND_PERMISSIONS.md §6.1 rule 10), checked on every
  path with the three checks of §4.1.
- ``crm.erase`` (erasure on request, with a step-up at each use) and ``pipeline.configure`` (editing stages, lost
  reasons and sources) are registered now and built by later PRs.
"""

PERMISSIONS = [
    {"key": "crm.view", "label": "View prospects (without contact data)", "scopes": ("all", "own")},
    {
        "key": "crm.manage",
        "label": "Create and edit prospects, move their stage, mark them lost or reopen them, reveal their contacts",
        "scopes": ("all", "own"),
    },
    {"key": "crm.assign", "label": "Assign, reassign and unassign prospects (also in bulk)"},
    {
        "key": "crm.erase",
        "label": "Erase a prospect's personal data on request (step-up at each use)",
        "reserved": "erasure on request is built by PR C8 (docs/design/crm.md §2.7), waiting for CQ4",
    },
    {
        "key": "pipeline.configure",
        "label": "Edit the sales pipeline: stages, lost reasons and sources",
        "reserved": "editing stages, lost reasons and sources is PR C7 (docs/design/crm.md §2.2), waiting for CQ1/CQ2",
    },
]
