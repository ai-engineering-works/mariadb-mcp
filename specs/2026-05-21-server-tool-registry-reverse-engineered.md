# FastMCP server & tool registry (reverse-engineered)

**Ticket:** none
**Status:** draft-reverse-engineered
**Scope:** backend-only
**Created:** 2026-05-21
**Reverse-engineered from:**
  - `src/mariadb_mcp/server.py`
  - `src/mariadb_mcp/__main__.py`
  - `tests/test_server_registration.py`
  - `tests/test_e2e.py` (stdio round-trip)
  - `README.md` — "Tools" section (lines 202+)

## Intent

The FastMCP `app` is the externally-observable contract surface of the server. `build_app(cfg)` instantiates the pool, registers tool functions, and gates registration by `cfg.mode`. Every tool delegates to an `operations/` module function via a uniform `_wrap` adapter that catches `MCPError`/`ValueError`, applies `json_safe`, and returns the standard envelope. The LLM only ever sees tools that are permitted at the current tier — there is no in-tool "permission denied" branch.

## Acceptance criteria

### Registration semantics

- [x] `build_app(cfg) -> (FastMCP, Pool)` constructs the app and pool, registers tools, and returns both for caller-owned shutdown
- [x] Tools that depend on `pool` and `cfg` close over those values at registration time
- [x] `_wrap(fn)` catches `MCPError` → `err(code, message, sql_state, hint)`; catches `ValueError` → `err(INVALID_ARG, …)`; everything else propagates
- [x] Successful return is wrapped as `ok(json_safe(result))`

### Tier-gated registration

- [x] Read-only mode registers **schema, data, query (with internal safety gate), diagnostics (except `kill_query`), validate_sql, compare_table_schemas** — and nothing from DML or DDL
- [x] Read-write mode additionally registers: `insert_row`, `update_rows`, `delete_rows`, `begin_transaction`, `commit`, `rollback`, `kill_query`, `generate_test_data`, `create_database`
- [x] Admin mode additionally registers: `drop_database`, `create_table`, `alter_table`, `drop_table`, `truncate_table`, `create_index`, `drop_index`, `rename_table`, `reset_table`
- [x] An unsupported `MCP_MODE` is caught earlier in `load_config`, not here

### Tool roster (authoritative — taken from `server.py`)

| Tool | Module fn | Min mode |
|---|---|---|
| `list_databases` | `schema.list_databases` | read_only |
| `list_tables` | `schema.list_tables` | read_only |
| `describe_table` | `schema.describe_table` | read_only |
| `get_table_schema` | `schema.get_table_schema` | read_only |
| `list_indexes` | `schema.list_indexes` | read_only |
| `list_foreign_keys` | `schema.list_foreign_keys` | read_only |
| `list_views` | `schema.list_views` | read_only |
| `get_view_definition` | `schema.get_view_definition` | read_only |
| `list_routines` | `schema.list_routines` | read_only |
| `get_routine_definition` | `schema.get_routine_definition` | read_only |
| `list_triggers` | `schema.list_triggers` | read_only |
| `get_trigger_definition` | `schema.get_trigger_definition` | read_only |
| `list_events` | `schema.list_events` | read_only |
| `get_table_size` | `schema.get_table_size` | read_only |
| `sample_rows` | `data.sample_rows` | read_only |
| `count_rows` | `data.count_rows` | read_only |
| `column_stats` | `data.column_stats` | read_only |
| `top_values` | `data.top_values` | read_only |
| `find_duplicates` | `data.find_duplicates` | read_only |
| `execute_sql` | `query.execute_sql` | read_only (internally safety-gated) |
| `explain_query` | `query.explain_query` | read_only |
| `explain_analyze_query` | `query.explain_analyze_query` | read_only |
| `profile_query` | `query.profile_query` | read_only |
| `show_processlist` | `diagnostics.show_processlist` | read_only |
| `show_status` | `diagnostics.show_status` | read_only |
| `show_variables` | `diagnostics.show_variables` | read_only |
| `show_engine_innodb_status` | `diagnostics.show_engine_innodb_status` | read_only |
| `show_open_tables` | `diagnostics.show_open_tables` | read_only |
| `list_locks` | `diagnostics.list_locks` | read_only |
| `list_long_running_queries` | `diagnostics.list_long_running_queries` | read_only |
| `get_slow_queries` | `diagnostics.get_slow_queries` | read_only |
| `replication_status` | `diagnostics.replication_status` | read_only |
| `server_info` | `diagnostics.server_info` | read_only |
| `validate_sql` | `devhelpers.validate_sql` | read_only |
| `compare_table_schemas` | `devhelpers.compare_table_schemas` | read_only |
| `insert_row` | `write_dml.insert_row` | read_write |
| `update_rows` | `write_dml.update_rows` | read_write |
| `delete_rows` | `write_dml.delete_rows` | read_write |
| `begin_transaction` | `write_dml.begin_transaction` | read_write |
| `commit` | `write_dml.commit` | read_write |
| `rollback` | `write_dml.rollback` | read_write |
| `kill_query` | `diagnostics.kill_query` | read_write |
| `generate_test_data` | `devhelpers.generate_test_data` | read_write |
| `create_database` | `write_ddl.create_database` | read_write |
| `drop_database` | `write_ddl.drop_database` | admin |
| `create_table` | `write_ddl.create_table` | admin |
| `alter_table` | `write_ddl.alter_table` | admin |
| `drop_table` | `write_ddl.drop_table` | admin |
| `truncate_table` | `write_ddl.truncate_table` | admin |
| `create_index` | `write_ddl.create_index` | admin |
| `drop_index` | `write_ddl.drop_index` | admin |
| `rename_table` | `write_ddl.rename_table` | admin |
| `reset_table` | `devhelpers.reset_table` | admin |

That's **35** tools at `read_only`, **44** at `read_write`, **53** at `admin`. [needs review — README claims "50+" and "53 tools at admin"; verify count exactly]

### Lifecycle

- [x] `main()` loads config, builds app+pool, runs `app.run()` (FastMCP stdio default), and calls `pool.close()` in a `finally` block
- [x] FastMCP version compatibility: `FastMCP(name="mariadb-mcp")` with `TypeError` fallback to `FastMCP("mariadb-mcp")` for older 2.x

## Contract surface

```python
def build_app(cfg: Config) -> tuple[FastMCP, Pool]: ...
def main() -> None: ...  # entrypoint for python -m mariadb_mcp

# Internal wrapper — not exported but defines envelope semantics
def _wrap(fn) -> Callable[..., dict]:
    # ok(json_safe(result))  on success
    # err(e.code, …)         on MCPError
    # err(INVALID_ARG, …)    on ValueError
```

### Envelope (every tool)

```json
{ "ok": true, "data": <json_safe payload> }
```

```json
{ "ok": false, "error": { "code": "...", "message": "...", "sql_state": null, "hint": null } }
```

## Non-goals

- HTTP/SSE transport — FastMCP stdio only (`app.run()` default).
- Per-tool authentication or RBAC beyond `MCP_MODE` tiering.
- Dynamic tool registration after startup.
- Tool response streaming.

## Files likely to change

- `src/mariadb_mcp/server.py` — primary
- `src/mariadb_mcp/__main__.py` — if entry-point semantics change
- `tests/test_server_registration.py` — if the roster changes
- `tests/test_e2e.py` — stdio round-trip
- `README.md` "Tools" section — must mirror the tool roster

## Tests required

- `test_server_registration.py` must assert presence/absence of representative tools at each tier for any new tool added
- `test_e2e.py` provides one end-to-end stdio handshake — keep that green
- Every new tool added must have its operations-module test plus an entry in the registration test

[needs review — there is no test that enumerates the *exact* tool count at each tier; consider adding `assert len(names) == EXPECTED_AT_TIER` to pin the roster]

## Open questions

- Should `kill_query` require `confirm` (currently uses `process_id` as the confirm value)? [needs review — verify `confirm: int` argument semantics in `diagnostics.kill_query`]
- Should `execute_sql` be excluded under `read_only` (currently registered, relies on internal safety gate to reject writes)? Argument for excluding: harder to abuse. Argument against: SELECT-only ad-hoc SQL is the most common assistant need. Current: register everywhere, gate inside. [needs review]
- The `validate_sql` tool is registered at `read_only` and is documented as a parser-only/dry-run check — confirm it does not execute. [needs review against `devhelpers.validate_sql` spec]

## Notes

- The tool functions are defined inside `build_app` as closures so `pool` and `cfg` are captured. This makes them un-pickle-able and per-app instance — fine for FastMCP stdio.
- `_wrap`'s `__name__` and `__doc__` are preserved so FastMCP's introspection (used to advertise tool names + docstrings to the LLM) keeps working. Don't lose this if you refactor.
- FastMCP 2.x and 3.x have different internal tool-manager layouts; `tests/test_server_registration.py::_tool_names` accommodates both — keep it that way until the supported floor moves.
