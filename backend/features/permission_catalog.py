"""features' permission, discovered by rbac at startup (rbac/catalog.py).

``features.manage`` (design/phase-3.md §3.3, decision 27): define, edit, archive and restore packages, and choose the
package (or a custom set) a client is meant to have. Any role may hold it (no fixed role, no second approver). It is
**dangerous** (decision 32 B): a grant takes effect 24 h later, losing it ends the holder's sessions, and every use
needs a fresh step-up (purpose ``features.manage``) and is audited. Scope ``all`` only (§3.3: no per-client scope).
"""

PERMISSIONS = [
    {
        "key": "features.manage",
        "label": "Define feature packages and choose a client's package (record only: nothing is signed or delivered)",
        "dangerous": True,
    },
]
