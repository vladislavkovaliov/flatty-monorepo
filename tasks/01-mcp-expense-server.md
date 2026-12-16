# Задача 01. MCP-сервер над данными расходов

> Тема: **Model Context Protocol (MCP)** + прямой доступ к PostgreSQL из Python.
> Результат: работающий MCP-сервер, который умеет отвечать на вопросы о расходах,
> и который можно подключить к opencode (или любому MCP-клиенту).

---

## Цель обучения

К концу задачи ты должен уметь:

- объяснить, что такое MCP, зачем нужны **tools**, и как работает транспорт `stdio`;
- написать MCP-сервер на Python (`mcp` SDK) с типизированными инструментами;
- подключить его к MCP-клиенту (opencode) и вызвать инструмент руками;
- работать с psycopg3: параметризованные запросы, пул соединений, `Decimal → float`;
- вызывать **SQL-функции из БД** и не дублировать их SQL в Python;
- отделять «доступ к данным» (репозитории) от «интерфейса» (MCP).

## Что такое MCP в двух словах

MCP — это JSON-RPC-протокол, которым LLM-приложение (клиент) общается с сервером,
отдающим **инструменты**, **ресурсы** и **промпты**. Нас интересуют инструменты:
ты описываешь функцию (`name`, `description`, параметры), клиент показывает её модели,
модель решает вызвать — клиент вызывает — результат возвращается модели.

Транспорт по умолчанию — `stdio`: клиент запускает процесс сервера и общается через
stdin/stdout. Именно так opencode запускает локальные MCP-серверы.

> В MCP Python SDK **v2** высокоуровневый серверный класс называется `MCPServer`
> (в v1 он назывался `FastMCP`). Импорт v1 удалён, а не помечен deprecated.
> Сверься с установленной версией: `uv pip show mcp`.
> Сниппеты ниже — для v2; для v1 замени `from mcp.server import MCPServer` на
> `from mcp.server.fastmcp import FastMCP`.

Полезные ссылки:

- MCP Python SDK: https://github.com/modelcontextprotocol/python-sdk
- Спецификация: https://modelcontextprotocol.io
- psycopg3: https://www.psycopg.org/psycopg3/docs/

---

## Шаг 0. Каркас приложения

Проект `apps/python-expense-agent` уже создан по образцу `apps/python-torrent-bot`
и переведён на **uv**.

**`project.json`** (Nx-таргеты; обрати внимание на дополнительный `mcp`):

```json
{
  "name": "python-expense-agent",
  "$schema": "../../node_modules/nx/schemas/project-schema.json",
  "projectType": "application",
  "sourceRoot": "apps/python-expense-agent/app",
  "targets": {
    "setup": {
      "executor": "nx:run-commands",
      "options": {
        "command": "uv venv --clear && uv sync",
        "cwd": "apps/python-expense-agent"
      }
    },
    "mcp": {
      "executor": "nx:run-commands",
      "options": {
        "command": ".venv/bin/python -m app.mcp_server",
        "cwd": "apps/python-expense-agent"
      },
      "dependsOn": ["setup"]
    },
    "serve": {
      "executor": "nx:run-commands",
      "options": {
        "command": ".venv/bin/python -m app.main",
        "cwd": "apps/python-expense-agent"
      },
      "dependsOn": ["setup"]
    },
    "test": {
      "executor": "nx:run-commands",
      "options": { "command": ".venv/bin/pytest", "cwd": "apps/python-expense-agent" },
      "dependsOn": ["setup"]
    },
    "lint": {
      "executor": "nx:run-commands",
      "options": { "command": ".venv/bin/ruff check .", "cwd": "apps/python-expense-agent" },
      "dependsOn": ["setup"]
    },
    "typecheck": {
      "executor": "nx:run-commands",
      "options": { "command": ".venv/bin/mypy app", "cwd": "apps/python-expense-agent" },
      "dependsOn": ["setup"]
    }
  },
  "tags": ["scope:backend", "type:agent"]
}
```

**Зависимости — в `pyproject.toml`** (`requirements.txt` в uv-проекте не используется):

```toml
[project]
name = "python-expense-agent"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "psycopg[binary,pool]>=3.3,<4",
    "python-dotenv>=1.0",
    "mcp>=2.0,<3",
    "ollama>=0.4,<1",
    "fastapi>=0.115,<1",
    "uvicorn[standard]>=0.54,<1",
]

[dependency-groups]
dev = [
    "pytest>=8",
    "pytest-asyncio>=0.24",
    "pytest-cov>=5",
    "ruff>=0.6",
    "mypy>=1.11",
    "httpx>=0.27",
]

[tool.uv]
default-groups = ["dev"]
```

Настройки `[tool.ruff]` / `[tool.mypy]` / `[tool.pytest.ini_options]` — как в
`apps/python-torrent-bot/pyproject.toml` (`mypy strict = true`).

**`.env.example`**:

```
DATABASE_URL=postgres://postgres:password@localhost:55000/flatty?sslmode=disable
OLLAMA_BASE_URL=http://192.168.1.85:11434
OLLAMA_MODEL=qwen2.5:7b
API_HOST=127.0.0.1
API_PORT=8100
LOG_LEVEL=INFO
```

Сделай `cp .env.example .env`, `.gitignore` — с `.env`, `.venv/`, `__pycache__/`.
Запусти `nx setup python-expense-agent` (создаёт `.venv` и ставит зависимости из `uv.lock`).

- [x] `nx setup python-expense-agent` проходит без ошибок.

## Шаг 1. Конфиг

`app/config.py` — по образцу `apps/python-torrent-bot/app/config.py`:

- `dataclass(frozen=True) Config` с полями `database_url`, `ollama_base_url`,
  `ollama_model`, `api_host`, `api_port`, `log_level` (порт — int, не str);
- `load_config()` читает `.env` через `python-dotenv`, делает fail-fast проверки
  (обязательные переменные, схема URL, диапазон порта).

- [x] `python -c "from app.config import load_config; print(load_config())"` работает.

## Шаг 2. Слой БД (`app/db/`)

Слой БД — это **чистые функции над SQL**, без MCP, без LLM и без HTTP. Их потом
обернут инструменты (шаг 3). Раздели файлы так:

```
app/db/
├── __init__.py
├── connection.py    # пул соединений (создаётся один раз)
├── types.py         # TypedDict-ы для результата
└── expenses.py      # сами запросы (репозитории)
```

### Сначала: SQL-функции уже есть в БД

Четыре из пяти запросов **уже реализованы как функции в PostgreSQL** и поставляются
миграцией `apps/go-api/migrations/009_expense_query_functions.sql` вместе с остальным
схемным кодом. Их применяет `nx migrate-db go-api` (goose), вручную ничего создавать не надо.

| Функция БД | Аргументы | Возвращает |
|---|---|---|
| `list_categories()` | — | `id bigint, name text, description text` |
| `get_monthly_totals(...)` | `p_resident_location_id bigint`, `p_year int DEFAULT NULL`, `p_month int DEFAULT NULL` | `month int, year int, total_spent numeric` |
| `get_monthly_averages(...)` | те же три | `month int, year int, average_amount numeric, expense_count bigint` |
| `get_years_months(...)` | `p_resident_location_id bigint` | `year int, month int` |

Смысл: контракт чтения агрегатов живёт в одном месте (в БД), а не копируется в каждом
клиенте — Go, Python, psql. Твоя задача в Python — **вызвать** эти функции, а не
переписать их SQL.

Проверь, что функции на месте:

```bash
nx migrate-db go-api
psql "postgres://postgres:password@localhost:55000/flatty?sslmode=disable" \
  -c "select proname, pg_get_function_identity_arguments(oid) as args from pg_proc
      where proname in ('list_categories','get_monthly_totals','get_monthly_averages','get_years_months')
      order by proname;"
```

Если `psql` на хосте не установлен, тот же запрос идёт через контейнер Postgres:

```bash
docker exec -i flatty-budget-monorepo-postgres-1 \
  psql -U postgres -d flatty \
  -c "select proname from pg_proc where proname in ('list_categories','get_monthly_totals','get_monthly_averages','get_years_months') order by proname;"
```

Ожидается 4 строки. Необязательные `p_year`/`p_month` = `NULL` означают «без фильтра»,
поэтому один вызов покрывает все комбинации — отдельные ветки в Python не нужны.

> Оговорка: `expense_monthly_totals` / `expense_monthly_averages` наполняются кодом
> приложения асинхронно через Kafka, поэтому агрегаты могут отставать от `expenses`.
> `get_years_months` читает `expenses` напрямую и от Kafka не зависит.

### `app/db/connection.py` — пул соединений

Пул создаётся **один раз на процесс** и переиспользуется. Не создавай пул/соединение
внутри каждой функции — это дорого.

```python
from psycopg import Connection
from psycopg_pool import ConnectionPool


def create_pool(database_url: str) -> "ConnectionPool[Connection]":
    """Создать пул соединений. Вызывать один раз при старте."""
    return ConnectionPool(
        conninfo=database_url,
        min_size=1,
        max_size=5,
        timeout=5.0,   # сколько секунд ждать свободное соединение
        open=True,     # открыть сразу; можно open=False + pool.wait()
    )
```

Требования:

- сигнатура `create_pool(database_url: str) -> ConnectionPool`;
- `min_size=1`, `max_size` небольшой (5–10 хватит для учебного сервиса);
- закрытие — `pool.close()` при остановке (в MCP-сервере это делается в
  `finally`/`lifespan`, в HTTP — в `lifespan`);
- если mypy не принимает generic `ConnectionPool[Connection]`, используй
  `ConnectionPool` с комментарием `# type: ignore[type-arg]` — не отключай strict целиком.

> Для учебного варианта допустимо `psycopg.connect(database_url)` на каждый вызов,
> но пул — правильнее и пригодится в задаче 02 (долгоживущий HTTP-сервис).

### `app/db/types.py` — форма результата

Опиши, что возвращает каждая функция. Это и документация, и проверка для mypy.

```python
from typing import TypedDict


class CategoryRow(TypedDict):
    id: int
    name: str
    description: str | None


class ExpenseRow(TypedDict):
    id: int
    category_id: int
    category_name: str
    amount: float          # Decimal -> float на границе
    description: str | None
    month: int
    year: int


class MonthlyTotalRow(TypedDict):
    month: int
    year: int
    total_spent: float


class MonthlyAverageRow(TypedDict):
    month: int
    year: int
    average_amount: float
    expense_count: int


class YearMonthRow(TypedDict):
    year: int
    month: int
```

Зачем `TypedDict`, а не «просто dict»: инструменты и тесты будут знать точные ключи,
а mypy поймает опечатки вроде `r["total_snent"]`.

### `app/db/expenses.py` — общий паттерн

Функции над SQL-функциями БД устроены одинаково: один статический `SELECT` + передача
аргументов в `execute`. Никаких условий в SQL — фильтры уже внутри функции БД.

```python
from decimal import Decimal

from psycopg.rows import dict_row

from app.db.types import MonthlyTotalRow


def _money(value: Decimal | float | int | None) -> float:
    """NUMERIC/Decimal -> float. None -> 0.0."""
    return float(value) if value is not None else 0.0


def get_monthly_totals(
    pool,                       # ConnectionPool
    resident_location_id: int,
    year: int | None = None,
    month: int | None = None,
) -> list[MonthlyTotalRow]:
    sql = "SELECT month, year, total_spent FROM get_monthly_totals(%s, %s, %s)"
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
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
```

Разбор ключевых мест:

- `pool.connection()` — контекстный менеджер: берёт соединение из пула и возвращает
  его обратно; при выходе делает commit/rollback (для `SELECT` неважно);
- `conn.cursor(row_factory=dict_row)` — строки приходят как `dict`, а не tuple;
- `%s` — плейсхолдер psycopg (не `$1`, не `?`). Значения передаются **вторым
  аргументом** `execute`, поэтому SQL-инъекция невозможна — даже когда аргументы
  пришли от LLM;
- `None` в `p_year`/`p_month` приезжает как `NULL` и отключает фильтр внутри функции БД —
  поэтому вызов всегда один и тот же, без склейки условий;
- `Decimal -> float` — по-прежнему обязательно: `NUMERIC` из функции БД приходит
  как `Decimal`, а `json.dumps(Decimal)` падает;
- собираем новый dict явно (а не возвращаем строку как есть) — так mypy strict
  понимает тип и мы контролируем набор полей.

### Тип пула

Чтобы mypy strict не ругался на «голый» `ConnectionPool` без параметра, заведи алиас
один раз (например, в `app/db/types.py` или рядом с `create_pool`):

```python
from psycopg import Connection
from psycopg_pool import ConnectionPool

Pool = ConnectionPool[Connection]
```

Дальше во всех сигнатурах — `pool: Pool`. Алиас не создаёт новый тип, это просто
сокращение: `Pool` и `ConnectionPool[Connection]` для mypy — одно и то же.

### Функции, которые нужно реализовать

| Функция Python | Возвращает | Откуда данные |
|---|---|---|
| `list_categories(pool)` | `list[CategoryRow]` | `SELECT * FROM list_categories()` |
| `list_expenses(pool, rl_id, year=None, month=None, category_id=None, limit=50, offset=0)` | `list[ExpenseRow]` | **свой SQL**: `expenses JOIN categories` + фильтры (см. ниже) |
| `get_monthly_totals(pool, rl_id, year=None, month=None)` | `list[MonthlyTotalRow]` | `SELECT * FROM get_monthly_totals(%s, %s, %s)` |
| `get_monthly_averages(pool, rl_id, year=None, month=None)` | `list[MonthlyAverageRow]` | `SELECT * FROM get_monthly_averages(%s, %s, %s)` |
| `get_years_months(pool, rl_id)` | `list[YearMonthRow]` | `SELECT * FROM get_years_months(%s)` |

`list_expenses` — **единственная** функция, где ты пишешь SQL сам: у неё динамический
набор фильтров и пагинация, поэтому в БД она намеренно **не** создавалась (у SQL-функции
не было бы смысла дублировать эти пять условий). Строй список условий и список
параметров, а не подставляй значения в SQL:

```python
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

    limit = max(1, min(limit, 100))   # защита от limit=100000 из LLM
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

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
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
```

> f-string здесь склеивает **только доверенные фрагменты** (`where` собирается в коде),
> а все пользовательские значения по-прежнему идут через `%s`. Никогда не вставляй
> `year`/`month`/`description` в f-string.
>
> Здесь `expenses` выбирается как `e.amount` — `NUMERIC`, значит `_money()` нужен.

### Остальные обёртки

Три функции ниже ничем не отличаются от `get_monthly_totals`: статический `SELECT`
+ аргументы в `execute`. Меняются только SQL-функция и набор полей в результате.

```python
from decimal import Decimal

from psycopg.rows import dict_row

from app.db.types import (
    CategoryRow,
    MonthlyAverageRow,
    Pool,
    YearMonthRow,
)


def _money(value: Decimal | float | int | None) -> float:
    """NUMERIC/Decimal -> float. None -> 0.0."""
    return float(value) if value is not None else 0.0


def list_categories(pool: Pool) -> list[CategoryRow]:
    sql = "SELECT id, name, description FROM list_categories()"
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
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
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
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
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(sql, (resident_location_id,))
            rows = cur.fetchall()

    return [
        {
            "year": int(r["year"]),
            "month": int(r["month"]),
        }
        for r in rows
    ]
```

Обрати внимание на `(resident_location_id,)` в `get_years_months` — кортеж из одного
элемента нужен именно с запятой; `(x)` без неё — это просто `x`, а не кортеж. И
`SELECT id, name, description FROM list_categories()` вместо `SELECT *`: явный список
колонок совпадает с `RETURNS TABLE` и переживёт добавление новых полей в функцию.

### Требования ко слою

- Агрегаты — **только через функции БД**; свой SQL — только там, где функции нет
  (`list_expenses`).
- **Только параметризованные запросы** (`%s`), никакой конкатенации пользовательских
  значений — защита от SQL-инъекций, раз аргументы приходят от LLM.
- `NUMERIC` → `float` на границе репозитория (через `_money`).
- Все функции типизированы, `mypy strict` проходит.
- Пустой результат — `[]`, а не `None`.
- `limit`/`offset` нормализуются внутри (clamp), а не доверяются вызывающему.
- Репозиторий **не знает** про пользователей и авторизацию: он принимает
  `resident_location_id`. Скоуп по `user_id` — задача уровня инструмента/API.
- Никаких `print` — только `logging` (и в MCP-сервере — в stderr, см. шаг 4).

### Проверка слоя

Быстрый временный скрипт (не коммить) или `psql`:

```python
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
```

- [x] Пул создаётся и закрывается без ошибок.
- [x] Каждая из 5 функций возвращает осмысленные данные на реальной БД.
- [x] `list_expenses` с разными комбинациями фильтров даёт разные выборки.
- [x] `limit=100000` фактически возвращает не больше 100 строк.
- [x] Все `total_spent`/`amount`/`average_amount` — `float`, а не `Decimal`.
- [x] Пустой месяц возвращает `[]`.

## Шаг 3. Инструменты (`app/tools/`)

Слой БД умеет «сходить в базу». Инструмент — это то, что **видит модель**: имя,
сигнатура аргументов и docstring. MCP отдаёт эти три вещи в схему инструмента,
поэтому имя и описание — часть контракта, а не украшение.

### Три правила слоя

1. **Инструмент не знает про пул.** В сигнатуре — только то, что осмысленно для
   пользователя: `resident_location_id`, `year`, `month`. Никаких `pool`, `cursor`,
   `conn` в аргументах: модель увидит их в схеме и начнёт выдумывать значения.
2. **Пул замыкается в функции.** На старте создаётся пул, и инструменты рождаются
   фабрикой `build_tools(pool)`. Глобального изменяемого состояния нет — в тестах
   можно подставить другой пул.
3. **Возврат — только JSON-типы.** `dict`/`list`/`str`/`int`/`float`/`None`.
   `Decimal` в JSON не сериализуется; конвертация уже сделана в репозитории
   (`_money`), а `TypedDict` → `dict` — здесь, на границе.

### Один модуль на все инструменты

Пять инструментов — один файл `app/tools/expenses.py`. Когда появятся бюджеты и
категории отдельными доменами, тогда и разделим по файлам. `__init__.py` не
создаём: в проекте namespace packages (как в `app/db/`).

### `app/tools/expenses.py`

```python
"""MCP tools over the expense data.

This is what the model sees: tool name, argument schema and docstring.
No business logic here — delegate to app.db.expenses and return plain dicts.
"""

from collections.abc import Callable

from app.db import expenses as repo
from app.db.types import Pool

Tool = Callable[..., list[dict[str, object]]]


def build_tools(pool: Pool) -> list[Tool]:
    """Create the tool functions bound to a connection pool."""

    def list_categories() -> list[dict[str, object]]:
        """Return all expense categories.

        Each item has `id`, `name` and `description`.
        """
        return [dict(row) for row in repo.list_categories(pool)]

    def list_expenses(
        resident_location_id: int,
        year: int | None = None,
        month: int | None = None,
        category_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, object]]:
        """List individual expenses of a resident location, newest first.

        Args:
            resident_location_id: resident location (flat) id.
            year: filter by year, e.g. 2026.
            month: filter by month, 1-12.
            category_id: filter by category id.
            limit: page size, clamped to 1..100.
            offset: rows to skip, clamped to >= 0.
        """
        return [
            dict(row)
            for row in repo.list_expenses(
                pool,
                resident_location_id,
                year=year,
                month=month,
                category_id=category_id,
                limit=limit,
                offset=offset,
            )
        ]

    def get_monthly_totals(
        resident_location_id: int,
        year: int | None = None,
        month: int | None = None,
    ) -> list[dict[str, object]]:
        """Return monthly spending totals for a resident location.

        Args:
            resident_location_id: resident location (flat) id.
            year: filter by year, e.g. 2026.
            month: filter by month, 1-12.
        """
        return [
            dict(row)
            for row in repo.get_monthly_totals(pool, resident_location_id, year, month)
        ]

    def get_monthly_averages(
        resident_location_id: int,
        year: int | None = None,
        month: int | None = None,
    ) -> list[dict[str, object]]:
        """Return monthly average expense amount and expense count.

        Args:
            resident_location_id: resident location (flat) id.
            year: filter by year, e.g. 2026.
            month: filter by month, 1-12.
        """
        return [
            dict(row)
            for row in repo.get_monthly_averages(pool, resident_location_id, year, month)
        ]

    def get_years_months(resident_location_id: int) -> list[dict[str, object]]:
        """Return the (year, month) pairs that have expenses.

        Use it before asking about a specific month: it tells which periods
        actually exist for this resident location.

        Args:
            resident_location_id: resident location (flat) id.
        """
        return [dict(row) for row in repo.get_years_months(pool, resident_location_id)]

    return [
        list_categories,
        list_expenses,
        get_monthly_totals,
        get_monthly_averages,
        get_years_months,
    ]
```

Разбор неочевидных мест:

- **`dict(row)`** — `TypedDict` это словарь, но `dict()` делает копию и даёт
  `dict[str, object]`: результат гарантированно сериализуем и не сломается, если в
  репозитории появится лишний ключ с `Decimal`.
- **`Tool = Callable[..., list[dict[str, object]]]`** — функции с разными
  сигнатурами в одном `list`. `Callable[..., T]` принимает любую сигнатуру, а
  конкретные аннотации внутри замыканий mypy всё равно проверяет.
- **Docstring по-английски, с секцией `Args:`.** Он целиком уходит в `description`
  инструмента. Секцию `Args` читает человек (часть SDK её ещё и парсит), поэтому
  перечисляем аргументы по одному, а не абзацем прозы.
- **Исключения не ловим.** MCP-рантайм сам превращает выброшенное исключение в
  ответ с `isError: true` и коротким текстом: модель не увидит стектрейс, полный
  трейс уйдёт в stderr-лог (см. шаг 4). Свой `try/except` здесь только спрячет
  причину.

### Требования к инструментам

- Имя инструмента = имя функции и читается как действие (`get_monthly_totals`, а
  не `totals`).
- Всё, что необязательно, — `int | None = None`: MCP не умеет «необязательный int»
  без `None`.
- Никакой арифметики над деньгами: суммы считает БД, инструмент их отдаёт.
- `limit`/`offset` повторно не валидируем — это уже делает репозиторий.
- «Объект не найден» — это **пустой список**, а не исключение: для модели «нет
  данных» и «ошибка» — разные вещи.

### Ручная проверка

Временный скрипт (не коммить). Он же доказывает, что ответ сериализуется:

```python
import json

from app.config import load_config
from app.db.connection import create_pool
from app.tools.expenses import build_tools

cfg = load_config()
pool = create_pool(cfg.database_url)
tools = {t.__name__: t for t in build_tools(pool)}

print(tools["list_categories"]())
print(tools["list_expenses"](1, year=2026, limit=3))
print(tools["get_monthly_totals"](1, 2026))
print(tools["get_monthly_averages"](1, 2026))
print(tools["get_years_months"](1))

print(json.dumps(tools["get_monthly_totals"](1, 2026)))  # должно не упасть
pool.close()
```

Плюс линтеры по проекту:

```bash
.venv/bin/ruff check app/tools
.venv/bin/mypy app/tools
```

- [x] Все 5 инструментов вызываются без `pool` в аргументах.
- [x] `json.dumps` на каждом результате проходит без `default=`.
- [x] `list_expenses(limit=100000)` возвращает не больше 100 строк.
- [x] `ruff` и `mypy` по `app/tools` чистые.

## Шаг 4. MCP-сервер (`app/mcp_server.py`)

Собери MCP-сервер, который публикует инструменты из шага 3.

Ориентир для v2:

```python
from mcp.server import MCPServer

from app.config import load_config
from app.db.connection import create_pool
from app.tools.expenses import build_tools

mcp = MCPServer("expense-agent")


def main() -> None:
    cfg = load_config()
    pool = create_pool(cfg.database_url)
    for tool in build_tools(pool):
        mcp.add_tool(tool)      # в старых версиях SDK: mcp.tool()(tool)
    try:
        mcp.run()               # stdio по умолчанию
    finally:
        pool.close()


if __name__ == "__main__":
    main()
```

Регистрация именно циклом: инструменты уже готовы, у них есть имена и docstring —
декорировать нечего, `add_tool` берёт всё из сигнатуры.

Требования:

- имена и описания инструментов — на английском (так стабильнее для моделей), а
  значения/данные могут быть любыми;
- запуск без аргументов = `stdio`;
- проверь, что процесс не печатает в **stdout** ничего лишнего (stdout занят
  протоколом — логи только в stderr!). Это классическая ловушка.

Проверка сервера — через **MCP Inspector**:

```bash
npx @modelcontextprotocol/inspector .venv/bin/python -m app.mcp_server
```

- [x] Inspector видит все инструменты.
- [x] Через Inspector инструмент возвращает корректные данные.

## Шаг 5. Подключение к opencode

Добавь сервер в `opencode.json` в корне репозитория (рядом с существующим конфигом):

```json
{
  "mcp": {
    "expense-agent": {
      "type": "local",
      "enabled": true,
      "command": "apps/python-expense-agent/.venv/bin/python",
      "args": ["-m", "app.mcp_server"],
      "environment": {
        "DATABASE_URL": "postgres://postgres:password@localhost:55000/flatty?sslmode=disable"
      }
    }
  }
}
```

> Используй абсолютный путь к `.venv/bin/python` или запускай с `cwd` приложения —
> иначе модуль `app` не найдётся. Проверь, как opencode передаёт рабочую директорию.

Перезапусти opencode и проверь, что он видит инструменты. Затем спроси что-нибудь
вроде: «Сколько потрачено в январе 2026 по объекту 1?» — агент должен вызвать
`get_monthly_totals` и ответить числом.

- [x] opencode видит инструменты.
- [x] Ответ на вопрос содержит правильное число.

## Критерии готовности

- [x] `nx lint python-expense-agent` — чисто.
- [x] `nx typecheck python-expense-agent` — чисто (`mypy strict`).
- [x] `nx setup` и запуск MCP работают с нуля по инструкции.
- [ ] Все 5 инструментов доступны в Inspector.
- [x] opencode через MCP отвечает на 2–3 разных вопроса о расходах.
- [x] В `.env.example` нет реальных секретов, `.env` в `.gitignore`.
- [x] В `app/db/expenses.py` нет SQL-копий функций БД — только вызовы
      `get_monthly_totals()` / `get_monthly_averages()` / `get_years_months()` /
      `list_categories()`; свой SQL — только в `list_expenses`.

## Подсказки и грабли

- **stdout vs stderr.** MCP stdio использует stdout для JSON-RPC. Любой `print(...)`
  в коде сервера сломает протокол. Логируй в stderr (`logging` с handler в stderr).
- **`Decimal`.** `psycopg` возвращает `NUMERIC` как `Decimal` — и из таблиц, и из
  функций БД. `json.dumps(Decimal)` падает — конвертируй.
- **Функция есть, но пусто.** Если `get_monthly_totals` возвращает `[]` на объекте,
  где расходы точно есть, — скорее всего не применены миграции
  (`nx migrate-db go-api`) или агрегат ещё не доехал через Kafka.
- **Дефолтные значения в схеме.** `int | None = None` даёт в JSON Schema
  `"anyOf"`/nullable. Некоторые модели путаются; можно делать отдельные инструменты
  без необязательных параметров, если качество страдает.
- **Идентификаторы.** Не доверяй «магическим» id от модели: пусть она сначала вызовет
  `get_years_months`/`list_categories`, потом уточняет.
- **Версия SDK.** Если `from mcp.server import MCPServer` не импортируется — у тебя v1,
  используй `FastMCP`. Зафиксируй версию в `pyproject.toml`/`uv.lock`.

## Что почитать

- MCP Python SDK README и `docs/` (сервер, клиент, транспорты).
- MCP Inspector — как отлаживать сервер без агента.
- psycopg3: connection pool, параметризация, работа с `Decimal`.
- Раздел «Database Functions (expense aggregates)» в корневом `README.md` — как
  проверить, что функции БД на месте.

## Бонус (по желанию)

- Добавь транспорт `streamable-http` (`mcp.run(transport="streamable-http", ...)`) и
  подключи opencode по URL вместо subprocess.
- Добавь `@mcp.resource`, отдающий справочник категорий (тот же `list_categories()`).
- Напиши юнит-тесты на репозитории (без MCP) — они пригодятся в задаче 03.
