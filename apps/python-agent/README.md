# python-agent (MCP expense-agent)

MCP server for expense aggregates (`expense-agent`). Uses MCP **2.3.0**
(`mcp>=2.0,<3`).

## Structure

| File | Role |
|------|------|
| `app/mcp_server.py` | Builds the `MCPServer`, registers tools/resources, `main` entrypoint |
| `app/db/expenses.py` | 5 repo functions (SQL against the database) |
| `app/db/connection.py` | `Pool = ConnectionPool[Connection]` + `create_pool` |
| `app/db/types.py` | Row TypedDicts (`CategoryRow`, `MonthlyTotalRow`, …) |
| `app/config.py` | Loads config from `.env` |

All `app/db/expenses.py` functions take `pool: Pool` as their first argument.

## Tools

Tools are computed/filtered queries, registered with the `@mcp.tool()` decorator:

- `get_monthly_totals(resident_location_id, year=None, month=None)`
- `list_expenses(resident_location_id, category_id=None, month=None, year=None, limit=5, offset=0)`
- `get_month_averages(resident_location_id)`
- `get_year_months(resident_location_id)`
- `list_categories()` — expense categories (`id`, `name`, `description`)

## Resources

Resources are **read-only data exposed by URI** (reference data, configuration),
unlike tools (invoked actions). The category reference is exposed as a resource:

- `resource://categories` — expense categories reference (`id`, `name`, `description`),
  returned as a JSON array.

## Run

The server requires a valid `.env` — `load_config()` validates `DATABASE_URL`,
`OLLAMA_MODEL`, and `OLLAMA_BASE_URL` on startup, even for pure-MCP (stdio) usage.

```bash
cd apps/python-agent
uv run --locked python -m app.mcp_server
```

`uv run --locked` creates `.venv` and installs the locked dependencies on first use
(Python 3.12 from `.python-version`). `mcp.run()` with no arguments uses the stdio transport. For HTTP:

```python
mcp.run(transport="streamable-http", host="127.0.0.1", port=8000)
```

## Inspector

```bash
npx @modelcontextprotocol/inspector uv run --locked python -m app.mcp_server
```

The web UI opens at http://localhost:5173 by default.

## Environment variables

| Variable | Required | Default | Description |
|----------|:--------:|---------|-------------|
| `DATABASE_URL` | yes | — | PostgreSQL URL (`postgresql://user:pass@host:5432/db?sslmode=disable`) |
| `OLLAMA_MODEL` | yes | — | Ollama model name |
| `OLLAMA_BASE_URL` | yes | — | Ollama base URL |
| `LOG_LEVEL` | no | `INFO` | One of `DEBUG`/`INFO`/`WARNING`/`ERROR`/`CRITICAL` |
| `API_HOST` | no | `127.0.0.1` | HTTP API bind address (localhost only) |
| `API_PORT` | no | `8080` | HTTP API port |

> Copy `.env.example` to `.env` and fill in the three required variables.

## HTTP API

Run the API with `uv run --locked python -m app.main` (default `http://127.0.0.1:8080`).

- `GET /health` — liveness check.
- `POST /chat` — returns `{ "answer": str, "used_tools": [str] }`.
- `POST /chat/stream` — returns `text/event-stream` with events `token`,
  `tool_start`, `reset`, `done` and `error`. `done` carries the full answer and
  `used_tools`. Comment pings (`: ping`) are sent every ~10s while the agent is
  silent. Tokens are sent incrementally; if a numeric answer arrives without a
  tool call, the server emits `reset` with `{"reason": "retry"}`, runs the agent
  again and streams the corrected answer. `reset` with
  `{"reason": "tool_call"}` clears text that preceded a tool call. A client
  should clear its accumulated answer on any `reset` event. When the client
  disconnects, the server cancels the agent task and closes the Ollama stream.

Request body for both chat endpoints:

```json
{
  "message": "а в апреле?",
  "history": [
    { "role": "user", "content": "Сколько я потратил в марте 2026?" },
    { "role": "assistant", "content": "В марте 2026 вы потратили 1234.50 BYN." }
  ]
}
```

`history` is optional and contains only `user`/`assistant` turns. Other roles
are rejected with HTTP 422. Do not include the current `message` in `history`;
the server appends it after the system prompt and history. On each request the
server keeps the last 20 history messages within an 8000-character budget and
drops a leading assistant message so the history never starts with an answer
without its question. Raw tool calls/results are not part of the contract.

## Evals

`tests/golden.py` holds deterministic golden cases over seeded data
(`resident_location_id = 999`, year `2099`):

- `tests/test_eval_repositories.py` — fast DB-layer checks (no LLM);
- `tests/test_evals_agent.py` — in-process agent evals + dialogue-continuation
  eval, printing tool/numeric accuracy and failing on any mismatch;
- `tests/test_extract_number.py` — number extraction from Russian answers.

Evals connect to `EVAL_DATABASE_URL` (default
`postgresql://postgres:password@127.0.0.1:55000/flatty_eval?sslmode=disable`)
and seed/clean only resident `999`. LLM eval tests use Ollama from the normal
`.env` and are skipped when the eval database or Ollama is unavailable.

```bash
cd apps/python-agent
EVAL_DATABASE_URL=... uv run --locked pytest -q tests/test_eval_repositories.py tests/test_evals_agent.py
```

## Lint & type-check

```bash
nx lint python-agent       # ruff check
nx typecheck python-agent  # mypy (strict)
```

Or directly: `uv run --locked ruff check .` and `uv run --locked mypy app`.
