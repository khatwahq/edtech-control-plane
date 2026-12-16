"""onboarding's permissions, discovered by rbac at startup (rbac/catalog.py).

``clients.onboard`` (scope ``all``): use the onboarding wizard (start one for a client, fill its steps, download the
brand files). It has NO role default: an Owner assigns it to the people who onboard clients. Not dangerous in W-1: it
writes drafts only. The step that opens the platform's pull request (a later PR, behind a feature flag) is the one
that will need more care.
"""

PERMISSIONS = [
    {
        "key": "clients.onboard",
        "label": "Onboard a new client with the guided wizard (fill its steps, prepare its brand files)",
    },
]
