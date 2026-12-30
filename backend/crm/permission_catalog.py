"""crm's permissions, discovered by rbac at startup (rbac/catalog.py; docs/design/crm.md §4.2). Only ``crm.import``
is dangerous.

- ``crm.view`` / ``crm.manage`` allow ``own``: the prospects whose ``assignee`` is the user (§4.1; the creator is not
  an owner). Contact data is read only through the audited, throttled reveal, which needs ``crm.manage``.
- ``crm.assign`` is ``all`` only: assignment is a grant (SECURITY_AND_PERMISSIONS.md §6.1 rule 10), checked on every
  path with the three checks of §4.1.
- ``crm.erase`` (erasure on request, with a step-up at each use) is registered now and built by a later PR.
- ``pipeline.configure`` (``all`` only): adding, renaming, reordering, recolouring, deactivating and reactivating
  stages, lost reasons and sources (PR C7, ``crm.pipeline``). Its holders also read the pipeline
  (``/api/crm/options/``).
- ``crm.import`` (``all`` only, dangerous as ``crm.export`` is, so at install only Owners hold it): a file of leads at
  once (``crm.lead_import``). It gives nothing on its own: creating leads still needs ``crm.manage``.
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
    {
        "key": "pipeline.configure",
        "label": "Edit the sales pipeline: stages, lost reasons and sources",
    },
    {
        "key": "crm.import",
        "label": "Import leads from a file (also needs crm.manage; step-up at each import)",
        "dangerous": True,
    },
]
