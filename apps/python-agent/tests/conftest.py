import os
import urllib.request

import pytest

from app.config import Config, load_config
from app.db.connection import Pool, create_pool
from tests.golden import EVAL_RESIDENT_ID, EVAL_YEAR

EVAL_DATABASE_URL = os.getenv(
    "EVAL_DATABASE_URL",
    "postgresql://postgres:password@127.0.0.1:55000/flatty_eval?sslmode=disable",
)


def _seed(pool: Pool) -> None:
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            "DELETE FROM expense_monthly_averages WHERE resident_location_id = %s",
            (EVAL_RESIDENT_ID,),
        )
        cur.execute(
            "DELETE FROM expense_monthly_totals WHERE resident_location_id = %s",
            (EVAL_RESIDENT_ID,),
        )
        cur.execute(
            "DELETE FROM expenses WHERE resident_location_id = %s",
            (EVAL_RESIDENT_ID,),
        )
        cur.execute(
            "DELETE FROM resident_locations WHERE id = %s",
            (EVAL_RESIDENT_ID,),
        )

        cur.execute(
            """
            INSERT INTO resident_locations
                (id, user_id, country, city, postal_code, street, house, apartment)
            VALUES (%s, %s, 'Belarus', 'Minsk', '220000', 'Eval', '1', '1')
            """,
            (
                EVAL_RESIDENT_ID,
                "00000000-0000-0000-0000-000000000999",
            ),
        )

        category_ids: dict[str, int] = {}
        for name, description in (
            ("utilities", "Коммунальные платежи"),
            ("electricity", "Электроэнергия"),
        ):
            cur.execute("SELECT id FROM categories WHERE name = %s", (name,))
            row = cur.fetchone()
            if row is None:
                cur.execute(
                    "INSERT INTO categories (name, description) VALUES (%s, %s) "
                    "RETURNING id",
                    (name, description),
                )
                row = cur.fetchone()
            assert row is not None
            category_ids[name] = int(row[0])

        expenses = (
            ("utilities", 100.00, 1),
            ("electricity", 30.00, 1),
            ("utilities", 50.00, 2),
            ("electricity", 20.00, 2),
        )
        for name, amount, month in expenses:
            cur.execute(
                """
                INSERT INTO expenses
                    (user_id, resident_location_id, category_id, amount,
                     description, month, year)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    "00000000-0000-0000-0000-000000000999",
                    EVAL_RESIDENT_ID,
                    category_ids[name],
                    amount,
                    f"eval {name}",
                    month,
                    EVAL_YEAR,
                ),
            )

        for month, total, average, count in (
            (1, 130.00, 65.00, 2),
            (2, 70.00, 35.00, 2),
        ):
            cur.execute(
                """
                INSERT INTO expense_monthly_totals
                    (resident_location_id, month, year, total_spent)
                VALUES (%s, %s, %s, %s)
                """,
                (EVAL_RESIDENT_ID, month, EVAL_YEAR, total),
            )
            cur.execute(
                """
                INSERT INTO expense_monthly_averages
                    (resident_location_id, month, year, average_amount, expense_count)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (EVAL_RESIDENT_ID, month, EVAL_YEAR, average, count),
            )


def _cleanup(pool: Pool) -> None:
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            "DELETE FROM expense_monthly_averages WHERE resident_location_id = %s",
            (EVAL_RESIDENT_ID,),
        )
        cur.execute(
            "DELETE FROM expense_monthly_totals WHERE resident_location_id = %s",
            (EVAL_RESIDENT_ID,),
        )
        cur.execute(
            "DELETE FROM expenses WHERE resident_location_id = %s",
            (EVAL_RESIDENT_ID,),
        )
        cur.execute(
            "DELETE FROM resident_locations WHERE id = %s",
            (EVAL_RESIDENT_ID,),
        )


@pytest.fixture(scope="session")
def eval_database_url() -> str:
    return EVAL_DATABASE_URL


@pytest.fixture(scope="session")
def seeded_pool(eval_database_url: str) -> Pool:
    pool: Pool | None = None
    try:
        pool = create_pool(eval_database_url)
        with pool.connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1")
    except Exception as exc:
        if pool is not None:
            pool.close()
        pytest.skip(f"eval database is unavailable: {exc}")

    _seed(pool)
    try:
        yield pool
    finally:
        _cleanup(pool)
        pool.close()


@pytest.fixture(scope="session")
def eval_ollama_config() -> Config:
    cfg = load_config()
    try:
        with urllib.request.urlopen(
            f"{cfg.ollama_base_url.rstrip('/')}/api/tags",
            timeout=3,
        ):
            pass
    except Exception as exc:
        pytest.skip(f"Ollama is unavailable: {exc}")
    return cfg
