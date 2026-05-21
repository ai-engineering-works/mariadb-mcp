# Connection pool & execute helpers (reverse-engineered)

**Ticket:** none
**Status:** draft-reverse-engineered
**Scope:** backend-only
**Created:** 2026-05-21
**Reverse-engineered from:**
  - `src/mariadb_mcp/db.py`
  - `tests/test_db.py` (integration tests against a real MariaDB)
  - `tests/conftest.py` (mcp_config fixture)

## Intent

A small bounded connection pool sits between the MCP server and the database. It hands out PyMySQL connections via a context manager, with optional transaction scope, and translates every PyMySQL exception into an `MCPError(DB_ERROR, …)` carrying the SQL state. The pool's behaviour is deliberately simple: bounded, LIFO-ordered, and serialises transactions globally (one transaction at a time across the entire pool).

## Acceptance criteria

### Pool lifecycle

- [x] `Pool(cfg)` configures connection kwargs from `Config` (host/port/user/password/charset/database) and sets `autocommit=True`, `cursorclass=DictCursor`
- [x] Read and write timeouts are taken from `cfg.query_timeout_sec`
- [x] Connect timeout is hard-coded to `10s`
- [x] SSL kwargs are only set when `cfg.db_ssl=True`; `check_hostname` mirrors `cfg.db_ssl_verify_cert`
- [x] Pool is bounded by `cfg.max_pool_size`; concurrent queries beyond the cap queue rather than error (subject to `DEFAULT_ACQUIRE_TIMEOUT=30s`)
- [x] Acquire timeout raises `MCPError(POOL_TIMEOUT)`
- [x] `pool.close()` drains queued connections; subsequent releases close their connection rather than queue it
- [x] On release, a dead connection (ping fails) is closed and the counter decremented so a fresh one can be created next acquire

### Cursor helpers

- [x] `fetch_all(pool, sql, params=None) -> list[dict]` returns all rows as dicts (DictCursor)
- [x] `fetch_one(pool, sql, params=None) -> dict | None` returns one row or `None`
- [x] `execute(pool, sql, params=None) -> ExecuteResult(rowcount, lastrowid)` for non-select statements
- [x] `params` is positional-parameterised (`%s` placeholders); the driver handles quoting
- [x] PyMySQL `MySQLError` is translated to `MCPError(DB_ERROR, "{msg} (MySQL error {code})", sql_state=<from e.sqlstate>)`

### Transactions

- [x] `with pool.transaction() as tx:` acquires a connection, sets `autocommit=False`, yields a `TxCursor`
- [x] Successful exit calls `commit()`; exception triggers `rollback()` before re-raising
- [x] Connection is returned to `autocommit=True` and released regardless of outcome
- [x] Only one transaction may be in flight across the entire pool (global `_tx_lock`); starting a second raises `MCPError(TRANSACTION_ALREADY_OPEN)`
- [x] `TxCursor.execute(sql, params)` returns `ExecuteResult`; `TxCursor.fetch_all()` returns the last cursor's rows

## Contract surface

```python
@dataclass
class ExecuteResult:
    rowcount: int
    lastrowid: int | None

class Pool:
    def __init__(self, cfg: Config): ...
    def connection(self) -> ContextManager[Connection]: ...
    def transaction(self) -> ContextManager["TxCursor"]: ...
    def close(self) -> None: ...

class TxCursor:
    def execute(self, sql: str, params: Sequence | None = None) -> ExecuteResult: ...
    def fetch_all(self) -> list[dict]: ...

def fetch_all(pool: Pool, sql: str, params=None) -> list[dict]: ...
def fetch_one(pool: Pool, sql: str, params=None) -> dict | None: ...
def execute(pool: Pool, sql: str, params=None) -> ExecuteResult: ...

DEFAULT_ACQUIRE_TIMEOUT = 30.0  # seconds
```

### Queue semantics

- The pool is a `queue.LifoQueue` — most-recently-released connection is reused next. This keeps a smaller working set warm under low load.
- Pool growth is lazy: connections are created on demand up to `max_pool_size`.

## Non-goals

- Async connection pool (sync only — PyMySQL is sync).
- Cross-process pool sharing (per-process only).
- Automatic retry on transient errors (e.g. deadlock retries).
- Query plan caching or prepared-statement reuse.
- Per-connection isolation level configuration (uses MariaDB default).

## Files likely to change

- `src/mariadb_mcp/db.py`
- `tests/test_db.py`
- `tests/conftest.py` (if fixture shape changes)

## Tests required

Existing integration tests (`tests/test_db.py`) cover the happy path with a real MariaDB. Any change to:
- pool sizing → add a concurrency test pinning the exact behaviour at the boundary
- transaction semantics → add commit/rollback assertions
- error mapping → add a test asserting both `ErrorCode.DB_ERROR` and that `sql_state` is populated

[needs review — there is no unit test for the `POOL_TIMEOUT` path; the bounded-queue test only verifies that within-timeout queueing works. Consider a test that intentionally exhausts the pool.]

[needs review — there is no test covering the `TRANSACTION_ALREADY_OPEN` path or the `pool.close()` behaviour with in-flight checkouts.]

## Open questions

- Should the pool offer a `bypass=True` mode for connections that should not be returned to the pool (e.g. long-running session)? Currently no. [needs review]
- Should the global `_tx_lock` be per-connection instead? Current design serialises all writes through one connection inside transactions. Acceptable for an LLM-driven tool but limits throughput. [needs review]
- Should connect_timeout be configurable instead of hard-coded `10s`? [needs review]

## Notes

- All cursor helpers go through `pool.connection()` — i.e. they each acquire+release per call. For batches, prefer the transaction context manager.
- The MariaDB driver's `pymysql.cursors.DictCursor` returns column names verbatim; ensure SELECT lists use stable aliases when the consumer parses by key.
- The DB user's GRANTs remain the absolute backstop. The pool is privilege-blind.
