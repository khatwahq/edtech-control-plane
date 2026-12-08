"""features' permission, discovered by rbac at startup (rbac/catalog.py).

``features.manage`` (design/phase-3.md §3.3, decision 27): define, edit, archive and restore packages, and choose the
package (or a custom set) a client is meant to have. Any role may hold it (no fixed role, no second approver). It is
**dangerous** (decision 32 B): a grant takes effect 24 h later, losing it ends the holder's sessions, and every use
needs a fresh step-up (purpose ``features.manage``) and is audited. Scope ``all`` only (§3.3: no per-client scope).

``features.sign`` (decision 36, design/signer.md §4, S1): ask the signer to turn a client's chosen set into a signed
file. Separate from ``features.manage``, so one person can prepare packages and another sign them. Dangerous (the 24 h
grant wait), scope ``all``; every request needs a fresh step-up (purpose ``features.sign``) and a written reason. Owners
hold it through the system role.
"""

PERMISSIONS = [
    {
        "key": "features.manage",
        "label": "Define feature packages and choose a client's package (record only: nothing is signed or delivered)",
        "dangerous": True,
    },
    {
        "key": "features.sign",
        "label": "Ask the panel's signer to sign a client's chosen features set (risky changes wait a 1 h hold)",
        "dangerous": True,
    },
]
