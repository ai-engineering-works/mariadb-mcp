# Schema inspection operations (reverse-engineered)

**Ticket:** none
**Status:** draft-reverse-engineered
**Scope:** backend-only
**Created:** 2026-05-21
**Reverse-engineered from:**
  - `src/mariadb_mcp/operations/schema.py`
  - `tests/test_schema.py`

## Intent

Read-only inspection of the MariaDB schema (databases, tables, columns, indexes, foreign keys, views, routines, triggers, events, table size). All functions are parameterised against `information_schema` where possible, with `SHOW CREATE …` used for objects whose definition information_schema doesn't expose. Identifiers passed into `SHOW CREATE …` are gated by `_safe_ident` (reject backticks/null bytes) because they cannot be parameterised.

## Acceptance criteria

### Identifier safety helper `_safe_ident(name)`

- [x] Rejects non-str / empty input with `MCPError(INVALID_ARG)`
- [x] Rejects strings containing a backtick or null byte with `MCPError(INVALID_ARG)`
- [x] Returns the input wrapped in backticks (`` `name` ``)

### Read-only inspectors

- [x] `list_databases(pool) -> [{"name": ...}]` — from `information_schema.SCHEMATA`, ordered by name
- [x] `list_tables(pool, database) -> [{"name", "type", "estimated_rows"}]` — both base tables and views are returned (test asserts a view shows up); `estimated_rows` is `IFNULL(TABLE_ROWS, 0)`
- [x] `describe_table(pool, database, table) -> [{"name", "type", "nullable", "key", "default", "extra", "comment"}]` — ordered by `ORDINAL_POSITION`
- [x] `get_table_schema(pool, database, table) -> {"database", "table", "ddl"}` — `ddl` extracted from `SHOW CREATE TABLE` (column name varies, matched case-insensitively by prefix `create`)
- [x] `list_indexes(pool, database, table) -> [{"name", "column", "seq_in_index", "non_unique" (bool), "cardinality", "index_type"}]` — `PRIMARY` shows up under name `PRIMARY`
- [x] `list_foreign_keys(pool, database, table) -> [{"name", "column", "referenced_database", "referenced_table", "referenced_column"}]` — filtered to rows where `REFERENCED_TABLE_NAME IS NOT NULL`
- [x] `list_views(pool, database)`, `get_view_definition(pool, database, view) -> {"database", "view", "ddl"}`
- [x] `list_routines(pool, database) -> [{"name", "type", "returns"}]`
- [x] `get_routine_definition(pool, database, routine, routine_type)` — `routine_type` must upper-case to `PROCEDURE` or `FUNCTION`, else `MCPError(INVALID_ARG)`
- [x] `list_triggers`, `get_trigger_definition` — DDL key match also handles MariaDB's `SQL Original Statement` column header
- [x] `list_events(pool, database) -> [{"name", "definition", "status"}]`
- [x] `get_table_size(pool, database, table=None)`:
  - `table is not None` → single dict (or `{}` if not found)
  - `table is None` → list of all tables in the database, ordered by `total_bytes DESC`
  - Both shapes share keys: `table`, `data_bytes`, `index_bytes`, `total_bytes`, `estimated_rows` (all numeric, IFNULL to 0)

## Contract surface

```python
def list_databases(pool: Pool) -> list[dict]: ...
def list_tables(pool: Pool, database: str) -> list[dict]: ...
def describe_table(pool: Pool, database: str, table: str) -> list[dict]: ...
def get_table_schema(pool: Pool, database: str, table: str) -> dict: ...
def list_indexes(pool: Pool, database: str, table: str) -> list[dict]: ...
def list_foreign_keys(pool: Pool, database: str, table: str) -> list[dict]: ...
def list_views(pool: Pool, database: str) -> list[dict]: ...
def get_view_definition(pool: Pool, database: str, view: str) -> dict: ...
def list_routines(pool: Pool, database: str) -> list[dict]: ...
def get_routine_definition(pool: Pool, database: str, routine: str, routine_type: str) -> dict: ...
def list_triggers(pool: Pool, database: str) -> list[dict]: ...
def get_trigger_definition(pool: Pool, database: str, trigger: str) -> dict: ...
def list_events(pool: Pool, database: str) -> list[dict]: ...
def get_table_size(pool: Pool, database: str, table: str | None) -> dict | list[dict]: ...
```

### Identifier handling

- `database`/`table` arguments fed to `information_schema` queries are positional-parameterised (`%s`).
- `database`/`table` arguments fed to `SHOW CREATE …` queries (which cannot be parameterised) go through `_safe_ident`, which backtick-quotes and rejects embedded backticks/null bytes.
- This is the entire SQL-injection mitigation for schema operations. The DB user's GRANTs are still the absolute backstop.

## Non-goals

- Cross-database joins or aggregate views (each function operates on a single database scope).
- Cached schema (every call hits information_schema; cheap on most workloads).
- Generated columns / virtual columns separate treatment — they show up in `describe_table` like any other column.

## Files likely to change

- `src/mariadb_mcp/operations/schema.py`
- `tests/test_schema.py`
- `src/mariadb_mcp/server.py` (tool argument shape, if changed)

## Tests required

- Any change to result key names → assertion against exact keys in `test_describe_table` / `test_list_indexes` / `test_list_foreign_keys`
- Identifier safety: `test_safe_ident_rejects_backtick` and `test_safe_ident_rejects_empty` must continue to pin the gate
- `get_table_size`: assert both shape variants (single dict vs list)

## Open questions

- `list_tables` includes views (because `information_schema.TABLES` does). Should views be split off so the LLM doesn't conflate them? Currently no — but `list_views` exists for the dedicated view query. [needs review]
- `_safe_ident` allows dots (e.g. `db.table`). The function is sometimes called with a bare name and sometimes with a qualified one; the function does NOT split on dots. Verify call sites pass single segments. [needs review]
- Identifier length limit (MariaDB max 64 chars) is not validated client-side — relies on server to reject. [needs review]

## Notes

- `describe_table` exposes `nullable` as a string (`YES`/`NO`), matching `information_schema`. If you want a bool, convert at the caller.
- `list_indexes` returns one row per (index, column), not one row per index. Consumers must group by `name` if they want index-level data.
- `get_trigger_definition` handles two possible MariaDB column-name shapes for the DDL — keep the dual-prefix match if you refactor.
