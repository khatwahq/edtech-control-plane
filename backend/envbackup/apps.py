from django.apps import AppConfig


class EnvbackupConfig(AppConfig):
    """The sealed env backup vault (R27; DECISIONS.md, decision 51): age ciphertext of a client's env files, sealed to
    the company recovery key, stored append-only. The panel holds no private key and decrypts nothing. Not the ``vault``
    app, which encrypts the panel's own secret fields under a KEK."""

    name = "envbackup"
