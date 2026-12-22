"""cloudflare's permissions, discovered by rbac at startup (rbac/catalog.py).

``clients.domain.manage`` (scope ``all``, **dangerous**: the grant waits 24 h, Owners are told): put a client's domain
on Cloudflare (decision 50). It changes where the client's domain points, so every write needs a fresh step-up
(``clients.domain_manage``). Reading the state also works with ``clients.view``. No role default: an Owner assigns it.
"""

PERMISSIONS = [
    {
        "key": "clients.domain.manage",
        "label": "Put a client's domain on Cloudflare: its zone, DNS records, SSL mode and cache rules",
        "dangerous": True,
    },
]
