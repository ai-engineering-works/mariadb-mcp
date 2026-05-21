# mariadb-mcp — Design Spec

**Date:** 2026-05-21
**Status:** Draft for review
**Reference:** [mariadb/mcp](https://github.com/mariadb/mcp) (official server, read-only-focused)

---

## 1. Purpose

A Python MCP server for MariaDB that gives an AI coding assistant the tools it needs to **develop, test, and investigate** against a MariaDB database — going well beyond the read-only inspection surface of the official `mariadb/mcp`.

Goals:
- Comprehensive tool surface (~40 tools across schema, data, query, diagnostics, write DML, write DDL, dev helpers)
- Safe by default — a 3-tier mode system gates destructive operations at tool-registration time
- Simple to install — pure Python, pip-installable, no system-library dependencies
- Reliable — single connection process, bounded pool, parameterized queries, output truncation
- Clear manual — single README covering install, config, every tool, common workflows, safety guarantees

Non-goals (explicitly out of scope):
- Vector/embedding tools (official server has these; users wanting RAG can run both)
- HTTP/SSE transports (stdio only)
- Multi-database connection profiles (one DSN per process; run multiple processes if needed)
- Filesystem-touching tools (no `mysqldump` shelling, no apply-from-file)
- Authentication (stdio = local; auth is irrelevant)

---

## 2. Architecture

Three-layer design. Each layer has one purpose and is independently testable.

```
┌─────────────────────────────────────────────┐
│ server.py    FastMCP app                    │  ← thin: registers tools by mode
└──────────────────┬──────────────────────────┘
                   │
┌──────────────────▼──────────────────────────┐
│ operations/  pure functions per category    │  ← takes Connection, returns dict
│   schema.py  data.py  query.py              │
│   diagnostics.py  write_dml.py              │
│   write_ddl.py  devhelpers.py               │
└──────────────────┬──────────────────────────┘
                   │
┌──────────────────▼──────────────────────────┐
│ db.py        connection pool + execute()    │
│ safety.py    SQL classifier + mode gate     │
│ formatting.py truncation + JSON converters  │
│ config.py    env var loading                │
└─────────────────────────────────────────────┘
```

**Why this split:** tools are dumb wrappers around `operations/` functions. Operations functions take a `Connection` and return JSON-serializable dicts, so they can be tested with a plain DB connection — no MCP harness needed. The safety classifier is a pure function over a SQL string and gets unit-tested without a DB at all.

---

## 3. Tech stack

| Choice | Rationale |
|---|---|
| Python 3.11+ | Modern typing, `tomllib`, FastMCP requirement |
| `fastmcp>=2.x` | Same framework the official server uses; decorator tools, stdio built-in |
| `PyMySQL` | **Pure-Python** MariaDB/MySQL driver — no `libmariadb` install pain. Compatible with MariaDB 10+ over the MySQL wire protocol. |
| `sqlparse` | Tokenize/classify SQL for the safety gate |
| `pydantic` | Tool arg validation (FastMCP-integrated) |
| `python-dotenv` | Load `.env` |
| pip + `venv` + `requirements.txt` | Standard Python tooling; no uv |
| `pytest` + optional `testcontainers[mariadb]` | Test against real MariaDB |

**Rejected:** official `mariadb` connector (needs `libmariadb` C lib); SQLAlchemy (20+ transitive deps just for pooling); aiomysql/async (added complexity for sequential MCP calls); `uv` (per user request, use pip).

---

## 4. Safety model

Two layers of defense. Documented in the README as best-effort against an adversarial user — **the only absolute guarantee is the DB user's GRANTs**, matching the official server's caveat.

### Layer 1 — Tool registration by mode

`MCP_MODE` env var controls which tools register at startup. An LLM cannot call a tool that isn't registered.

| Mode | Tools registered |
|---|---|
| `read_only` (default) | Schema inspection, data exploration, query execution (gated by Layer 2), diagnostics, dev helpers that don't write |
| `read_write` | Above + DML (insert/update/delete/transactions), `kill_query`, `generate_test_data`, `create_database` |
| `admin` | Above + DDL (create/alter/drop/truncate/rename table, drop_database, reset_table) |

### Layer 2 — `execute_sql` classifier

Because `execute_sql` accepts arbitrary SQL, it needs runtime checks too. The classifier in `safety.py`:

1. Parses with `sqlparse` to strip comments/whitespace and split statements
2. **Rejects multi-statement** input (more than one statement after stripping) — eliminates piggyback attacks
3. Classifies leading keyword:
   - `SELECT / SHOW / DESCRIBE / DESC / EXPLAIN / USE / WITH` → **read**
   - `INSERT / UPDATE / DELETE / REPLACE` → **write**
   - `CREATE / ALTER / DROP / TRUNCATE / RENAME / GRANT / REVOKE` → **ddl**
4. **`UPDATE` / `DELETE` without `WHERE`** → reject even in `read_write` mode unless `allow_unbounded=true` arg passed
5. **`DROP DATABASE` / `DROP TABLE` / `TRUNCATE`** → require explicit `confirm` argument that matches the object name exactly (no LLM-side bypass possible without retyping the name)
6. Check current `MCP_MODE` against statement class → allow or reject with explanatory error

### Recommended DB user setup (in README)

Reusable SQL snippets users can run to create properly-privileged accounts:
- `mcp_readonly_user` — `GRANT SELECT, SHOW VIEW, PROCESS, REPLICATION CLIENT ON *.*`
- `mcp_dev_user` — above + `INSERT, UPDATE, DELETE, EXECUTE` on a specific schema
- `mcp_admin_user` — above + `CREATE, ALTER, DROP, INDEX, REFERENCES` on a specific schema

---

## 5. Tool catalog

~40 tools across 6 categories. Mode tag indicates the minimum `MCP_MODE` required.

### 5.1 Schema inspection (read_only)
- `list_databases` — all databases visible to user
- `list_tables(database)` — tables + views with estimated row counts
- `describe_table(database, table)` — columns, types, defaults, nullability, key info
- `get_table_schema(database, table)` — full `SHOW CREATE TABLE`
- `list_indexes(database, table)` — indexes with cardinality
- `list_foreign_keys(database, table)` — FKs in/out (via `information_schema.KEY_COLUMN_USAGE`)
- `list_views(database)` / `get_view_definition(database, view)`
- `list_routines(database)` / `get_routine_definition(database, routine)` — procs + funcs
- `list_triggers(database)` / `get_trigger_definition(database, trigger)`
- `list_events(database)`
- `get_table_size(database, table=None)` — data/index/total bytes + row count for one or all

### 5.2 Data exploration (read_only)
- `sample_rows(database, table, limit=10, where=None)` — `SELECT *` with safety cap
- `count_rows(database, table, where=None, estimate=False)` — exact or estimated
- `column_stats(database, table, column)` — min/max/avg/null-count/distinct-count
- `top_values(database, table, column, k=10)` — top-K frequent values + counts
- `find_duplicates(database, table, columns)` — duplicate rows by column set

### 5.3 Query execution (read_only, gated by Layer 2)
- `execute_sql(sql, params=None, database=None, allow_unbounded=False, confirm=None)` — parameterized SQL
- `explain_query(sql, database=None)` — `EXPLAIN FORMAT=JSON` (does not run)
- `explain_analyze_query(sql, database=None)` — `EXPLAIN ANALYZE` (actually runs)
- `profile_query(sql, database=None)` — runs with `SET profiling=1`, returns timing breakdown

### 5.4 Diagnostics / investigation (read_only, except `kill_query`)
- `show_processlist()`
- `kill_query(process_id, confirm=process_id)` — **read_write**
- `show_status(pattern=None)` — global status vars
- `show_variables(pattern=None)` — system variables
- `show_engine_innodb_status()`
- `show_open_tables(database=None)`
- `list_locks()` — current locks from `performance_schema.data_locks` (falls back to `information_schema.INNODB_LOCKS` on older MariaDB)
- `list_long_running_queries(min_seconds=10)`
- `get_slow_queries(limit=20)` — recent rows from `mysql.slow_log` if enabled, else helpful error
- `replication_status()` — `SHOW REPLICA STATUS` (falls back to `SHOW SLAVE STATUS`)
- `server_info()` — version, uptime, charset, sql_mode, time_zone, current_user

### 5.5 Write — DML (read_write)
- `insert_row(database, table, values: dict)` — typed insert; returns last_insert_id
- `update_rows(database, table, values: dict, where: dict, allow_unbounded=False)` — rejects empty WHERE unless flagged
- `delete_rows(database, table, where: dict, allow_unbounded=False)` — same rule
- `begin_transaction()` / `commit()` / `rollback()` — checks out a single connection from the pool and pins it process-wide until `commit`/`rollback` (stdio MCP = one process = one session). Only one open transaction at a time; second `begin_transaction` returns `TRANSACTION_ALREADY_OPEN` error. Returns transaction id for traceability.

### 5.6 Write — DDL (admin, except `create_database` which is read_write)
- `create_database(database)` — **read_write**
- `drop_database(database, confirm=database)` — **admin**
- `create_table(database, table, columns: list[dict], primary_key=None, indexes=None)`
- `alter_table(database, table, add=None, modify=None, drop=None)`
- `drop_table(database, table, confirm=table)`
- `truncate_table(database, table, confirm=table)`
- `create_index(database, table, name, columns, unique=False)` / `drop_index(database, table, name)`
- `rename_table(database, old_name, new_name)`

### 5.7 Dev helpers
- `validate_sql(sql)` — read_only — parse-only via `EXPLAIN`, returns warnings/errors without executing
- `compare_table_schemas(db_a, table_a, db_b, table_b)` — read_only — DDL diff
- `generate_test_data(database, table, count=100, overrides: dict=None)` — read_write — bulk-insert plausible fakes inferred from column types
- `reset_table(database, table, confirm=table)` — admin — TRUNCATE + optional reseed

---

## 6. Error handling

All tools return a uniform shape:

```json
{ "ok": true, "data": { ... } }
```
or
```json
{ "ok": false, "error": { "code": "SAFETY_BLOCKED", "message": "...", "sql_state": null, "hint": "..." } }
```

Error codes (enumerated in `errors.py`):
- `SAFETY_BLOCKED` — Layer 2 rejected the SQL
- `MODE_FORBIDDEN` — mode doesn't permit this operation
- `CONFIRM_REQUIRED` — destructive op missing `confirm` arg
- `CONFIRM_MISMATCH` — `confirm` value didn't match expected
- `MULTI_STATEMENT` — `;`-separated input rejected
- `UNBOUNDED_WRITE` — `UPDATE`/`DELETE` without WHERE
- `DB_ERROR` — driver exception (preserves SQLSTATE in `sql_state`)
- `POOL_TIMEOUT` — couldn't acquire connection within 30s
- `TRUNCATED_RESULT` — informational; result was capped (set on success too via `truncated: true` flag)
- `TRANSACTION_ALREADY_OPEN` — `begin_transaction` called while one is already in flight
- `NO_TRANSACTION` — `commit` / `rollback` called with no open transaction
- `INVALID_ARG` — pydantic validation failure (FastMCP raises this)

DB driver errors are caught at the `db.py` boundary and mapped. SQLSTATE preserved when available.

---

## 7. Output truncation

Long results are capped server-side to keep token usage sane:

- `MCP_MAX_ROWS` (default 500) — caps row count from `execute_sql`, `sample_rows`, `top_values`
- `MCP_MAX_BYTES` (default 1_048_576 = 1 MB) — caps total JSON-serialized payload
- When triggered, response includes `truncated: true` and `truncation_reason: "rows" | "bytes"`

`formatting.py` also handles JSON-unsafe types:
- `Decimal` → string (avoid float precision loss)
- `datetime` / `date` → ISO 8601 string
- `bytes` → base64 string with `__bytes__: true` marker
- `bytearray` → same as bytes

---

## 8. Connection pool

Small homegrown pool in `db.py`:

- Bounded by `MCP_MAX_POOL_SIZE` (default 10)
- Connections lazily created
- Acquire timeout 30s → `POOL_TIMEOUT` error
- Connections auto-reconnect on `OperationalError` (lost connection)
- Sticky-connection support for transactions: `begin_transaction` checks out a single connection and pins it process-wide until `commit`/`rollback`; returned to the pool on `commit`, `rollback`, or process exit. Only one open transaction at a time.

---

## 9. Configuration

All via environment variables (typically a `.env` in the working dir):

| Variable | Description | Required | Default |
|---|---|---|---|
| `DB_HOST` | MariaDB host | Yes | `localhost` |
| `DB_PORT` | MariaDB port | No | `3306` |
| `DB_USER` | DB username | Yes | — |
| `DB_PASSWORD` | DB password | Yes | — |
| `DB_NAME` | Default schema | No | — |
| `DB_CHARSET` | Connection charset | No | `utf8mb4` |
| `DB_SSL` | Enable TLS | No | `false` |
| `DB_SSL_CA` | CA cert path | No | — |
| `DB_SSL_CERT` | Client cert path | No | — |
| `DB_SSL_KEY` | Client key path | No | — |
| `DB_SSL_VERIFY_CERT` | Verify server cert | No | `true` |
| `MCP_MODE` | `read_only` / `read_write` / `admin` | No | `read_only` |
| `MCP_MAX_POOL_SIZE` | Max pool size | No | `10` |
| `MCP_MAX_ROWS` | Row cap on result-bearing tools | No | `500` |
| `MCP_MAX_BYTES` | Byte cap on result payloads | No | `1048576` |
| `MCP_QUERY_TIMEOUT_SEC` | Per-query timeout | No | `30` |
| `MCP_LOG_LEVEL` | `DEBUG` / `INFO` / `WARNING` / `ERROR` | No | `INFO` |

---

## 10. Project layout

```
mariadb-mcp/
├── README.md                    # user manual
├── requirements.txt
├── requirements-dev.txt
├── pyproject.toml               # pip-installable; entry_point: mariadb-mcp
├── .env.example
├── docs/
│   └── superpowers/specs/2026-05-21-mariadb-mcp-design.md   # this file
├── src/mariadb_mcp/
│   ├── __init__.py
│   ├── __main__.py              # python -m mariadb_mcp
│   ├── server.py                # FastMCP app; tool registration by mode
│   ├── config.py
│   ├── db.py                    # pool + execute
│   ├── safety.py                # SQL classifier
│   ├── formatting.py            # truncation + JSON converters
│   ├── errors.py                # error code constants + helpers
│   └── operations/
│       ├── __init__.py
│       ├── schema.py
│       ├── data.py
│       ├── query.py
│       ├── diagnostics.py
│       ├── write_dml.py
│       ├── write_ddl.py
│       └── devhelpers.py
└── tests/
    ├── conftest.py              # DB fixture (testcontainers or MARIADB_TEST_DSN env var)
    ├── test_safety.py           # unit tests for classifier (no DB)
    ├── test_formatting.py       # unit tests for truncation/JSON (no DB)
    ├── test_schema.py
    ├── test_data.py
    ├── test_query.py
    ├── test_diagnostics.py
    ├── test_write_dml.py
    ├── test_write_ddl.py
    ├── test_devhelpers.py
    └── test_e2e.py              # MCP client → server over stdio
```

---

## 11. User docs (README.md)

A single comprehensive README with these sections:

1. **What it is** — one paragraph + 30-second quickstart
2. **Install** — `python -m venv .venv`, `source .venv/bin/activate`, `pip install -e .`
3. **Configure** — `.env` table (all env vars), explanation of `MCP_MODE` tiers, copy-paste DB-user SQL snippets
4. **Connect to your assistant** — copy-paste JSON for Claude Desktop, Claude Code, Cursor, Windsurf
5. **Safety model** — the two layers, the GRANT caveat, the recommended user setups
6. **Tool reference** — every tool: signature, params, example call, example output
7. **Common workflows** — investigate a slow query; find missing indexes; seed dev data; diff staging vs prod schema; debug a deadlock
8. **Troubleshooting** — connection refused; mode mismatch; truncation behavior; transaction stuck
9. **Development** — run tests, project layout, contribution notes

---

## 12. Testing strategy

- **Unit tests** (no DB): `safety.py` classifier (positive + negative cases for every rule), `formatting.py` truncation + type converters, `config.py` env parsing
- **Integration tests** (real DB): every operation tested against a MariaDB 11 instance, either via `testcontainers[mariadb]` or via `MARIADB_TEST_DSN` env var when the user has a local MariaDB. Tests create/drop a disposable schema per session.
- **End-to-end test**: spin up the MCP server over stdio, send `tools/list` and a few `tools/call` requests via an in-process MCP client, assert mode-based tool visibility and a happy-path call per category.
- **Safety tests are non-negotiable** — every `safety.py` rule has at least one accept case and one reject case.

---

## 13. Acceptance criteria

The project is "done" (v0.1) when:
- [ ] `pip install -e .` works on macOS, Linux, Windows from a fresh venv
- [ ] `python -m mariadb_mcp` boots and registers the right tool set for `MCP_MODE=read_only`
- [ ] Claude Desktop config snippet from README connects and lists tools
- [ ] All 40 tools implemented and integration-tested
- [ ] All safety classifier rules have unit tests (accept + reject)
- [ ] README covers all 9 sections above with copy-paste examples
- [ ] `pytest` runs green against MariaDB 11

---

## 14. Open questions / deferred

- Should `generate_test_data` infer fakes from column comments or just types? → Just types for v0.1; comments-driven hints later.
- Streaming large result sets? → Not in v0.1; truncate instead.
- Audit log of mutating tool calls? → Not in v0.1; rely on DB's own general/slow log if needed.
