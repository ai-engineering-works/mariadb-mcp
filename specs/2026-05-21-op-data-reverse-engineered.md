# Data exploration operations (reverse-engineered)

**Ticket:** none
**Status:** draft-reverse-engineered
**Scope:** backend-only
**Created:** 2026-05-21
**Reverse-engineered from:**
  - `src/mariadb_mcp/operations/data.py`
  - `tests/test_data.py`

## Intent

Read-only helpers to inspect *contents* of a table without writing raw SQL: sampling rows, counting (exact or estimated), per-column statistics, top-K frequency, duplicate detection. All identifiers go through `_safe_ident`; row caps are applied via `formatting.truncate_rows`. The `where` clause is intentionally raw SQL — the LLM may supply it — gated only by the DB user's GRANTs and the read-only mode tier.

## Acceptance criteria

### `sample_rows(pool, database, table, *, limit=10, where=None, max_rows, max_bytes) -> dict`

- [x] `limit < 1` raises `MCPError(INVALID_ARG)`
- [x] `limit > max_rows` is silently clamped to `max_rows`
- [x] Issues `SELECT * FROM <db>.<table> [WHERE <raw>] LIMIT <int>`
- [x] `where` is concatenated as raw SQL (not parameterised) — caller responsibility / mode gate is the boundary
- [x] Returns `{"rows", "truncated", "truncation_reason", "original_count"}` from `truncate_rows`

### `count_rows(pool, database, table, *, where=None, estimate=False) -> dict`

- [x] When `estimate=True` AND `where is None`, returns `information_schema.TABLES.TABLE_ROWS` (a fast estimate), with `exact=False`
- [x] Otherwise, issues `SELECT COUNT(*)` with optional raw `WHERE`, with `exact=True`
- [x] `count` is always an `int`

### `column_stats(pool, database, table, column) -> dict`

- [x] Returns `{"column", "min", "max", "avg", "total", "null_count", "distinct_count"}`
- [x] `avg` uses `AVG(col+0)` — non-numeric values coerce to 0 (lossy but won't error); `None` if all-null
- [x] `total`, `null_count`, `distinct_count` are coerced to `int`

### `top_values(pool, database, table, column, *, k=10) -> list[dict]`

- [x] Returns up to K rows of `{"value", "count"}`, ordered by `count DESC`
- [x] `NULL`s are excluded (`WHERE col IS NOT NULL`)

### `find_duplicates(pool, database, table, columns, *, limit=100) -> list[dict]`

- [x] Empty `columns` raises `MCPError(INVALID_ARG)`
- [x] Returns `{col1, col2, …, "dup_count"}` for each (col combo) appearing more than once
- [x] Ordered by `dup_count DESC`, limited to `limit`

### Identifier safety

- [x] Same `_safe_ident` as in `schema.py` — rejects backticks/null bytes, requires non-empty string

## Contract surface

```python
def sample_rows(
    pool: Pool, database: str, table: str, *,
    limit: int = 10, where: str | None = None,
    max_rows: int = 500, max_bytes: int = 1_048_576,
) -> dict: ...

def count_rows(
    pool: Pool, database: str, table: str, *,
    where: str | None = None, estimate: bool = False,
) -> dict: ...

def column_stats(pool: Pool, database: str, table: str, column: str) -> dict: ...
def top_values(pool: Pool, database: str, table: str, column: str, *, k: int = 10) -> list[dict]: ...
def find_duplicates(
    pool: Pool, database: str, table: str, columns: list[str], *, limit: int = 100,
) -> list[dict]: ...
```

### `where` clause is raw SQL — by design

- The LLM (or human) supplies the predicate. The server does not validate or parse it beyond letting the DB error out on syntax.
- This is acceptable because the operations are read-only and the DB user's GRANTs cap reach.
- If `where` contained a writeable subquery (`UPDATE …` in a CTE), the DB user's GRANTs would still reject the write.

## Non-goals

- Histogram/percentile statistics (would require multiple passes or window functions).
- Approximate distinct counts (HLL etc.) — `COUNT(DISTINCT …)` is exact.
- Cross-table operations (`find_duplicates` is single-table).
- Parameterising `where` — keep raw to allow expressive predicates from the LLM.

## Files likely to change

- `src/mariadb_mcp/operations/data.py`
- `tests/test_data.py`
- `src/mariadb_mcp/server.py` (argument shape)

## Tests required

- New stat → add a `test_column_stats_*` assertion pinning the new dict key
- New duplicate detection variation → assert the new shape; current test pins `dup_count >= 2` semantics
- Identifier safety must keep `test_safe_ident_rejects_backtick`

## Open questions

- (Resolved 2026-05-21) `_safe_ident` is now imported from `mariadb_mcp.idents`; no duplication across operations modules.
- `AVG(col+0)` silently treats text as 0. Should we detect non-numeric columns and return `null` for `avg` instead? Current behaviour is "lossy but won't error". [needs review]
- `sample_rows` clamps `limit` silently. Should the response surface a `limit_clamped: true` flag so the LLM knows? [needs review]
- Should `top_values` include `NULL` as a category (currently excluded)? [needs review]

## Notes

- `where` accepting raw SQL is a deliberate API choice — the alternative (forcing parameterised predicates only) makes the tool much less useful for ad-hoc exploration.
- `count_rows(estimate=True, where=...)` *currently silently degrades to an exact count* because the `estimate` path is only taken when `where is None`. The argument is intentional: information_schema's row estimate is for the whole table.
- `find_duplicates` returns the duplicate-key rows themselves, not the row IDs. For row-ID listing, the LLM would need to follow up with `sample_rows` using the matching `where`.
