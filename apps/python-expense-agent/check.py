from app.config import load_config
from app.db.connection import create_pool
from app.db.expenses import (
    get_monthly_averages,
    get_monthly_totals,
    get_years_months,
    list_categories,
    list_expenses,
)

cfg = load_config()
pool = create_pool(cfg.database_url)
rl_id = 1

print(list_categories(pool))
print(list_expenses(pool, rl_id, year=2026, limit=5))
print(get_monthly_totals(pool, rl_id, 2026))
print(get_monthly_averages(pool, rl_id, 2026))
print(get_years_months(pool, rl_id))
pool.close()