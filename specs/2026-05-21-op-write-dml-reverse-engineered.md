# DML writes & transaction control (reverse-engineered)

**Ticket:** none
**Status:** draft-reverse-engineered
**Scope:** backend-only
**Created:** 2026-05-21
**Reverse-engineered from:**
  - `src/mariadb_mcp/operations/write_dml.py`
  - `tests/test_write_dml.py`

## Intent

Typed DML helpers (`insert_row`, `update_rows`, `delete_rows`) take dict-shaped values/where for parameterised statement construction without exposing raw SQL to the LLM. When a transaction is active (started via `begin_transaction`), they execute on the pinned connection and become part of the transaction. Without an active transaction they execute on a fresh auto-committed pool connection. Transactions are scoped process-wide (one at a time). Unbounded `UPDATE`/`DELETE` (empty `where`) is rejected by default.

## Acceptance criteria

### `insert_row(pool, database, table, values: dict)`

- [x] Empty `values` raises `MCPError(INVALID_ARG)`
- [x] Issues `INSERT INTO <db>.<table> (col1, col2, …) VALUES (%s, %s, …)` with positional params
- [x] Column names go through `_safe_ident` (reject backticks/null bytes)
- [x] Returns `{"rowcount": int, "lastrowid": int | None}`

### `update_rows(pool, database, table, *, values, where, allow_unbounded=False)`

- [x] Empty `values` raises `MCPError(INVALID_ARG)`
- [x] Empty `where` raises `MCPError(UNBOUNDED_WRITE)` unless `allow_unbounded=True`
- [x] `_build_where(where)` translates each `k=v` to `` `k` = %s `` (positional), or `` `k` IS NULL `` when `v is None`
- [x] All `where` clauses are joined with `AND`
- [x] Returns `{"rowcount": int}` (no `lastrowid` for UPDATE)

### `delete_rows(pool, database, table, *, where, allow_unbounded=False)`

- [x] Empty `where` raises `MCPError(UNBOUNDED_WRITE)` unless `allow_unbounded=True`
- [x] Returns `{"rowcount": int}`

### Transaction control (process-wide singleton)

- [x] `begin_transaction(pool) -> {"transaction_id": "<12-hex>"}` — generates a uuid4 prefix; pins a connection via `pool._acquire()`; sets `autocommit(False)`
- [x] Calling `begin_transaction` while one is active raises `MCPError(TRANSACTION_ALREADY_OPEN)`
- [x] `commit(pool) -> {"committed_transaction_id": "<id>"}` — commits, releases connection, clears global state
- [x] `rollback(pool) -> {"rolled_back_transaction_id": "<id>"}` — same as commit but rollback
- [x] `commit`/`rollback` without an open transaction raises `MCPError(NO_TRANSACTION)`
- [x] All transaction state is guarded by `_tx_state_lock`

## Contract surface

```python
def insert_row(pool: Pool, database: str, table: str,
               values: dict[str, Any]) -> dict: ...

def update_rows(pool: Pool, database: str, table: str, *,
                values: dict[str, Any], where: dict[str, Any],
                allow_unbounded: bool = False) -> dict: ...

def delete_rows(pool: Pool, database: str, table: str, *,
                where: dict[str, Any], allow_unbounded: bool = False) -> dict: ...

def begin_transaction(pool: Pool) -> dict: ...
def commit(pool: Pool) -> dict: ...
def rollback(pool: Pool) -> dict: ...
```

### `where` dict semantics

- `{"id": 5}` → `` `id` = %s `` with param `5`
- `{"id": None}` → `` `id` IS NULL ``
- `{"a": 1, "b": 2}` → `` `a` = %s AND `b` = %s ``
- All comparisons are equality; no operators (`>`, `LIKE`, etc.). Use `execute_sql` for richer predicates.

### Transactional scope

- `begin_transaction` pins a connection in module-global state and sets `autocommit=False`.
- `insert_row` / `update_rows` / `delete_rows` route through the `_dml_cursor` context manager, which uses the pinned connection (under `_tx_state_lock`) when a transaction is active. The DML statement becomes part of the transaction.
- `query.execute_sql` does NOT currently enrol in the active transaction; it always acquires a fresh connection from the pool. [needs review — for full transaction support, `execute_sql` should also route through `_dml_cursor` (or an equivalent), at which point all write paths converge on a single transactional mechanism]

## Non-goals

- Bulk insert (`insert_rows` plural) — single row at a time; loop on the caller.
- Upsert/`ON DUPLICATE KEY UPDATE` — use `execute_sql`.
- Multi-table joins in UPDATE/DELETE — `execute_sql` only.
- Savepoints / nested transactions.
- Cross-process transaction coordination.

## Files likely to change

- `src/mariadb_mcp/operations/write_dml.py`
- `tests/test_write_dml.py`
- `src/mariadb_mcp/db.py` (`pool._acquire` / `_release` are used as private API — keep stable)

## Tests required

- Adding a new where operator → assert exact SQL emitted (use a fake cursor / introspection if needed)
- Adding a new transaction state → assert error-code mapping; keep the singleton lifecycle tests
- Identifier safety: `test_safe_ident_rejects_backtick` must continue to pin the gate

## Open questions

- The module uses module-global state (`_tx_id`, `_tx_conn`) which means it's process-singleton. Multi-server-instance setups would not share this. Acceptable for stdio MCP, fragile for HTTP transport. [needs review]
- `Pool.transaction()` (in `db.py`) exposes a separate context-manager-based transaction API that's not used by anything in the codebase. Consider removing it now that the DML helpers enrol through the module-globals path. [needs review]
- `query.execute_sql` does not yet enrol in the active transaction. Should it? If yes, that path needs the same `_dml_cursor`-style routing. [needs review]
- Should `update_rows`/`delete_rows` support an `OR` semantic instead of `AND`? Currently only `AND`. [needs review]

## Notes

- The module reaches into `pool._acquire()` and `pool._release()` — those are technically private. If `Pool` changes its internals, this module breaks. Treat the private-call as a contract.
- `_build_where` parameterises values but not keys (keys go through `_safe_ident`). Keep that invariant — keys come from the LLM and are not user-controlled values.
- The DB user's GRANTs remain the absolute backstop. If `MCP_MODE=read_write` but the DB user lacks INSERT, the DB returns an error code that maps to `MCPError(DB_ERROR)`.
