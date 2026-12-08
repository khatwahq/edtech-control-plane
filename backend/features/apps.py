from django.apps import AppConfig


class FeaturesConfig(AppConfig):
    """Feature packages (design/phase-3.md §3.4, the package part of PR 3d), **record only**: the panel's copy of the
    platform's feature catalog, named packages of catalog keys, and the package each client is *meant* to have.

    Nothing here signs, writes or delivers a features file: there is no signer, no ``SIGN_KEK``, no ``FeatureFile`` and
    no SSH call (signing and delivery come in PRs 3d and 3h). A client's chosen package is not what its server runs."""

    name = "features"
