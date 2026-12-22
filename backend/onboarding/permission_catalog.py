"""onboarding's permissions, discovered by rbac at startup (rbac/catalog.py).

``clients.onboard`` (scope ``all``): use the onboarding wizard (start one for a client, fill its steps, download the
brand files). It has NO role default: an Owner assigns it to the people who onboard clients. Not dangerous in W-1: it
writes drafts only. The step that opens the platform's pull request (a later PR, behind a feature flag) is the one
that will need more care.

``clients.brand.edit`` (scope ``all``, **dangerous**: the grant waits 24 h, Owners are told; W-2, owner 16 Dec 17:11):
edit an EXISTING client's brand. The panel's bot then pushes one commit to the platform repository and merges it once
the platform's guard has passed it, so a confirm needs a fresh step-up (``clients.brand_edit``) every time. No role
default: an Owner assigns it.
"""

PERMISSIONS = [
    {
        "key": "clients.onboard",
        "label": "Onboard a new client with the guided wizard (fill its steps, prepare its brand files)",
    },
    {
        "key": "clients.brand.edit",
        "label": (
            "Edit an existing client's brand (name, colours, fonts, logo, contact details); once confirmed, the panel "
            "sends it to the platform and merges it when the platform's checks pass"
        ),
        "dangerous": True,
    },
]
