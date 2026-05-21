# SQL safety classifier & mode/confirmation gate (reverse-engineered)

**Ticket:** none
**Status:** draft-reverse-engineered
**Scope:** backend-only
**Created:** 2026-05-21
**Reverse-engineered from:**
  - `src/mariadb_mcp/safety.py`
  - `src/mariadb_mcp/config.py` (Mode enum + `allows_*` properties)
  - `src/mariadb_mcp/errors.py` (ErrorCode enum + MCPError shape)
  - `tests/test_safety.py` (acceptance criteria derived from 30+ tests)
  - `README.md` — "Safety model" section, lines 171–192

## Intent

Every SQL statement entering the MariaDB MCP server is funnelled through a single classifier+enforcer before reaching the database. The classifier tags each statement as `read`, `write`, or `ddl` and surfaces metadata needed for downstream gating (unbounded writes, drop targets, etc.). The enforcer rejects statements that exceed the configured `MCP_MODE` tier or violate the per-statement safety rules (multi-statement input, missing `WHERE`, missing/incorrect `confirm` for destructive DDL). The combination is the first line of defence; the DB user's GRANTs remain the absolute backstop.

[needs review — intent paragraph reconstructed from code + README; original product motivation for the three-tier model is not separately documented]

## Acceptance criteria

### Classification (`classify(sql) -> StmtInfo`)

- [x] `SELECT`, `SHOW`, `DESCRIBE`/`DESC`, `EXPLAIN`, `USE`, `WITH` are classified as `READ`
- [x] `INSERT`, `UPDATE`, `DELETE`, `REPLACE` are classified as `WRITE`
- [x] `CREATE`, `ALTER`, `DROP`, `TRUNCATE`, `RENAME`, `GRANT`, `REVOKE` are classified as `DDL`
- [x] Leading SQL comments (`/* … */`, `-- …`) are stripped before classification
- [x] Empty input (or whitespace/comments only) raises `MCPError(INVALID_ARG, "sql is empty")`
- [x] Unknown leading keyword raises `MCPError(SAFETY_BLOCKED, "Unsupported SQL statement type: …")`
- [x] Multi-statement input (e.g. `SELECT 1; SELECT 2`) raises `MCPError(MULTI_STATEMENT)`
- [x] A single statement with an optional trailing `;` is accepted
- [x] `UPDATE` or `DELETE` without a `WHERE` token sets `unbounded_write=True`
- [x] `UPDATE` or `DELETE` with a `WHERE` token sets `unbounded_write=False`
- [x] `DROP TABLE …`, `DROP DATABASE …`, `TRUNCATE [TABLE] …` populate `target_name` with the bare object name (last segment after stripping backticks/quotes/db prefix)
- [x] Backtick-quoted hyphenated identifiers (e.g. `` `my-table` ``) round-trip into `target_name` as `my-table`
- [x] Multi-table `DROP TABLE t1, t2[, …]` raises `MCPError(SAFETY_BLOCKED)` because the confirm gate can only verify the first name
- [x] `StmtInfo` is a frozen dataclass — mutation raises `FrozenInstanceError`

### Enforcement (`enforce(info, *, mode, confirm=None, allow_unbounded=False)`)

- [x] `READ` statements pass under any mode (including `read_only`)
- [x] `WRITE` statements pass under `read_write` or `admin`; under `read_only` they raise `MCPError(MODE_FORBIDDEN)` with a hint to set `MCP_MODE=read_write`
- [x] `DDL` statements pass under `admin` only; under `read_only` or `read_write` they raise `MCPError(MODE_FORBIDDEN)` with a hint to set `MCP_MODE=admin`
- [x] `UPDATE`/`DELETE` with `unbounded_write=True` raise `MCPError(UNBOUNDED_WRITE)` by default, even when the mode allows writes
- [x] `UPDATE`/`DELETE` with `unbounded_write=True` pass when `allow_unbounded=True` is explicitly passed
- [x] `DROP DATABASE`, `DROP TABLE`, `TRUNCATE` under `admin` mode require a `confirm` argument matching `target_name`
  - [x] Missing `confirm` raises `MCPError(CONFIRM_REQUIRED)`
  - [x] Non-matching `confirm` raises `MCPError(CONFIRM_MISMATCH)`
  - [x] `confirm` comparison is **case-sensitive** (`MyUsers` ≠ `myusers`)
- [x] DDL statements that are NOT `DROP DATABASE` / `DROP TABLE` / `TRUNCATE` (e.g. `DROP VIEW`, `ALTER TABLE`, `GRANT`) require `admin` mode but **not** `confirm`

### Error envelope

- [x] All gate failures raise `MCPError` carrying an `ErrorCode` from the set: `SAFETY_BLOCKED`, `MODE_FORBIDDEN`, `CONFIRM_REQUIRED`, `CONFIRM_MISMATCH`, `MULTI_STATEMENT`, `UNBOUNDED_WRITE`, `INVALID_ARG`
- [x] Mode-violation errors include a `hint` string telling the user how to raise the mode

## Contract surface

<!-- This is an internal Python module, not an HTTP API. The "contract surface"
     captured here is the public function signature and the shape of returned
     metadata, since every operation module imports these. -->

### Module: `mariadb_mcp.safety`

```python
from enum import Enum
from dataclasses import dataclass
from mariadb_mcp.config import Mode

class StmtClass(str, Enum):
    READ = "read"
    WRITE = "write"
    DDL = "ddl"

@dataclass(frozen=True)
class StmtInfo:
    first_keyword: str          # e.g. "SELECT", "DROP", "UPDATE" — uppercased
    cls: StmtClass
    unbounded_write: bool       # True iff UPDATE/DELETE without WHERE
    is_drop_database: bool
    is_drop_table: bool
    is_truncate: bool
    target_name: str | None     # bare object name for DROP/TRUNCATE, else None
    normalized_sql: str         # comments stripped, whitespace collapsed

def classify(sql: str) -> StmtInfo: ...

def enforce(
    info: StmtInfo,
    *,
    mode: Mode,
    confirm: str | None = None,
    allow_unbounded: bool = False,
) -> None: ...  # returns None on success, raises MCPError on rejection
```

### Mode tier semantics (from `mariadb_mcp.config.Mode`)

| Mode value      | `allows_read` | `allows_write` | `allows_ddl` |
|-----------------|---------------|----------------|--------------|
| `read_only`     | true          | false          | false        |
| `read_write`    | true          | true           | false        |
| `admin`         | true          | true           | true         |

### Keyword sets (authoritative — defined in `safety.py`)

- `READ_KEYWORDS`: `SELECT`, `SHOW`, `DESCRIBE`, `DESC`, `EXPLAIN`, `USE`, `WITH`
- `WRITE_KEYWORDS`: `INSERT`, `UPDATE`, `DELETE`, `REPLACE`
- `DDL_KEYWORDS`: `CREATE`, `ALTER`, `DROP`, `TRUNCATE`, `RENAME`, `GRANT`, `REVOKE`

### Known limitations (carried over from inline comments)

1. **String-literal-aware `WHERE` detection is not implemented.** A statement like `UPDATE t SET note='WHERE thing'` would be flagged as bounded because the regex matches `WHERE` inside the string literal. Mitigation: the DB user's GRANTs remain the absolute backstop. [needs review — accepted limitation per source comment lines 100–105; confirm this remains the chosen trade-off vs. switching to a full SQL parser]
2. **Confirm policy is intentionally narrow.** Only `DROP DATABASE`, `DROP TABLE`, and `TRUNCATE` require `confirm`. `DROP VIEW`, `DROP INDEX`, `DROP TRIGGER`, `RENAME`, `ALTER`, `GRANT`, etc. are admin-gated but not confirm-gated, on the rationale that they are recoverable. [needs review — source comment says "Adjust if your data classification differs"; confirm this default matches the project's data classification]

## Non-goals

- Parameterised query rewriting, parsing of statement bodies, or any AST-level analysis beyond first-keyword extraction.
- Detection of malicious payloads inside string literals or column values.
- Per-table or per-column access control. (That is the DB user's GRANTs' responsibility.)
- Async-aware enforcement. `classify` and `enforce` are synchronous.

## Files likely to change

- `src/mariadb_mcp/safety.py` — the module itself
- `tests/test_safety.py` — acceptance test suite
- `src/mariadb_mcp/operations/query.py`, `write_dml.py`, `write_ddl.py`, `devhelpers.py` — callers of `classify`/`enforce` would need to be updated if the function signatures change
- `src/mariadb_mcp/errors.py` — if a new `ErrorCode` is added
- `README.md` "Safety model" section — if the policy changes

## Tests required

The existing `tests/test_safety.py` (30+ tests) already covers every acceptance criterion above. Future changes must:

- Add a test for any new keyword added to the keyword sets
- Add a test for any new `ErrorCode` raised by `classify` or `enforce`
- Preserve the case-sensitive `confirm` comparison test
- Preserve the multi-table DROP rejection test

[needs review — no fuzzing/property-based tests exist for the regex extraction; consider adding hypothesis-based tests if the identifier extraction rules grow more complex]

## Open questions

- Should `WITH` (CTE) classification narrow to `WITH … SELECT` only? Currently any `WITH …` is classified as READ. If a future MariaDB version supports `WITH … UPDATE` or `WITH … DELETE` as a write-ish CTE, this would silently misclassify. [needs review]
- Should `unbounded_write` also flag `UPDATE`/`DELETE` whose only `WHERE` is `WHERE 1=1` or `WHERE TRUE`? Currently those pass as bounded. [needs review]
- Should the limit on multi-table `DROP TABLE` extend to other comma-list forms (e.g. `GRANT a, b ON …`)? Currently only `DROP TABLE` multi-target is rejected. [needs review]

## Notes

- This spec is **reverse-engineered**. No `§ref:specs/2026-05-21-sql-safety-classifier-reverse-engineered.md` comments exist in code yet; adding them is a follow-up task, typically as part of the next `/fix` or `/work` that touches `safety.py`.
- The spec's acceptance criteria are pre-ticked (`- [x]`) because each criterion is backed by an existing passing test. If you treat this as a true `draft` (rather than `draft-reverse-engineered`), reset them to unticked before `/work`.
- The README's "Safety model" section (lines 171–192) is the user-facing documentation of these rules and should stay in sync with this spec.
