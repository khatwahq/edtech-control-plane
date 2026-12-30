"""The wizard's optional video step: does the client have a library at the video service now?

Read only, from the panel's own record of the link; the service is not asked. It needs ``video.view``. A fixed code and
a status only. The wizard has the step only while ``library_jobs.enabled`` says so (``apps.py``).
"""

from __future__ import annotations

from rbac import services as rbac

from .models import VIEW, VideoLibrary

OK = "ok"
WARN = "warn"
OFF = "off"


def check(user, client_id) -> tuple[str, str]:
    return _answers(user, [client_id], rbac.effective_permissions(user))[client_id]


def statuses(user, client_ids, held) -> dict:
    return {client_id: status for client_id, (_, status) in _answers(user, client_ids, held).items()}


def _answers(user, client_ids, held) -> dict:
    """``{client id: (code, status)}``, in a number of queries that does not depend on the number of clients."""
    if VIEW not in held:
        return dict.fromkeys(client_ids, ("hidden", OFF))
    libraries = VideoLibrary.objects.for_user(user, VIEW).filter(client_id__in=client_ids, unlinked_at__isnull=True)
    linked = set(libraries.values_list("client_id", flat=True))
    return {pk: ("library_linked", OK) if pk in linked else ("library_missing", WARN) for pk in client_ids}
