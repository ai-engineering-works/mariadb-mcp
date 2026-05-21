# Diagnostics & investigation operations (reverse-engineered)

**Ticket:** none
**Status:** draft-reverse-engineered
**Scope:** backend-only
**Created:** 2026-05-21
**Reverse-engineered from:**
  - `src/mariadb_mcp/operations/diagnostics.py`
  - `tests/test_diagnostics.py`

## Intent

Read-only inspection of server state: process list, status/variables, InnoDB status, open tables, current locks, long-running queries, slow-query log, replication state, and a one-shot `server_info` snapshot. Plus `kill_query`, the only write-side diagnostic, gated by an exact-match `confirm` (process_id) to prevent accidental kills. All operations degrade gracefully when the requested privilege isn't available — returning an empty list or a `notice` field rather than raising.

## Acceptance criteria

### Read-only inspectors

- [x] `show_processlist(pool) -> list[dict]` — emits `SHOW FULL PROCESSLIST`; rows preserve MariaDB column names verbatim (`Id`, `User`, `Host`, `db`, `Command`, `Time`, `State`, `Info`)
- [x] `show_status(pool, *, pattern=None)` — `SHOW GLOBAL STATUS [LIKE %s]`
- [x] `show_variables(pool, *, pattern=None)` — `SHOW GLOBAL VARIABLES [LIKE %s]`
- [x] `show_engine_innodb_status(pool) -> {"status": str}` — single string blob; on privilege failure returns `{"status": ""}` (does NOT raise)
- [x] `show_open_tables(pool, *, database=None)` — optional db filter via `_safe_ident`
- [x] `list_locks(pool) -> list[dict]` — tries `performance_schema.data_locks` first, falls back to `information_schema.INNODB_LOCKS`, then `[]`; any exception → `[]` (never raises)
- [x] `list_long_running_queries(pool, *, min_seconds=10)` — filters `information_schema.PROCESSLIST` to `COMMAND != 'Sleep' AND TIME >= %s`; returns key-renamed dict (`id`, `user`, `host`, `db`, `command`, `time_sec`, `state`, `query`)
- [x] `get_slow_queries(pool, *, limit=20)` — selects from `mysql.slow_log`; any exception (including "table doesn't exist") returns `{"notice": "<help text>"}`; success returns `{"rows": [...]}`
- [x] `replication_status(pool)` — tries `SHOW REPLICA STATUS`, then `SHOW SLAVE STATUS`; returns `None` if neither returns a row
- [x] `server_info(pool) -> dict` — returns `version`, `hostname`, `os`, `charset`, `sql_mode`, `time_zone`, `current_user`, and best-effort `uptime_sec` (from `SHOW GLOBAL STATUS LIKE 'Uptime'`; `None` on failure)

### `kill_query(pool, process_id, *, confirm)`

- [x] `confirm != process_id` raises `MCPError(CONFIRM_MISMATCH)` — aligned with the confirm-mismatch semantics used by DROP/TRUNCATE via `safety.enforce`.
- [x] Issues `KILL QUERY <int(process_id)>` — process_id coerced via `int()` to avoid identifier injection
- [x] Returns `{"killed_process_id": int}`

## Contract surface

```python
def show_processlist(pool: Pool) -> list[dict]: ...
def kill_query(pool: Pool, process_id: int, *, confirm: int) -> dict: ...
def show_status(pool: Pool, *, pattern: str | None = None) -> list[dict]: ...
def show_variables(pool: Pool, *, pattern: str | None = None) -> list[dict]: ...
def show_engine_innodb_status(pool: Pool) -> dict: ...      # always {"status": str}
def show_open_tables(pool: Pool, *, database: str | None = None) -> list[dict]: ...
def list_locks(pool: Pool) -> list[dict]: ...               # graceful-empty on missing privilege
def list_long_running_queries(pool: Pool, *, min_seconds: int = 10) -> list[dict]: ...
def get_slow_queries(pool: Pool, *, limit: int = 20) -> dict: ...   # {"rows": ...} or {"notice": ...}
def replication_status(pool: Pool) -> dict | None: ...
def server_info(pool: Pool) -> dict: ...
```

### Graceful-degradation policy

- `show_engine_innodb_status`, `list_locks`, `get_slow_queries`, `replication_status`, `server_info.uptime_sec` all **swallow exceptions** and return a sentinel (empty / `None` / `{"notice": ...}`).
- Rationale: these diagnostics are exploratory. Requiring full privilege would block the LLM from doing useful inspection on a low-privileged user. The trade-off is that legitimate errors are also hidden — caller must distinguish "feature unavailable" from "broken request".

## Non-goals

- Real-time streaming of processlist or slow log.
- Historical snapshots / time-series storage of diagnostics.
- Multi-server / cluster-wide aggregation.
- Kill-by-user or kill-by-query-text helpers — `kill_query` is process_id only.

## Files likely to change

- `src/mariadb_mcp/operations/diagnostics.py`
- `tests/test_diagnostics.py`
- `src/mariadb_mcp/server.py` (registration of `kill_query` is at `read_write` tier, not `read_only`)

## Tests required

- Any change to graceful-degradation behaviour → assert that the no-privilege path returns the sentinel rather than raising
- Any new field in `server_info` → add an assertion in `test_server_info`
- `kill_query` mismatch test should be preserved; do not switch its error code without intentional cross-module consideration

## Open questions

- (Resolved 2026-05-21) `kill_query` now raises `CONFIRM_MISMATCH` on mismatch, aligned with the DROP/TRUNCATE confirm gate.
- `list_locks` swallows ALL exceptions, including syntax errors in the query (unlikely but possible after a refactor). Consider narrowing to expected DB privilege errors. [needs review]
- `server_info` uses `CURRENT_USER()` and `@@hostname`. On a load-balanced cluster this is the proxy's node, not the client's-perceived node. [needs review]
- `get_slow_queries` returns hard-coded enable instructions in `notice`. Consider parameterising the `long_query_time` value in the hint. [needs review]

## Notes

- `show_status` and `show_variables` use `SHOW GLOBAL` (not session-scoped) — intentional, but a session-scoped variant might be useful for some diagnostics.
- `kill_query` casts `process_id` via `int()` BEFORE string interpolation — this is the SQL-injection guard. Do not refactor to bypass this cast.
- `replication_status` returning `None` is ambiguous: it might mean "I am not a replica" OR "I lack privilege". The LLM caller can't easily distinguish. [needs review — possibly return `{"is_replica": False}` for the empty case]
