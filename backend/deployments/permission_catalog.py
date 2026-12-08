"""deployments' permissions, discovered by rbac at startup (rbac/catalog.py; SECURITY_AND_PERMISSIONS.md §6.2).

All three are dangerous (a new holder waits 24 h, losing one ends the holder's sessions) and scope ``all`` only: a
client has no owner field yet, so no ``own`` scope can be offered. None is in a business role (decision 21).

- ``deploy.uat``: request, confirm, run, cancel and reconcile a deployment to a client that is not live (``uat``, or
  an internal staging client). Every request, confirmation and reconcile needs a fresh step-up.
- ``deploy.live``: the same for a ``live`` client. Checked first, but every live deploy is then refused
  (``live_gate_closed``) until the image-integrity gate (P10, PR 3j) is met (PHASES.md, "Gate: first live client").
- ``deploy.approve``: the second approver of decision 15 (rule 11). Reserved: it applies only to live deploys.
"""

PERMISSIONS = [
    {
        "key": "deploy.uat",
        "label": "Deploy a release to a client that is not live (uat or internal): request, confirm, run, reconcile",
        "dangerous": True,
    },
    {
        "key": "deploy.live",
        "label": "Deploy a release to a live client (refused for every client until the image-integrity gate, P10)",
        "dangerous": True,
    },
    {
        "key": "deploy.approve",
        "label": "Approve another person's live deploy (decision 15)",
        "dangerous": True,
        "reserved": "live deploys are refused until the image-integrity gate (P10, PR 3j); rule 11 comes with them",
    },
]
