"""The figures of the Learning report (board 78; docs/design/DATA_LAYER.md §13.3, §13.4), added up from the documents of
some clients over some days. Read only; the page's own endpoint asks for them.

**Adding up what is partly withheld.** A total is ``{"value", "withheld"}``: the sum of the numbers that were given, and
how many were not. With ``withheld`` above 0 the page says "at least". A total of nothing given is ``None``, never 0.
A share is made only of rows that give both of its numbers, and says how many it covers (``of``).

**Counts and states.** Counts of the days are added. A state is read from the newest day of the period that has one, for
each client; two states are never added over time."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable
from datetime import date, timedelta

from core.periods import month_of, next_month

from .document import DEVICE_KEYS, MINIMUM, SMALL
from .models import VIEW, LearningDocument

WEEKS = 8
EASY, MEDIUM = 8000, 6000  # of the possible marks, in basis points; hard is below (§13.4, proposed)
MAX_EXAMS = 50


class Total:
    """A sum that remembers what was left out of it."""

    __slots__ = ("given", "value", "withheld")

    def __init__(self):
        self.value = self.given = self.withheld = 0

    def add(self, number) -> None:
        if type(number) is int:
            self.value += number
            self.given += 1
        elif number is not None:
            self.withheld += 1

    def data(self) -> dict | None:
        if not self.given and not self.withheld:
            return None  # not measured
        return {"value": self.value if self.given else None, "withheld": self.withheld}


class Share:
    """``part`` of ``whole``, over the rows that give both."""

    __slots__ = ("part", "whole", "withheld")

    def __init__(self):
        self.part = self.whole = self.withheld = 0

    def add(self, part, whole) -> None:
        if type(part) is int and type(whole) is int:
            self.part += part
            self.whole += whole
        elif part is not None and whole is not None:
            self.withheld += 1

    @property
    def bp(self) -> int | None:
        return round(self.part * 10_000 / self.whole) if self.whole else None

    def data(self) -> dict:
        return {"share_bp": self.bp, "of": self.whole, "withheld": self.withheld}


def figures(user, client_ids: Iterable, first: date, last: date) -> dict:
    """The caller holds ``clients.business_metrics``; ``client_ids`` are the clients its page is about."""
    client_ids = list(client_ids)
    states = _states(user, client_ids, first, last)
    days = _Days(first, last)
    for client, day, data in _documents(user, client_ids, first, last):
        days.add(client, day, data)
    return {
        "clients": len(client_ids),
        "measured": len(days.clients),
        "days": days.count,  # of all clients together: a client sends one for each day
        "paying": _paying(states.values()),
        "weeks": _weeks(user, client_ids, last),
        "lectures": _lectures(states.values()),
        "exams": days.exams(),
        "hours": days.hours(),
        "devices": days.devices(),
        "cohorts": _cohorts(states),
        "truncated": sorted(days.truncated),  # a cap was reached somewhere: not everything is in the figures
    }


# --- reading ---------------------------------------------------------------------------------------------------------


def _held(user, client_ids):
    return LearningDocument.objects.for_user(user, VIEW).filter(client_id__in=client_ids)


def _documents(user, client_ids, first: date, last: date):
    """``(client, day, document)``: the highest revision of each day."""
    newest = (
        _held(user, client_ids)
        .filter(day__range=(first, last))
        .order_by("client_id", "day", "-revision")
        .distinct("client_id", "day")
    )
    for row in newest.values_list("client_id", "day", "payload").iterator(chunk_size=50):
        yield row[0], row[1], json.loads(bytes(row[2]))


def _states(user, client_ids, first: date, last: date) -> dict:
    """``{client: (day, state)}``: the newest state of each client in those days."""
    newest = (
        _held(user, client_ids)
        .filter(day__range=(first, last), has_state=True)
        .order_by("client_id", "-day", "-revision")
        .distinct("client_id")
    )
    return {
        client: (day, json.loads(bytes(payload))["state"])
        for client, day, payload in newest.values_list("client_id", "day", "payload")
    }


# --- the states ------------------------------------------------------------------------------------------------------


def _paying(states) -> dict:
    """Of the students active in 30 days: those who paid in them, and those with paid access (P3: both)."""
    paid, access = Share(), Share()
    for _day, state in states:
        activity = state["activity"]
        paid.add(activity["active_and_paid_30d"], activity["active_30d"])
        access.add(activity["active_with_paid_access"], activity["active_30d"])
    return {"paid_30d": paid.data(), "with_paid_access": access.data()}


def _weeks(user, client_ids, last: date) -> list[dict]:
    """The last weeks, oldest first, each as its newest night has it. A client without a night in a week is not in it,
    and ``measured`` says so: a week with fewer clients is no fall."""
    rows = []
    for back in range(WEEKS - 1, -1, -1):
        end = last - timedelta(days=7 * back)
        totals = {name: Total() for name in ("active_30d", "paid_30d", "with_paid_access")}
        states = _states(user, client_ids, end - timedelta(days=6), end)
        for _day, state in states.values():
            for name, total in totals.items():
                total.add(state["activity"][name])
        rows.append(
            {"to": end.isoformat(), "measured": len(states), **{name: total.data() for name, total in totals.items()}}
        )
    return rows


def _lectures(states) -> list[dict]:
    """How many of those who started a course reached its lecture n, over all courses that have one. The counts are
    added, not the percentages."""
    curve: dict[int, Share] = defaultdict(Share)
    courses: dict[int, int] = defaultdict(int)
    for _day, state in states:
        for course in state["courses"]:
            lectures = course["lectures"]
            for number, lecture in enumerate(lectures, start=1):
                curve[number].add(lecture["reached"], lectures[0]["reached"])
                courses[number] += 1
    return [{"lecture": number, "courses": courses[number], **curve[number].data()} for number in sorted(curve)]


def _cohorts(states: dict) -> list[dict]:
    """By month of joining: the students, and the share active in each calendar month after it that has ended."""
    joined: dict[str, Total] = defaultdict(Total)
    active: dict[str, dict[int, Share]] = defaultdict(lambda: defaultdict(Share))
    for day, state in states.values():
        for row in state["cohorts"]:
            joined[row["month"]].add(row["joined"])
            month = date.fromisoformat(f"{row['month']}-01")
            for after, number in enumerate(row["active"], start=1):
                month = next_month(month)
                if next_month(month) - timedelta(days=1) <= day:  # a running month says nothing yet
                    active[row["month"]][after].add(number, row["joined"])
    return [
        {
            "month": month,
            "joined": joined[month].data(),
            "after": [{"months": after, **share.data()} for after, share in sorted(active[month].items())],
        }
        for month in sorted(joined)
    ]


# --- the counts of the days ------------------------------------------------------------------------------------------


class _Exam:
    def __init__(self):
        self.attempts, self.retakes, self.passed, self.marks = Total(), Total(), Share(), Share()
        # the days that had fewer than 10 students, by month, and by month and question
        self.small: dict[date, int] = defaultdict(int)
        self.small_questions: dict[tuple, int] = defaultdict(int)

    def add(self, row: dict) -> None:
        self.attempts.add(row["attempts"])
        self.retakes.add(row["retakes"])
        self.passed.add(row["passed"], row["with_pass_mark"])

    def settle(self) -> None:
        """The small days that no month's rest has made good stay withheld."""
        self.attempts.withheld += sum(self.small.values())
        self.passed.withheld += sum(self.small.values())
        self.marks.withheld += sum(self.small_questions.values())


class _Days:
    def __init__(self, first: date, last: date):
        self.first, self.last = first, last
        self.clients: set = set()
        self.count = 0
        self.truncated: set[str] = set()
        self._devices = {name: Total() for name in DEVICE_KEYS}
        self._exams: dict[tuple, _Exam] = defaultdict(_Exam)
        # (client, weekday, hour): the days measured, and the total
        self._hours: dict[tuple, list] = defaultdict(lambda: [0, Total()])

    def add(self, client, day: date, data: dict) -> None:
        self.clients.add(client)
        self.count += 1
        self.truncated.update(data["truncated"])
        counts = data["counts"]
        for hour, number in enumerate(counts["hours"] or ()):
            if number is not None:
                cell = self._hours[client, day.isoweekday(), hour]
                cell[0] += 1
                cell[1].add(number)
        for name, number in (counts["devices"] or {}).items():
            self._devices[name].add(number)
        for row in counts["exams"]:
            exam = self._exams[client, row["id"]]
            if row["attempts"] in (SMALL,):
                exam.small[month_of(day)] += 1
            else:
                exam.add(row)
        for row in counts["questions"]:
            exam = self._exams[client, row["exam_id"]]
            if row["answered"] in (SMALL,):
                exam.small_questions[month_of(day), row["id"]] += 1
            else:
                exam.marks.add(row["marks_earned"], row["marks_possible"])
        # A month's withheld days, added up: only when the whole month is asked for, as they may be any of its days.
        if data["rest"] is not None and self.first <= month_of(day):
            for row in data["rest"]["exams"]:
                exam = self._exams[client, row["id"]]
                exam.add(row)
                exam.small.pop(month_of(day), None)
            for row in data["rest"]["questions"]:
                exam = self._exams[client, row["exam_id"]]
                exam.marks.add(row["marks_earned"], row["marks_possible"])
                exam.small_questions.pop((month_of(day), row["id"]), None)

    def exams(self) -> dict:
        """The hardest first; an exam whose difficulty is not known comes last."""
        rows = []
        for (client, exam_id), exam in self._exams.items():
            exam.settle()
            hard = exam.marks.bp
            rows.append(
                {
                    "client": str(client),
                    "exam": exam_id,
                    "attempts": exam.attempts.data(),
                    "retakes": exam.retakes.data(),
                    "passed": exam.passed.data(),
                    "marks": exam.marks.data(),
                    "difficulty": None
                    if hard is None
                    else "easy"
                    if hard >= EASY
                    else "medium"
                    if hard >= MEDIUM
                    else "hard",
                }
            )
        rows.sort(key=lambda row: (row["marks"]["share_bp"] is None, row["marks"]["share_bp"] or 0, str(row["exam"])))
        whole = Share()
        for exam in self._exams.values():
            whole.part += exam.passed.part
            whole.whole += exam.passed.whole
            whole.withheld += exam.passed.withheld
        return {"rows": rows[:MAX_EXAMS], "count": len(rows), "passed": whole.data()}

    def hours(self) -> list[dict] | None:
        """The usual number of active students in each hour of each weekday: a client's average over its days, and the
        clients added. ``None``: no client's platform measures it. An average may fall under 10 where no count does: it
        is withheld then, like a count."""
        if not self._hours:
            return None
        cells: dict[tuple, list] = defaultdict(lambda: [0.0, 0])  # the average, the numbers not given
        for (_client, weekday, hour), (days, total) in self._hours.items():
            cell = cells[weekday, hour]
            cell[0] += total.value / days
            cell[1] += total.withheld
        rows = []
        for (weekday, hour), (average, withheld) in sorted(cells.items()):
            value = round(average)
            if value < MINIMUM and (average or withheld):
                value, withheld = None, withheld or 1
            rows.append({"weekday": weekday, "hour": hour, "value": value, "withheld": withheld})
        return rows

    def devices(self) -> dict | None:
        found = {name: total.data() for name, total in self._devices.items()}
        return None if all(value is None for value in found.values()) else found
