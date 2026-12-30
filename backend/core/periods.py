"""The reporting period of the aggregate endpoints: ``period=`` one of ``7d``, ``30d``, ``this_month``, ``last_month``,
``this_year``, ``custom`` (with ``from`` and ``to``, ``YYYY-MM-DD``, both days included) or ``lifetime``.

Days are calendar days of the panel's ``TIME_ZONE`` (Africa/Cairo). ``lifetime`` has no first day: the endpoint takes
the earliest day it holds data for, and aggregates in the database. A series by month is never longer than
``MAX_MONTHS``."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework.exceptions import ValidationError

PERIODS = ("7d", "30d", "this_month", "last_month", "this_year", "custom", "lifetime")
MAX_MONTHS = 120  # the longest monthly series an answer holds: the newest months are kept
EARLIEST = date(2000, 1, 1)  # a custom range starts no earlier


@dataclass(frozen=True)
class Period:
    name: str
    first: date | None  # None: lifetime, until the endpoint reads its earliest day (``since``)
    last: date

    def since(self, earliest: date | None) -> date:
        """The first day of the period. ``lifetime``: the earliest day with data, else the last day."""
        if self.first is not None:
            return self.first
        return min(earliest, self.last) if earliest is not None else self.last

    def data(self, first: date) -> dict:
        return {"name": self.name, "from": first.isoformat(), "to": self.last.isoformat()}


def month_of(day: date) -> date:
    return day.replace(day=1)


def next_month(month: date) -> date:
    return (month.replace(day=28) + timedelta(days=4)).replace(day=1)


def months_between(first: date, last: date) -> list[date]:
    """The months the days ``first``..``last`` touch, oldest first."""
    months = [month_of(first)]
    while months[-1] < month_of(last):
        months.append(next_month(months[-1]))
    return months


def _day(params, name: str) -> date:
    try:
        value = parse_date(params.get(name, ""))
    except ValueError:  # well formed, no such day
        value = None
    if value is None:
        raise ValidationError({name: ["Give a day, YYYY-MM-DD."]})
    return value


def parse_period(params, today: date | None = None) -> Period | None:
    """The period the query asks for, or None without ``period`` (the endpoint's own default). ``ValidationError``
    (400) for anything else."""
    name = params.get("period")
    if name is None:
        if "from" in params or "to" in params:
            raise ValidationError({"period": ["from and to go with period=custom."]})
        return None
    if name not in PERIODS:
        raise ValidationError({"period": [f"One of {', '.join(PERIODS)}."]})
    if name != "custom" and ("from" in params or "to" in params):
        raise ValidationError({"period": ["from and to go with period=custom."]})
    today = today or timezone.localdate()
    month = month_of(today)
    if name == "custom":
        first, last = _day(params, "from"), _day(params, "to")
        if first < EARLIEST:
            raise ValidationError({"from": [f"No earlier than {EARLIEST.isoformat()}."]})
        if first > today:
            raise ValidationError({"from": ["Not after today."]})
        if last < first:
            raise ValidationError({"to": ["Not before from."]})
        return Period(name, first, min(last, today))
    if name == "lifetime":
        return Period(name, None, today)
    if name == "last_month":
        end = month - timedelta(days=1)
        return Period(name, month_of(end), end)
    first = {
        "7d": today - timedelta(days=6),
        "30d": today - timedelta(days=29),
        "this_month": month,
        "this_year": date(today.year, 1, 1),
    }[name]
    return Period(name, first, today)
