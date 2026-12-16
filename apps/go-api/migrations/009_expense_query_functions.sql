-- 009_expense_query_functions.sql
-- Read-only query functions for expense aggregates, so every client (SQL, Python, Go)
-- shares one contract instead of copying SELECTs.
-- expense_monthly_totals / expense_monthly_averages are filled by the application via
-- Kafka (not by triggers), so the functions reflect those aggregate tables as they are.
-- Idempotent: safe to re-run.

-- +goose Up
DROP FUNCTION IF EXISTS list_categories();
-- +goose StatementBegin
CREATE FUNCTION list_categories()
RETURNS TABLE(id BIGINT, name TEXT, description TEXT)
LANGUAGE sql
STABLE
AS $$
    SELECT c.id, c.name, c.description
    FROM categories c
    ORDER BY c.name;
$$;
-- +goose StatementEnd

DROP FUNCTION IF EXISTS get_monthly_totals(BIGINT, INT, INT);
-- +goose StatementBegin
CREATE FUNCTION get_monthly_totals(
    p_resident_location_id BIGINT,
    p_year INT DEFAULT NULL,
    p_month INT DEFAULT NULL
)
RETURNS TABLE(month INT, year INT, total_spent NUMERIC)
LANGUAGE sql
STABLE
AS $$
    SELECT t.month, t.year, t.total_spent
    FROM expense_monthly_totals t
    WHERE t.resident_location_id = p_resident_location_id
      AND (p_year IS NULL OR t.year = p_year)
      AND (p_month IS NULL OR t.month = p_month)
    ORDER BY t.year DESC, t.month DESC;
$$;
-- +goose StatementEnd

DROP FUNCTION IF EXISTS get_monthly_averages(BIGINT, INT, INT);
-- +goose StatementBegin
CREATE FUNCTION get_monthly_averages(
    p_resident_location_id BIGINT,
    p_year INT DEFAULT NULL,
    p_month INT DEFAULT NULL
)
RETURNS TABLE(month INT, year INT, average_amount NUMERIC, expense_count BIGINT)
LANGUAGE sql
STABLE
AS $$
    SELECT t.month, t.year, t.average_amount, t.expense_count::BIGINT
    FROM expense_monthly_averages t
    WHERE t.resident_location_id = p_resident_location_id
      AND (p_year IS NULL OR t.year = p_year)
      AND (p_month IS NULL OR t.month = p_month)
    ORDER BY t.year DESC, t.month DESC;
$$;
-- +goose StatementEnd

DROP FUNCTION IF EXISTS get_years_months(BIGINT);
-- +goose StatementBegin
CREATE FUNCTION get_years_months(p_resident_location_id BIGINT)
RETURNS TABLE(year INT, month INT)
LANGUAGE sql
STABLE
AS $$
    SELECT DISTINCT e.year, e.month
    FROM expenses e
    WHERE e.resident_location_id = p_resident_location_id
    ORDER BY e.year DESC, e.month DESC;
$$;
-- +goose StatementEnd

-- +goose Down
DROP FUNCTION IF EXISTS get_years_months(BIGINT);
DROP FUNCTION IF EXISTS get_monthly_averages(BIGINT, INT, INT);
DROP FUNCTION IF EXISTS get_monthly_totals(BIGINT, INT, INT);
DROP FUNCTION IF EXISTS list_categories();
