"""The currencies list for the tests of money. Their amounts are made up, in ``XXX``, ``XTS`` and ``XXY``: no real
currency, so no real price can be mistaken for one. New money needs a currency on the list (``core.currencies``), so
these tests put the three codes on it, beside the seeded ones, which a transactional test elsewhere may have flushed.
"""

from __future__ import annotations

import pytest

from catalogs.models import Currency

SEEDED = ("EGP", "USD", "EUR", "SAR", "AED", "GBP")
PLACEHOLDERS = ("XXX", "XTS", "XXY")


def offer(*codes: str) -> None:
    """Puts the codes on the list as rows. The panel's own form refuses some of them (no real currency, or not two
    decimals): a test names one here only to record money whose arithmetic it is about."""
    rows = [Currency(name=code, order=1_000) for code in codes]
    Currency.objects.bulk_create(rows, ignore_conflicts=True)  # guard: unscoped-ok: test


def hide(*codes: str) -> None:
    Currency.objects.filter(name__in=codes).update(is_active=False, is_default=False)  # guard: unscoped-ok: test


@pytest.fixture(autouse=True)
def placeholder_currencies(request):
    """For every test that uses the database, in the packages whose conftest imports this."""
    if request.node.get_closest_marker("django_db") or {"db", "transactional_db"} & set(request.fixturenames):
        request.getfixturevalue("db")
        offer(*SEEDED, *PLACEHOLDERS)
