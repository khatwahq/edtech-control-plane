"""fleet's permissions, discovered by rbac at startup (rbac/catalog.py). Scope ``all`` only: there is no owner field
on a client or a server yet. ``servers.set_host_key`` is dangerous: a server's address and SSH host-key fingerprint
decide where deployments go and which host is trusted (SECURITY_AND_PERMISSIONS.md §6.2), so a new holder waits 24 h
after a step-up, and losing it ends the holder's sessions, like every dangerous permission.

``clients.suspend`` (design/phase-3.md §4, PR 3i): suspend or un-suspend a client, which signs a features file with
or without ``suspended_mode`` through the signer. Dangerous (decision 32 B: a new grant waits 24 h), scope ``all``;
every use needs a fresh step-up (purpose ``clients.suspend``) and a written reason, tells every Owner and sends a
Telegram alert. Owners hold it through the system role. The catalog gives it to the Admin role (decision 32 C), but no
Admin role is created by code: an Owner who builds one decides.

``clients.go_live`` (SECURITY_AND_PERMISSIONS.md §4.4): the one ``uat -> live`` transition (``deployments.golive``).
Dangerous, scope ``all``; every use needs a fresh step-up (purpose ``clients.go_live``) and the client's slug typed.

``clients.contact_edit`` and ``clients.payment_edit`` (``deployments.site_settings``): the contact details and the
payment numbers on a client's own site. Dangerous, scope ``all``: a wrong number takes the students' money elsewhere.

``servers.access.manage`` (owner decision O4, 17 Dec; ``fleet.access_keys``): the list of people whose public SSH keys
go on new servers. Dangerous, scope ``all``; every change needs a fresh step-up and tells every Owner."""

PERMISSIONS = [
    {"key": "clients.view", "label": "View clients and their contacts"},
    {"key": "clients.manage", "label": "Create, edit, archive and restore clients and their contacts"},
    {
        "key": "clients.business_metrics",
        "label": "See a client's business numbers (counts and sums only), without any server access",
    },
    {"key": "servers.view", "label": "View servers"},
    {
        "key": "servers.manage",
        "label": (
            "Create, edit, assign, archive and restore servers, and put them in maintenance "
            "(not the address or host key once provisioned)"
        ),
    },
    {"key": "servers.costs", "label": "See and edit what each server costs"},
    {
        "key": "servers.set_host_key",
        "label": "Change a server's address or SSH host-key fingerprint after it leaves 'planned'",
        "dangerous": True,
    },
    {
        "key": "servers.access.manage",
        "label": "Choose whose SSH keys can log in to client servers",
        "dangerous": True,
    },
    {
        "key": "clients.go_live",
        "label": "Move a client from UAT to Live (the go-live transition)",
        "dangerous": True,
    },
    {
        "key": "clients.contact_edit",
        "label": "Change the contact details on a client's site",
        "dangerous": True,
    },
    {
        "key": "clients.payment_edit",
        "label": "See and change the payment numbers (InstaPay, wallet) on a client's site",
        "dangerous": True,
    },
    {
        "key": "clients.suspend",
        "label": "Suspend or un-suspend a client (signs a features file with or without suspended mode)",
        "dangerous": True,
    },
]
