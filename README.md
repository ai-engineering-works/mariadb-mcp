# mariadb-mcp

Comprehensive Python MCP server for MariaDB. Gives an AI coding assistant 50+ tools to **develop, test, and investigate** against a MariaDB (or MySQL) database — safely gated by a 3-tier mode system.

> Inspired by the official [`mariadb/mcp`](https://github.com/mariadb/mcp) server, which is read-only-focused. This project adds DML, DDL, diagnostics, and dev helpers while keeping the safety model explicit.

---

## Table of contents

1. [Quickstart](#quickstart)
2. [Install](#install)
3. [Configure](#configure)
4. [Connect your AI assistant](#connect-your-ai-assistant)
5. [Safety model](#safety-model)
6. [Tool reference](#tool-reference)
7. [Common workflows](#common-workflows)
8. [Troubleshooting](#troubleshooting)
9. [Development](#development)

---

## Quickstart

```bash
git clone <your-fork> mariadb-mcp && cd mariadb-mcp

python3 -m venv .venv
source .venv/bin/activate
pip install -e .

cp .env.example .env
$EDITOR .env     # set DB_USER, DB_PASSWORD at minimum

python -m mariadb_mcp
```

Then drop the snippet from [Connect your AI assistant](#connect-your-ai-assistant) into your client config.

---

## Install

**Requirements**

- Python 3.11+ (3.14 tested)
- A reachable MariaDB or MySQL server (MySQL 5.7+, MariaDB 10.x or 11.x)

**Steps**

```bash
python3 -m venv .venv
source .venv/bin/activate           # Windows: .venv\Scripts\activate
pip install -e .                    # production deps
pip install -e ".[dev]"             # + dev/test deps
```

The package installs a console script `mariadb-mcp` equivalent to `python -m mariadb_mcp`.

---

## Configure

Configuration is environment-driven. Copy `.env.example` to `.env` and edit:

| Variable | Description | Default |
|---|---|---|
| `DB_HOST` | MariaDB host | `localhost` |
| `DB_PORT` | MariaDB port | `3306` |
| `DB_USER` | DB username (**required**) | — |
| `DB_PASSWORD` | DB password (**required**) | — |
| `DB_NAME` | Default schema (optional) | — |
| `DB_CHARSET` | Charset | `utf8mb4` |
| `DB_SSL` | Enable TLS | `false` |
| `DB_SSL_CA` | CA cert path | — |
| `DB_SSL_CERT` | Client cert | — |
| `DB_SSL_KEY` | Client key | — |
| `DB_SSL_VERIFY_CERT` | Verify server cert | `true` |
| `MCP_MODE` | `read_only` / `read_write` / `admin` | `read_only` |
| `MCP_MAX_POOL_SIZE` | Max DB connections | `10` |
| `MCP_MAX_ROWS` | Row cap on results | `500` |
| `MCP_MAX_BYTES` | Byte cap on results | `1048576` |
| `MCP_QUERY_TIMEOUT_SEC` | Per-query timeout | `30` |
| `MCP_LOG_LEVEL` | Log level | `INFO` |

### MCP_MODE — pick your safety tier

| Mode | Tools registered |
|---|---|
| `read_only` (default) | 35 tools: inspection, data exploration, `execute_sql` (SELECT/SHOW/etc.), diagnostics, `validate_sql`, `compare_table_schemas` |
| `read_write` | 44 tools: above + DML (`insert_row`, `update_rows`, `delete_rows`, transactions), `kill_query`, `generate_test_data`, `create_database` |
| `admin` | 53 tools: above + DDL (`create_table`, `alter_table`, `drop_table`, `truncate_table`, `drop_database`, `create_index`, `drop_index`, `rename_table`, `reset_table`) |

Switch by setting `MCP_MODE` and restarting the server. Tools that aren't permitted simply aren't registered — your assistant can't call them.

### Recommended DB users

The mode flag is best-effort; the only **absolute** guarantee is the DB user's GRANTs. Create dedicated users:

```sql
-- read_only
CREATE USER 'mcp_readonly'@'%' IDENTIFIED BY 'CHANGE_ME';
GRANT SELECT, SHOW VIEW, PROCESS, REPLICATION CLIENT ON *.* TO 'mcp_readonly'@'%';

-- read_write (replace mydb)
CREATE USER 'mcp_dev'@'%' IDENTIFIED BY 'CHANGE_ME';
GRANT SELECT, SHOW VIEW, PROCESS, REPLICATION CLIENT ON *.* TO 'mcp_dev'@'%';
GRANT INSERT, UPDATE, DELETE, EXECUTE, CREATE TEMPORARY TABLES, LOCK TABLES ON mydb.* TO 'mcp_dev'@'%';

-- admin (replace mydb)
CREATE USER 'mcp_admin'@'%' IDENTIFIED BY 'CHANGE_ME';
GRANT SELECT, SHOW VIEW, PROCESS, REPLICATION CLIENT ON *.* TO 'mcp_admin'@'%';
GRANT ALL PRIVILEGES ON mydb.* TO 'mcp_admin'@'%';

FLUSH PRIVILEGES;
```

---

## Connect your AI assistant

### Claude Desktop

Edit `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS) or the equivalent on Windows/Linux:

```json
{
  "mcpServers": {
    "mariadb": {
      "command": "/absolute/path/to/.venv/bin/python",
      "args": ["-m", "mariadb_mcp"],
      "env": {
        "DB_HOST": "localhost",
        "DB_PORT": "3306",
        "DB_USER": "mcp_readonly",
        "DB_PASSWORD": "...",
        "DB_NAME": "mydb",
        "MCP_MODE": "read_only"
      }
    }
  }
}
```

### Claude Code

Add to `.claude/mcp.json` in your project (or run `claude mcp add`):

```json
{
  "mcpServers": {
    "mariadb": {
      "command": "/absolute/path/to/.venv/bin/python",
      "args": ["-m", "mariadb_mcp"],
      "env": { "DB_USER": "mcp_dev", "DB_PASSWORD": "...", "DB_NAME": "mydb", "MCP_MODE": "read_write" }
    }
  }
}
```

### Cursor

`~/.cursor/mcp.json` — same shape as Claude Desktop.

### Windsurf

`~/.codeium/windsurf/mcp_config.json` — same shape.

---

## Safety model

Two layers of defense:

1. **Tool registration by mode** (`MCP_MODE`). Write/DDL tools simply aren't registered when the mode doesn't allow them. The LLM cannot call a tool it can't see.
2. **SQL classifier on `execute_sql`.** Because this tool accepts arbitrary SQL, every call is parsed and checked:
   - Multi-statement input (`SELECT 1; DROP TABLE x`) is rejected (`MULTI_STATEMENT`)
   - Statement is classified as read/write/DDL and matched against the current mode (`MODE_FORBIDDEN`)
   - `UPDATE`/`DELETE` without a `WHERE` are rejected (`UNBOUNDED_WRITE`) unless `allow_unbounded=true` is explicitly passed
   - `DROP DATABASE` / `DROP TABLE` / `TRUNCATE` require a `confirm` argument that exactly matches the target name, case-sensitive (`CONFIRM_REQUIRED` / `CONFIRM_MISMATCH`)
   - Multi-table `DROP TABLE t1, t2` is rejected outright (the confirm gate would only verify the first name)

> **Critical caveat.** The classifier is best-effort. An adversarial author can probably find ways around regex-based classification (creative comments, obscure dialect features, WHERE inside a string literal that the regex naively sees). **The only absolute guarantee is the DB user's GRANTs.** Use the SQL snippets above to create properly-scoped users.

All tools return a uniform envelope:

```json
{ "ok": true,  "data": { ... } }
{ "ok": false, "error": { "code": "...", "message": "...", "sql_state": null, "hint": null } }
```

Error codes: `SAFETY_BLOCKED`, `MODE_FORBIDDEN`, `CONFIRM_REQUIRED`, `CONFIRM_MISMATCH`, `MULTI_STATEMENT`, `UNBOUNDED_WRITE`, `DB_ERROR`, `POOL_TIMEOUT`, `TRUNCATED_RESULT`, `TRANSACTION_ALREADY_OPEN`, `NO_TRANSACTION`, `INVALID_ARG`.

### Transaction limitations (v0.1)

`begin_transaction()` pins one connection process-wide. **Only `execute_sql()` participates in the transaction** — the convenience helpers (`insert_row`, `update_rows`, `delete_rows`) always run on a fresh auto-committed connection. To run multi-statement transactions, use `execute_sql` between `begin_transaction` and `commit`/`rollback`.

---

## Tool reference

All 53 tools. The **Mode** column shows the minimum `MCP_MODE` that registers the tool.

### Schema inspection — read_only

| Tool | Params | Description |
|---|---|---|
| `list_databases` | — | All databases visible to the connected user |
| `list_tables` | `database` | Tables + views in a schema with estimated row counts |
| `describe_table` | `database, table` | Columns (name, type, nullable, key, default, comment) |
| `get_table_schema` | `database, table` | Full `SHOW CREATE TABLE` |
| `list_indexes` | `database, table` | Indexes with cardinality |
| `list_foreign_keys` | `database, table` | FKs in/out |
| `list_views` | `database` | Views in schema |
| `get_view_definition` | `database, view` | View DDL |
| `list_routines` | `database` | Procs + functions |
| `get_routine_definition` | `database, routine, routine_type` | `routine_type` = `PROCEDURE` or `FUNCTION` |
| `list_triggers` | `database` | Triggers in schema |
| `get_trigger_definition` | `database, trigger` | Trigger DDL |
| `list_events` | `database` | Scheduled events |
| `get_table_size` | `database, table?` | Bytes + estimated rows (all tables if `table` omitted) |

### Data exploration — read_only

| Tool | Params | Description |
|---|---|---|
| `sample_rows` | `database, table, limit=10, where=None` | `SELECT *` with optional WHERE; capped by `MCP_MAX_ROWS`. **`where` is raw SQL.** |
| `count_rows` | `database, table, where=None, estimate=False` | Exact `COUNT(*)` or estimated (`TABLE_ROWS`) when no WHERE |
| `column_stats` | `database, table, column` | min/max/avg/total/null_count/distinct_count |
| `top_values` | `database, table, column, k=10` | Top-K most frequent non-NULL values |
| `find_duplicates` | `database, table, columns, limit=100` | Duplicate groups by column set |

### Query execution — read_only (writes need higher mode)

| Tool | Params | Description |
|---|---|---|
| `execute_sql` | `sql, params=None, confirm=None, allow_unbounded=False` | Parameterized SQL; passed through the safety classifier |
| `explain_query` | `sql` | `EXPLAIN FORMAT=JSON` — does not run the query |
| `explain_analyze_query` | `sql` | `ANALYZE FORMAT=JSON` — **runs the query**, returns actuals |
| `profile_query` | `sql` | Runs with `SET profiling=1`, returns timing breakdown |

### Diagnostics — read_only (except `kill_query`)

| Tool | Params | Description |
|---|---|---|
| `show_processlist` | — | All current connections + queries |
| `show_status` | `pattern=None` | Global status vars (LIKE pattern) |
| `show_variables` | `pattern=None` | Global system variables |
| `show_engine_innodb_status` | — | Full InnoDB status dump (requires PROCESS grant) |
| `show_open_tables` | `database=None` | Currently-open table cache |
| `list_locks` | — | Current locks (`performance_schema.data_locks`) |
| `list_long_running_queries` | `min_seconds=10` | Processlist filtered by `TIME >= min_seconds` |
| `get_slow_queries` | `limit=20` | Recent rows from `mysql.slow_log` if enabled |
| `replication_status` | — | `SHOW REPLICA STATUS` (falls back to `SLAVE STATUS`) |
| `server_info` | — | Version, hostname, charset, sql_mode, uptime, current_user |
| `kill_query` | `process_id, confirm` | **read_write** — kills a single query; `confirm` must equal `process_id` |

### Dev helpers — mode varies

| Tool | Mode | Description |
|---|---|---|
| `validate_sql` | read_only | EXPLAINs the SQL without running it |
| `compare_table_schemas` | read_only | Unified diff of two tables' DDL |
| `generate_test_data` | read_write | Inserts N rows of plausible fakes inferred from column types |
| `reset_table` | admin | TRUNCATE + optional reseed; requires `confirm` |

### Write — DML (read_write)

| Tool | Params | Description |
|---|---|---|
| `insert_row` | `database, table, values: dict` | Returns `lastrowid`. Does NOT enroll in open transaction. |
| `update_rows` | `database, table, values, where, allow_unbounded=False` | Rejects empty `where` unless flagged |
| `delete_rows` | `database, table, where, allow_unbounded=False` | Same rule |
| `begin_transaction` | — | Pins a connection process-wide; returns `transaction_id` |
| `commit` | — | Commits and returns the pinned connection |
| `rollback` | — | Rolls back and returns the pinned connection |
| `create_database` | `database` | `CREATE DATABASE IF NOT EXISTS` |

### Write — DDL (admin)

| Tool | Params | Description |
|---|---|---|
| `drop_database` | `database, confirm` | `confirm` must equal `database` |
| `create_table` | `database, table, columns, primary_key?, indexes?` | See column-spec example below |
| `alter_table` | `database, table, add?, modify?, drop?` | At least one of add/modify/drop required |
| `drop_table` | `database, table, confirm` | `confirm` must equal `table` |
| `truncate_table` | `database, table, confirm` | `confirm` must equal `table` |
| `create_index` | `database, table, name, columns, unique=False` | |
| `drop_index` | `database, table, name` | |
| `rename_table` | `database, old_name, new_name` | Within same DB |

### Column spec format (used by `create_table` and `alter_table`)

```json
{
  "name": "email",
  "type": "VARCHAR(255)",
  "nullable": false,
  "default": "unknown@example.com",
  "auto_increment": false,
  "comment": "user email"
}
```

The `type` field is sanity-checked — semicolons, comment markers (`--`, `/*`), and null bytes are rejected.

---

## Common workflows

### 1. Investigate a slow query

> "The orders dashboard is slow. Run `show_processlist` and `list_long_running_queries`. For the slowest, get the EXPLAIN plan and check `list_indexes` on the joined tables — recommend missing indexes."

The assistant chains: `list_long_running_queries` → `explain_query` → `list_indexes` → suggests `CREATE INDEX`.

### 2. Find missing indexes

> "Which tables in `mydb` have queries with `Using filesort` or `Using temporary` in their EXPLAIN? Check the largest 5 tables by `get_table_size`."

### 3. Seed dev data

> "Reset the `users` table and seed it with 200 fake rows."

→ `reset_table("mydb", "users", confirm="users", seed_count=200)` (requires `admin` mode)

### 4. Diff staging vs prod schema

> "Compare `prod.users` to `staging.users`."

→ `compare_table_schemas("prod", "users", "staging", "users")`

### 5. Debug a deadlock

> "Run `show_engine_innodb_status` and `list_locks`, then summarize what's holding what."

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Tool 'insert_row' not found` | `MCP_MODE=read_only` | Set `MCP_MODE=read_write` and restart |
| `MODE_FORBIDDEN` on a DDL call | Mode mismatch | Set `MCP_MODE=admin` and restart |
| `CONFIRM_REQUIRED` on drop/truncate | Missing `confirm` arg | Pass `confirm=<exact target name>` |
| `CONFIRM_MISMATCH` | Case or name doesn't match | Match the table/db name **exactly** (case-sensitive) |
| `MULTI_STATEMENT` | `;`-separated SQL | Submit one statement per call |
| `UNBOUNDED_WRITE` | `UPDATE`/`DELETE` without `WHERE` | Add a `WHERE` clause, or pass `allow_unbounded=true` (use sparingly) |
| `POOL_TIMEOUT` | All connections in use | Increase `MCP_MAX_POOL_SIZE` |
| Result shows `truncated: true` | Hit `MCP_MAX_ROWS` or `MCP_MAX_BYTES` | Add `LIMIT`/`WHERE`, or raise the cap |
| `Can't connect to MySQL server` | DB unreachable | Check `DB_HOST`, network, MariaDB is running |
| `show_engine_innodb_status` returns `""` | DB user lacks `PROCESS` | `GRANT PROCESS ON *.* TO 'mcp_user'@'%';` |
| `insert_row` ran but isn't in my transaction | DML helpers don't enroll in transactions | Use `execute_sql("INSERT ...")` instead |
| `SAFETY_BLOCKED` on `DROP TABLE a, b` | Multi-table DROP rejected | Issue one DROP TABLE per table |

---

## Development

```bash
# Install dev deps
pip install -e ".[dev]"

# Run unit tests (no DB required)
pytest tests/test_errors.py tests/test_formatting.py tests/test_config.py tests/test_safety.py -v

# Run integration tests (needs MariaDB)
export MARIADB_TEST_DSN="mysql://root:rootpw@localhost:3306"
pytest -v

# Or use Docker / testcontainers (no DSN needed; pytest will spin one up)
pytest -v
```

### Project layout

```
src/mariadb_mcp/
  server.py        FastMCP app; mode-based tool registration
  config.py        env vars → Config
  db.py            connection pool + execute helpers
  safety.py        SQL classifier + mode/confirm enforcement
  formatting.py    truncation + JSON converters
  errors.py        error codes + envelopes
  operations/      pure functions per tool category
    schema.py data.py query.py diagnostics.py
    write_dml.py write_ddl.py devhelpers.py
tests/             unit + integration + e2e
```

### Contributing

- New tools live in `operations/<category>.py` as pure functions taking a `Pool`
- Wire them up in `server.py` under the right mode gate
- Add integration tests using the `pool` + `mcp_config` fixtures from `conftest.py`
- For new SQL statement types, add classifier rules to `safety.py`

### License

MIT.
