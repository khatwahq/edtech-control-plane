from django.apps import AppConfig


class LearningConfig(AppConfig):
    """The daily learning documents of the clients' platforms (docs/design/DATA_LAYER.md §13): counts only, signed,
    kept as they came. Off unless the panel's switch and the client's are both on."""

    name = "learning"
