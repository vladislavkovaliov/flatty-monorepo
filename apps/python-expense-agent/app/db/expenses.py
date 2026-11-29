from decimal import Decimal

from psycopg.rows import dict_row

from app.db.types import (
    CategoryRow,
    ExpenseRow,
    MonthlyAverageRow,
    MonthlyTotalRow,
    Pool,
    YearMonthRow,
)


def _money(value: Decimal | float | int | None) -> float:
    """NUMERIC/Decimal -> float. None -> 0.0."""
    return float(value) if value is not None else 0.0


def list_categories(pool: Pool) -> list[CategoryRow]:
    sql = "SELECT id, name, description FROM list_categories()"
    with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql)
        rows = cur.fetchall()

    return [
        {
            "id": int(r["id"]),
            "name": str(r["name"]),
            "description": r["description"],
        }
        for r in rows
    ]


def list_expenses(
    pool: Pool,
    resident_location_id: int,
    year: int | None = None,
    month: int | None = None,
    category_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[ExpenseRow]:
    where = ["e.resident_location_id = %s"]
    params: list[object] = [resident_location_id]

    if year is not None:
        where.append("e.year = %s")
        params.append(year)
    if month is not None:
        where.append("e.month = %s")
        params.append(month)
    if category_id is not None:
        where.append("e.category_id = %s")
        params.append(category_id)

    limit = max(1, min(limit, 100))
    offset = max(0, offset)

    sql = f"""
        SELECT e.id, e.category_id, c.name AS category_name,
               e.amount, e.description, e.month, e.year
        FROM expenses e
        JOIN categories c ON c.id = e.category_id
        WHERE {' AND '.join(where)}
        ORDER BY e.year DESC, e.month DESC, e.id DESC
        LIMIT %s OFFSET %s
    """
    params.extend([limit, offset])

    with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()

    return [
        {
            "id": int(r["id"]),
            "category_id": int(r["category_id"]),
            "category_name": str(r["category_name"]),
            "amount": _money(r["amount"]),
            "description": r["description"],
            "month": int(r["month"]),
            "year": int(r["year"]),
        }
        for r in rows
    ]


def get_monthly_totals(
    pool: Pool,
    resident_location_id: int,
    year: int | None = None,
    month: int | None = None,
) -> list[MonthlyTotalRow]:
    sql = "SELECT month, year, total_spent FROM get_monthly_totals(%s, %s, %s)"
    with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, (resident_location_id, year, month))
        rows = cur.fetchall()

    return [
        {
            "month": int(r["month"]),
            "year": int(r["year"]),
            "total_spent": _money(r["total_spent"]),
        }
        for r in rows
    ]


def get_monthly_averages(
    pool: Pool,
    resident_location_id: int,
    year: int | None = None,
    month: int | None = None,
) -> list[MonthlyAverageRow]:
    sql = (
        "SELECT month, year, average_amount, expense_count "
        "FROM get_monthly_averages(%s, %s, %s)"
    )
    with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, (resident_location_id, year, month))
        rows = cur.fetchall()

    return [
        {
            "month": int(r["month"]),
            "year": int(r["year"]),
            "average_amount": _money(r["average_amount"]),
            "expense_count": int(r["expense_count"]),
        }
        for r in rows
    ]


def get_years_months(pool: Pool, resident_location_id: int) -> list[YearMonthRow]:
    sql = "SELECT year, month FROM get_years_months(%s)"
    with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, (resident_location_id,))
        rows = cur.fetchall()

    return [
        {
            "year": int(r["year"]),
            "month": int(r["month"]),
        }
        for r in rows
    ]
