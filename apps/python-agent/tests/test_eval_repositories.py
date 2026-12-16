import pytest

from app.db import expenses as repo
from app.db.connection import Pool
from tests.golden import EVAL_RESIDENT_ID, EVAL_YEAR


def test_monthly_totals(seeded_pool: Pool) -> None:
    rows = repo.get_monthly_totals(seeded_pool, EVAL_RESIDENT_ID, EVAL_YEAR)
    by_month = {row["month"]: row["total_spent"] for row in rows}
    assert by_month == {1: pytest.approx(130.0), 2: pytest.approx(70.0)}


def test_monthly_averages(seeded_pool: Pool) -> None:
    rows = repo.get_month_averages(seeded_pool, EVAL_RESIDENT_ID)
    by_month = {
        row["month"]: (row["average_amount"], row["expense_count"])
        for row in rows
    }
    assert by_month[1] == (pytest.approx(65.0), 2)
    assert by_month[2] == (pytest.approx(35.0), 2)


def test_list_expenses_filters_and_pagination(seeded_pool: Pool) -> None:
    rows = repo.list_expenses(
        seeded_pool,
        resident_location_id=EVAL_RESIDENT_ID,
        year=EVAL_YEAR,
        month=2,
    )
    assert len(rows) == 2
    assert sorted(row["amount"] for row in rows) == [
        pytest.approx(20.0),
        pytest.approx(50.0),
    ]

    page = repo.list_expenses(
        seeded_pool,
        resident_location_id=EVAL_RESIDENT_ID,
        year=EVAL_YEAR,
        limit=1,
        offset=1,
    )
    assert len(page) == 1


def test_year_months(seeded_pool: Pool) -> None:
    rows = repo.get_year_months(seeded_pool, EVAL_RESIDENT_ID)
    assert {(row["year"], row["month"]) for row in rows} == {
        (EVAL_YEAR, 1),
        (EVAL_YEAR, 2),
    }


def test_list_categories_contains_seeded_categories(seeded_pool: Pool) -> None:
    names = {row["name"] for row in repo.list_categories(seeded_pool)}
    assert {"utilities", "electricity"} <= names


def test_other_resident_has_no_eval_data(seeded_pool: Pool) -> None:
    rows = repo.get_monthly_totals(seeded_pool, 998, EVAL_YEAR)
    assert rows == []
