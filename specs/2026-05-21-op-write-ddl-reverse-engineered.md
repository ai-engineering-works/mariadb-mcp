# DDL operations (reverse-engineered)

**Ticket:** none
**Status:** draft-reverse-engineered
**Scope:** backend-only
**Created:** 2026-05-21
**Reverse-engineered from:**
  - `src/mariadb_mcp/operations/write_ddl.py`
  - `tests/test_write_ddl.py`

## Intent

Typed DDL helpers that build `CREATE TABLE`/`ALTER TABLE`/etc. from dict specs, avoiding raw SQL from the LLM. Destructive operations (`drop_database`, `drop_table`, `truncate_table`) take a `confirm` argument that must equal the target name. Column `type` strings are defensively scanned for SQL-injection-flavoured characters (`;`, `--`, `/*`, `\n`, `\r`, `\x00`) because column type strings cannot be parameterised.

## Acceptance criteria

### Helpers

- [x] `_safe_ident(name)` — same backtick-quote / reject-backtick-or-null behaviour as elsewhere
- [x] `_require_confirm(name, confirm, kind)` — `None` → `CONFIRM_REQUIRED`; mismatch → `CONFIRM_MISMATCH` (case-sensitive)
- [x] `_column_def(c)`:
  - requires `name` and `type` keys → else `INVALID_ARG`
  - `type` must be non-empty `str` → else `INVALID_ARG`
  - `type` containing any of `;`, `--`, `/*`, `\x00`, `\n`, `\r` raises `INVALID_ARG`
  - appends `NOT NULL` when `c.get("nullable") is False`
  - appends `DEFAULT <repr(value)>` when `default is not None`
  - appends `AUTO_INCREMENT` when truthy
  - appends `COMMENT <repr>` when truthy

### `create_database(pool, database)`

- [x] Issues `CREATE DATABASE IF NOT EXISTS <db>` — idempotent
- [x] Returns `{"created_database": database}`

### `drop_database(pool, database, *, confirm)`

- [x] Confirm required and must match `database`
- [x] Issues `DROP DATABASE <db>` (no `IF EXISTS`)
- [x] Returns `{"dropped_database": database}`

### `create_table(pool, database, table, *, columns, primary_key=None, indexes=None)`

- [x] Empty `columns` → `INVALID_ARG`
- [x] Each column built via `_column_def`
- [x] `primary_key=["a", "b"]` appends `PRIMARY KEY (\`a\`, \`b\`)`
- [x] `indexes` entries require both `name` and `columns` keys; empty `columns` rejected
- [x] `index.unique=True` produces `UNIQUE KEY`
- [x] Returns `{"created_table": table, "database": database}`

### `alter_table(pool, database, table, *, add=None, modify=None, drop=None)`

- [x] At least one of `add`/`modify`/`drop` must be present → else `INVALID_ARG`
- [x] `add` items go through `_column_def`, prefixed `ADD COLUMN`
- [x] `modify` items go through `_column_def`, prefixed `MODIFY COLUMN`
- [x] `drop` items are plain column names through `_safe_ident`, prefixed `DROP COLUMN`
- [x] All actions joined with `, ` in one `ALTER TABLE` statement
- [x] Returns `{"altered_table": table, "actions": [<the action strings>]}`

### `drop_table(pool, database, table, *, confirm)`

- [x] Confirm required and must match `table`
- [x] Issues `DROP TABLE <db>.<table>` (no `IF EXISTS`)
- [x] Returns `{"dropped_table": table, "database": database}`

### `truncate_table(pool, database, table, *, confirm)`

- [x] Confirm required and must match `table`
- [x] Returns `{"truncated_table": table, "database": database}`

### `create_index(pool, database, table, *, name, columns, unique=False)`

- [x] Empty `columns` → `INVALID_ARG`
- [x] `unique=True` → `CREATE UNIQUE INDEX …`
- [x] Returns `{"created_index": name, "table": table}`

### `drop_index(pool, database, table, *, name)`

- [x] Returns `{"dropped_index": name, "table": table}`

### `rename_table(pool, database, old_name, new_name)`

- [x] Issues `RENAME TABLE <db>.<old> TO <db>.<new>` — single-database rename only
- [x] Returns `{"renamed_from": old_name, "renamed_to": new_name}`

## Contract surface

```python
def create_database(pool: Pool, database: str) -> dict: ...
def drop_database(pool: Pool, database: str, *, confirm: str | None) -> dict: ...

def create_table(pool: Pool, database: str, table: str, *,
                 columns: list[dict],
                 primary_key: list[str] | None = None,
                 indexes: list[dict] | None = None) -> dict: ...

def alter_table(pool: Pool, database: str, table: str, *,
                add: list[dict] | None = None,
                modify: list[dict] | None = None,
                drop: list[str] | None = None) -> dict: ...

def drop_table(pool: Pool, database: str, table: str, *, confirm: str | None) -> dict: ...
def truncate_table(pool: Pool, database: str, table: str, *, confirm: str | None) -> dict: ...

def create_index(pool: Pool, database: str, table: str, *,
                 name: str, columns: list[str], unique: bool = False) -> dict: ...
def drop_index(pool: Pool, database: str, table: str, *, name: str) -> dict: ...
def rename_table(pool: Pool, database: str, old_name: str, new_name: str) -> dict: ...
```

### Column / index dict shapes

```python
column = {
    "name": str,           # required
    "type": str,           # required, non-empty, no ; -- /* \n \r \x00
    "nullable": bool,      # default True (i.e., NULL allowed)
    "default": Any,        # repr()-interpolated; numbers and strings both work
    "auto_increment": bool,
    "comment": str,
}

index = {
    "name": str,           # required
    "columns": list[str],  # required, non-empty
    "unique": bool,        # default False
}
```

### Defensive scan in `_column_def`

- The `forbidden` set `(";", "--", "/*", "\x00", "\n", "\r")` is a best-effort filter for the `type` string only.
- This is **defensive**, not security-critical: the DB user's GRANTs remain the absolute backstop, and admin mode is required to register these tools at all.
- It will reject some legitimate column types containing newlines (rare). [needs review — verify no legitimate MariaDB type definition relies on these characters]

## Non-goals

- Generated columns syntax (`AS (expr) STORED` / `VIRTUAL`).
- Partitioning syntax.
- Cross-database rename (MariaDB supports it; our `rename_table` does not).
- `DROP INDEX` confirm gate (intentionally not gated — index drops are recoverable).
- `IF EXISTS` clauses (drops are explicit failures if the target doesn't exist).

## Files likely to change

- `src/mariadb_mcp/operations/write_ddl.py`
- `tests/test_write_ddl.py`
- `src/mariadb_mcp/server.py` (registration arguments)

## Tests required

- Adding a new column attribute → assert the emitted DDL fragment
- Adding a new forbidden character → add a test asserting `INVALID_ARG`
- Confirm-gating: keep CONFIRM_REQUIRED and CONFIRM_MISMATCH tests for any new destructive op

## Open questions

- Should `drop_database` use `IF EXISTS` to be idempotent like `create_database`? Currently no — explicit failure when DB is already gone. [needs review]
- The `default` interpolation via `repr()` works for strings and numbers but would mis-render special MariaDB defaults like `CURRENT_TIMESTAMP`. Currently caller would have to special-case. [needs review]
- Should cross-database `RENAME TABLE` be supported (MariaDB allows it)? Current signature couples old_name and new_name to a single database. [needs review]
- The `forbidden` characters list excludes the SQL function `;` separator from MariaDB type aliases (e.g. fictional `ENUM('a;b')`). Test pins that semicolons in `type` are rejected — would any legitimate type ever contain one? [needs review]
- (Resolved 2026-05-21) `_safe_ident` and `_require_confirm` now come from `mariadb_mcp.idents`. `_column_def` is still local to this module (it has DDL-specific rules), which is intentional.

## Notes

- Every operation in this module requires `MCP_MODE=admin` per the server-side gate in `server.py` (not enforced here).
- `create_table` builds the DDL in a single string — no multi-statement risk because the safety classifier doesn't see it; admin mode is the trust boundary.
- `alter_table` does not support `RENAME COLUMN` — that would be a fourth action key. Currently you'd need `execute_sql` for that.
