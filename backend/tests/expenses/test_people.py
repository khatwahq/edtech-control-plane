"""Who recorded and reversed an expense, who added and withdrew a receipt, and the numbers of the two rows."""

from __future__ import annotations

import pytest

from .conftest import add_vendor, category, sign_in, write
from .test_ledger import EXPENSES, reverse, spend
from .test_receipts import path_of, upload

pytestmark = pytest.mark.django_db


@pytest.fixture
def vendor(manager, clock):
    return add_vendor(manager, clock, category=str(category("tools").pk))


@pytest.fixture
def second(db, clock):
    return sign_in(clock, "second.manager@example.test", {"finance.expenses.manage": "all"})


def rename(actor, name: str) -> None:
    actor.user.name = name
    actor.user.save(update_fields=["name"])


def test_the_people_and_the_numbers(clock, manager, second, viewer, vendor):
    rename(manager, "Person A")
    rename(second, "Person B")
    made = spend(manager, clock, vendor)
    assert (made["recorded_by"], made["recorded_by_name"]) == (str(manager.user.pk), "Person A")
    names = ("reversed_by", "reversed_by_number", "reversed_at", "reversed_by_staff", "reversed_by_staff_name")
    assert [made[name] for name in (*names, "reverses", "reverses_number")] == [None] * 7

    undone = reverse(second, clock, made["id"]).json()
    assert (undone["reverses"], undone["reverses_number"]) == (made["id"], made["number"])
    assert (undone["recorded_by_name"], undone["reversed_by_number"]) == ("Person B", None)
    path = f"{EXPENSES}{made['id']}/"
    read = viewer.get(path).json()
    assert [read[name] for name in names] == [
        undone["id"],
        undone["number"],
        undone["recorded_at"],
        str(second.user.pk),
        "Person B",
    ]
    rename(second, "Person C")  # read each time, stored nowhere
    second.user.is_active = False
    second.user.save(update_fields=["is_active"])
    response = viewer.get(path)
    assert response.json()["reversed_by_staff_name"] == "Person C"  # who left the company is still named
    assert b"@example.test" not in response.content


def test_who_added_and_withdrew_a_receipt(clock, manager, second, viewer, vendor):
    rename(manager, "Person A")
    rename(second, "Person B")
    expense = spend(manager, clock, vendor)
    made = upload(manager, clock, expense).json()
    assert (made["added_by"], made["added_by_name"]) == (str(manager.user.pk), "Person A")
    assert made["added_at"] and made["withdrawn_at"] is made["withdrawn_by"] is made["withdrawn_by_name"] is None
    gone = write(second, clock, "post", f"{path_of(expense)}{made['id']}/withdraw/", {"reason": "Wrong file"}).json()
    [read] = viewer.get(f"{EXPENSES}{expense['id']}/").json()["receipts"]
    assert read == gone and read["withdrawn_at"] and read["added_by_name"] == "Person A"
    assert (read["withdrawn_by"], read["withdrawn_by_name"]) == (str(second.user.pk), "Person B")


def test_the_list_asks_no_query_per_row(clock, manager, second, viewer, vendor, django_assert_max_num_queries):
    def fill() -> None:
        for actor in (manager, second):
            expense = spend(actor, clock, vendor)
            receipt = upload(actor, clock, expense).json()
            reason = {"reason": "Wrong file"}
            write(second, clock, "post", f"{path_of(expense)}{receipt['id']}/withdraw/", reason)
            reverse(manager, clock, expense["id"])

    def queries() -> int:
        with django_assert_max_num_queries(100) as seen:
            assert viewer.get(EXPENSES).status_code == 200
        return len(seen.captured_queries)

    fill()
    queries()  # the first read of a session may do more
    before = queries()
    fill()
    assert queries() == before
