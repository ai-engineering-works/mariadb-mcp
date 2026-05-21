# Query execution operations (reverse-engineered)

**Ticket:** none
**Status:** draft-reverse-engineered
**Scope:** backend-only
**Created:** 2026-05-21
**Reverse-engineered from:**
  - `src/mariadb_mcp/operations/query.py`
  - `tests/test_query.py`

## Intent

The `query` operations module is the only place where arbitrary user-supplied SQL is forwarded to the database. `execute_sql` funnels every statement through the safety classifier+enforcer, then dispatches to a read path (rows + truncation metadata) or a write/DDL path (rowcount + lastrowid). `explain_query`, `explain_analyze_query`, and `profile_query` are convenience tools that wrap a query plan inspection workflow with a read-only constraint.

## Acceptance criteria

### `execute_sql(pool, cfg, sql, *, params=None, confirm=None, allow_unbounded=False)`

- [x] Every call passes through `safety.classify` then `safety.enforce(info, mode=cfg.mode, …)` — exceptions propagate as `MCPError`
- [x] `READ` statements execute via `pool.connection()`, fetchall, then `truncate_rows` with `cfg.max_rows` / `cfg.max_bytes`
- [x] Read result shape: `{"type": "read", "columns": [...], "rows": [...], "truncated": bool, "truncation_reason": "rows"|"bytes"|None, "original_count": int}`
- [x] Column list comes from `cursor.description` (positional `[d[0] for d in cur.description]`); empty list if `description` is `None`
- [x] WRITE/DDL result shape: `{"type": "write"|"ddl", "rowcount": int, "lastrowid": int | None}`
- [x] `params` (positional sequence of `%s` placeholder values) is forwarded to the driver verbatim
- [x] `confirm` and `allow_unbounded` are forwarded to `safety.enforce` (i.e. only used to gate, never injected into SQL)
- [x] Read-only mode rejects writes with `MCPError(MODE_FORBIDDEN)`
- [x] Multi-statement input raises `MCPError(MULTI_STATEMENT)`
- [x] Unbounded `DELETE`/`UPDATE` raises `MCPError(UNBOUNDED_WRITE)` unless `allow_unbounded=True`
- [x] Row/byte truncation respects `cfg.max_rows` (test pins behaviour at `max_rows=2`)

### `explain_query(pool, cfg, sql) -> {"plan": ...}`

- [x] Classifies the SQL; raises `MCPError(INVALID_ARG)` if not `READ`
- [x] Issues `EXPLAIN FORMAT=JSON <normalised SQL>`
- [x] Returns `{"plan": <first row>}` or `{"plan": None}` if no rows

### `explain_analyze_query(pool, cfg, sql) -> {"plan": ...}`

- [x] Same READ-only gate as `explain_query`
- [x] Issues `ANALYZE FORMAT=JSON <normalised SQL>` — this **executes** the query
- [x] Returns `{"plan": <first row>}` or `{"plan": None}`

### `profile_query(pool, cfg, sql) -> {"steps": [...]}`

- [x] Same READ-only gate
- [x] Uses a single sticky connection: `SET profiling = 1` → execute → `SHOW PROFILE` → `SET profiling = 0`
- [x] Returns `{"steps": <rows from SHOW PROFILE>}`

## Contract surface

```python
def execute_sql(
    pool: Pool, cfg: Config, sql: str, *,
    params: Sequence[Any] | None = None,
    confirm: str | None = None,
    allow_unbounded: bool = False,
) -> dict: ...

def explain_query(pool: Pool, cfg: Config, sql: str) -> dict: ...
def explain_analyze_query(pool: Pool, cfg: Config, sql: str) -> dict: ...
def profile_query(pool: Pool, cfg: Config, sql: str) -> dict: ...
```

## Non-goals

- Streaming/cursor-based result delivery — all rows are buffered before truncation.
- Per-query timeout override (uses `cfg.query_timeout_sec` via the driver socket).
- Plan caching or auto-rewriting of expensive queries.
- Multi-statement scripts (intentionally rejected — use `begin_transaction`/`commit` for grouping).

## Files likely to change

- `src/mariadb_mcp/operations/query.py`
- `tests/test_query.py`
- `src/mariadb_mcp/server.py` (only if argument shape changes)

## Tests required

- Any change to result envelope keys → assert against the exact dict shape
- Any change to safety integration → keep the four "blocks XYZ" tests (`MODE_FORBIDDEN`, `MULTI_STATEMENT`, `UNBOUNDED_WRITE`, `CONFIRM_REQUIRED` for DDL)
- Truncation behaviour is currently tested with `max_rows=2` only — consider adding a `max_bytes` boundary test

## Open questions

- `explain_analyze_query` executes the query — should it require `allow_destructive_explain=True` for very large SELECTs? Currently no extra gate. [needs review]
- `profile_query` uses one connection for SET-execute-SHOW. If the pool routes those across connections, `SHOW PROFILE` would return nothing. Current code's use of one `with pool.connection() …` ensures stickiness — verify any pool refactor preserves this. [needs review]
- Should `execute_sql` reject `params` for DDL? Currently allowed but typically meaningless. [needs review]

## Notes

- The wrapper at `server.py::execute_sql` accepts `params: list[Any] | None` (JSON-friendly) and forwards as-is. `pymysql` accepts any `Sequence`.
- Read result `columns` preserves column order even for `SELECT *`; the LLM relies on this to align with `rows` dict keys when displaying.
- `info.normalized_sql` (comment-stripped, trimmed) is what hits the cursor — not the raw input. This is the single source of truth for "what we sent".
