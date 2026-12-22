"""deployments' permissions, discovered by rbac at startup (rbac/catalog.py; SECURITY_AND_PERMISSIONS.md §6.2).

All three are dangerous (a new holder waits 24 h, losing one ends the holder's sessions) and scope ``all`` only: a
client has no owner field yet, so no ``own`` scope can be offered. None is in a business role (decision 21).

- ``deploy.uat``: request, confirm, run, cancel and reconcile a deployment to a client that is not live (``uat``, or
  an internal staging client). Every request, confirmation and reconcile needs a fresh step-up.
- ``deploy.live``: the same for a ``live`` client, one that went live through the audited transition and only with a
  signed release both the panel and the server verified (decision 55).
- ``deploy.approve``: the second approver of decision 15 (rule 11), for live deploys; reads deployments too.
"""

PERMISSIONS = [
    {
        "key": "deploy.uat",
        "label": "Deploy a release to a client that is not live (uat or internal): request, confirm, run, reconcile",
        "dangerous": True,
    },
    {
        "key": "deploy.live",
        "label": "Deploy a signed release to a live client (another person approves)",
        "dangerous": True,
    },
    {
        "key": "deploy.approve",
        "label": "Approve another person's live deploy (decision 15)",
        "dangerous": True,
    },
]
