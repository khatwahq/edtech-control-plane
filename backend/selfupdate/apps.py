from django.apps import AppConfig


class SelfupdateConfig(AppConfig):
    """The panel side of panel self-update (R1; DECISIONS.md, decision 53; docs/design/panel-self-update.md): an Owner
    asks for a preview and then an update, a second Owner approves (or an Owner alone, with a written reason), and the
    default worker leaves the one-line request for the host's dispatcher and reads its answer. OFF unless
    ``PANEL_SELF_UPDATE`` is set."""

    name = "selfupdate"
