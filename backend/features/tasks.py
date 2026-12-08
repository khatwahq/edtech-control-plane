"""Celery tasks of features (decision 36). Arguments are ids only, results are never stored (ARCHITECTURE.md §3).

``features.sign``, ``features.sign_due`` and ``features.renew_due`` go to the signer's queue ``sign`` (settings
``CELERY_TASK_ROUTES``), the one queue only the signer container consumes; ``features.chain_sign_events`` runs in the
default worker, which has ``DATA_KEK`` for the audit chain and the mail and Telegram channels."""

from celery import shared_task


@shared_task(name="features.sign", ignore_result=True)
def sign(request_id: str) -> None:
    """The signer decides one signing request (``features.signer.sign``)."""
    from . import signer

    signer.sign(request_id)


@shared_task(name="features.sign_due", ignore_result=True)
def sign_due() -> None:
    """Beat, every minute: held requests whose hold has ended, and requests whose task was lost."""
    from . import signer

    signer.sign_due()


@shared_task(name="features.renew_due", ignore_result=True)
def renew_due() -> None:
    """Beat, hourly: files with 10 days or fewer left are renewed (design/phase-3.md §3.6)."""
    from . import signer

    signer.renew_due()


@shared_task(name="features.chain_sign_events", ignore_result=True)
def chain_sign_events() -> None:
    """Beat, every minute, and sent by the signer at commit: its events become audit events, alerts and notices."""
    from . import signing

    signing.chain_sign_events()
