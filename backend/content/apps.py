from django.apps import AppConfig


class ContentConfig(AppConfig):
    """A client's words, contacts, pictures and landing page as data (docs/design/client-content.md): the draft, the
    pictures and the frozen versions. Off unless ``CLIENT_CONTENT_ENABLED``. It signs nothing and reaches no server."""

    name = "content"
