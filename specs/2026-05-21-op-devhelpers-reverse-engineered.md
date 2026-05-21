# Developer helpers (reverse-engineered)

**Ticket:** none
**Status:** draft-reverse-engineered
**Scope:** backend-only
**Created:** 2026-05-21
**Reverse-engineered from:**
  - `src/mariadb_mcp/operations/devhelpers.py`
  - `tests/test_devhelpers.py`

## Intent

Convenience tools for development workflows: dry-run SQL validation via `EXPLAIN`, side-by-side table-schema diffs, plausible fake-data generation for empty tables, and one-shot table reset (TRUNCATE + reseed). These compose the lower-level operations modules; they exist as registered tools so the LLM can perform these tasks in one call rather than orchestrating several.

## Acceptance criteria

### `validate_sql(pool, sql) -> {"valid": bool, "error": str | None}`

- [x] Runs `EXPLAIN <sql>` against the server. Any `MCPError` from the driver is caught and returned as `{"valid": False, "error": str(e)}`
- [x] Success returns `{"valid": True, "error": None}`
- [x] Does NOT execute the query body (EXPLAIN-only)

### `compare_table_schemas(pool, db_a, table_a, db_b, table_b) -> {"identical", "diff"}`

- [x] Fetches both `SHOW CREATE TABLE` DDLs via `schema.get_table_schema`
- [x] Normalises by replacing the leading `CREATE TABLE \`db\`.\`name\`` (or `CREATE TABLE \`name\``) with `CREATE TABLE T` so the body alone is compared
- [x] When normalised forms match → `{"identical": True, "diff": ""}`
- [x] When they differ → `{"identical": False, "diff": <unified_diff text>}` with `fromfile`/`tofile` labelling the source

### `generate_test_data(pool, database, table, *, count=100, overrides=None) -> {"inserted", "table"}`

- [x] `count < 1` → `MCPError(INVALID_ARG)`
- [x] Calls `describe_table` to discover columns; skips any column whose `EXTRA` contains `auto_increment` (case-insensitive)
- [x] For each row index `i`, generates one value per remaining column via `_fake_value(type, i)`
- [x] `overrides[col]` pins that column to a constant value across all rows
- [x] Inserts rows by calling `write_dml.insert_row` per row (one row per round-trip)
- [x] Returns `{"inserted": <count>, "table": table}`

### `_fake_value(col_type, idx)` (private)

- [x] Type table (lower-cased, before any `(`):
  - `int`/`bigint` → `idx + 1`
  - `smallint` → `(idx + 1) % 32000`
  - `tinyint` → `(idx + 1) % 127`
  - `decimal`/`float`/`double` → `float(idx) + 0.5`
  - `date` → `"2026-01-01"`
  - `datetime`/`timestamp` → `"2026-01-01 00:00:00"`
  - `time` → `"00:00:00"`
- [x] If `char` or `text` in lowercased type → random 8-lowercase + `str(idx)`
- [x] If `json` in type → `'{"i": <idx>}'`
- [x] If `blob` or `binary` in type → `b"x" * 8`
- [x] Otherwise → `f"v{idx}"`

### `reset_table(pool, database, table, *, confirm, seed_count=0) -> {"truncated": True, "reseeded": int, "table": str}`

- [x] `confirm` must equal `table`, else `CONFIRM_REQUIRED` or `CONFIRM_MISMATCH`
- [x] Issues `TRUNCATE TABLE <db>.<table>`
- [x] When `seed_count > 0`, calls `generate_test_data(pool, database, table, count=seed_count)` and reports the result in `reseeded`

## Contract surface

```python
def validate_sql(pool: Pool, sql: str) -> dict: ...

def compare_table_schemas(
    pool: Pool, db_a: str, table_a: str, db_b: str, table_b: str,
) -> dict: ...

def generate_test_data(
    pool: Pool, database: str, table: str, *,
    count: int = 100,
    overrides: dict[str, Any] | None = None,
) -> dict: ...

def reset_table(
    pool: Pool, database: str, table: str, *,
    confirm: str | None,
    seed_count: int = 0,
) -> dict: ...
```

### Tier requirements (from `server.py`)

- `validate_sql`, `compare_table_schemas` → read_only (always registered)
- `generate_test_data` → read_write
- `reset_table` → admin

## Non-goals

- Realistic faker-style data (names, addresses, etc.) — the data is deliberately mechanical, not realistic.
- Locale-aware test data.
- Bulk-insert optimisation (currently N round trips for N rows). [needs review — consider `INSERT INTO … VALUES (…), (…), …` batching if `count` is large]
- Cross-DB diffing of non-table objects (views, triggers).

## Files likely to change

- `src/mariadb_mcp/operations/devhelpers.py`
- `tests/test_devhelpers.py`
- `src/mariadb_mcp/operations/schema.py`, `write_dml.py` (these are dependencies — breaking their signatures breaks this module)

## Tests required

- New type → add a `_fake_value` test pinning the generator output
- New override semantics → keep `test_generate_test_data_with_overrides`
- Confirm gating: `test_reset_table_confirm_required` is the canary

## Open questions

- `_normalize_ddl` only strips the leading `CREATE TABLE …` clause. If two tables differ only in `ENGINE=` or `AUTO_INCREMENT=` suffixes, they show as different. Should those be normalised too? [needs review]
- `_fake_value` does not respect column length constraints (e.g. `VARCHAR(3)` gets an 8-char + index string, which fails). Currently the DB error surfaces as `MCPError(DB_ERROR)`. [needs review — defensible "let DB reject", or should we truncate?]
- `generate_test_data` skips `auto_increment` columns by substring match on `EXTRA`. The MariaDB EXTRA value is `auto_increment` (lowercase) — case is normalised before matching, but if MariaDB ever changes the spelling, this breaks. [needs review]
- Decimal/timestamp values are `float` and `str` respectively; the DB accepts these via PyMySQL but the types are loose. [needs review]

## Notes

- `validate_sql` swallows the `MCPError` and returns it as a `valid: False` result instead of re-raising — this is the intended behaviour (validation is a "tell me if this works" tool, not a strict check).
- `_safe_ident` and `_require_confirm` are imported from `mariadb_mcp.idents` (resolved 2026-05-21).
- `reset_table` is **admin-only** but does not require `MCP_MODE=admin` to execute the TRUNCATE itself (TRUNCATE is DDL). The tool's registration gate is the only enforcement.
