"""The env backup vault's permissions (R27, decision 51), scope ``all``. Uploading takes a step-up. Downloading is
dangerous (a new holder waits 24 h) and takes a step-up: the file is ciphertext, but it is a client's whole secret
configuration for whoever also holds the recovery key."""

PERMISSIONS = [
    {"key": "env_backups.view", "label": "See which clients have a sealed env recovery copy and their restore drills"},
    {"key": "env_backups.upload", "label": "Upload a sealed env recovery copy"},
    {"key": "env_backups.download", "label": "Download a sealed env recovery copy", "dangerous": True},
    {"key": "env_backups.drill", "label": "Record the result of a restore drill"},
]
