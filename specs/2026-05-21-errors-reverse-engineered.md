# Uniform error codes & response envelope (reverse-engineered)

**Ticket:** none
**Status:** draft-reverse-engineered
**Scope:** backend-only
**Created:** 2026-05-21
**Reverse-engineered from:**
  - `src/mariadb_mcp/errors.py`
  - `tests/test_errors.py`
  - Usage sites in `safety.py`, `db.py`, `operations/*.py`, `server.py`

## Intent

Every MCP tool response is wrapped in a uniform envelope (`{"ok": True, "data": …}` or `{"ok": False, "error": {…}}`). Internally, errors are raised as `MCPError` carrying a typed `ErrorCode`. The boundary at `server.py` catches them and serialises with `err(...)`. This gives the LLM a stable, machine-readable error vocabulary across all tools.

## Acceptance criteria

- [x] `ok(data)` returns `{"ok": True, "data": data}` verbatim — no transformation, no copying
- [x] `err(code, message)` returns `{"ok": False, "error": {"code": <code.value>, "message": message, "sql_state": None, "hint": None}}`
- [x] `err(code, message, sql_state=..., hint=...)` propagates `sql_state` and `hint` into the error payload
- [x] `MCPError(code, message)` exposes `.code` (an `ErrorCode`) and stringifies to its message
- [x] `MCPError` optionally carries `sql_state` and `hint` attributes (default `None`)
- [x] Every `ErrorCode` member's `.value` equals its `.name` (the string and the enum identifier match)
- [x] The `ErrorCode` enum membership is: `SAFETY_BLOCKED`, `MODE_FORBIDDEN`, `CONFIRM_REQUIRED`, `CONFIRM_MISMATCH`, `MULTI_STATEMENT`, `UNBOUNDED_WRITE`, `DB_ERROR`, `POOL_TIMEOUT`, `TRANSACTION_ALREADY_OPEN`, `NO_TRANSACTION`, `INVALID_ARG`

## Contract surface

```python
class ErrorCode(str, Enum):
    SAFETY_BLOCKED = "SAFETY_BLOCKED"
    MODE_FORBIDDEN = "MODE_FORBIDDEN"
    CONFIRM_REQUIRED = "CONFIRM_REQUIRED"
    CONFIRM_MISMATCH = "CONFIRM_MISMATCH"
    MULTI_STATEMENT = "MULTI_STATEMENT"
    UNBOUNDED_WRITE = "UNBOUNDED_WRITE"
    DB_ERROR = "DB_ERROR"
    POOL_TIMEOUT = "POOL_TIMEOUT"
    TRANSACTION_ALREADY_OPEN = "TRANSACTION_ALREADY_OPEN"
    NO_TRANSACTION = "NO_TRANSACTION"
    INVALID_ARG = "INVALID_ARG"

class MCPError(Exception):
    code: ErrorCode
    sql_state: str | None
    hint: str | None

def ok(data: Any) -> dict: ...
def err(code: ErrorCode, message: str, *, sql_state: str | None = None,
        hint: str | None = None) -> dict: ...
```

### Response envelope shape

Success:
```json
{ "ok": true, "data": <anything> }
```

Failure:
```json
{
  "ok": false,
  "error": {
    "code": "MODE_FORBIDDEN",
    "message": "Write operations require MCP_MODE=read_write or admin (current: read_only).",
    "sql_state": null,
    "hint": "Set MCP_MODE=read_write and restart the server."
  }
}
```

### Error code semantic map

| Code | Raised by | Meaning |
|---|---|---|
| `SAFETY_BLOCKED` | `safety.classify` | Unknown / unsupported / multi-target structural reject |
| `MODE_FORBIDDEN` | `safety.enforce` | Statement class exceeds current `MCP_MODE` tier |
| `CONFIRM_REQUIRED` | `safety.enforce` | DROP/TRUNCATE missing `confirm` argument |
| `CONFIRM_MISMATCH` | `safety.enforce` | `confirm` value did not match `target_name` |
| `MULTI_STATEMENT` | `safety.classify` | More than one SQL statement in input |
| `UNBOUNDED_WRITE` | `safety.enforce` | UPDATE/DELETE without WHERE; no `allow_unbounded` flag |
| `DB_ERROR` | `db.execute` | MariaDB returned an error; `sql_state` populated |
| `POOL_TIMEOUT` | `db` | Connection pool exhausted within timeout |
| `TRANSACTION_ALREADY_OPEN` | `db` (transaction helpers) | begin_transaction called while one is active |
| `NO_TRANSACTION` | `db` (transaction helpers) | commit/rollback called without an active txn |
| `INVALID_ARG` | various | Caller-side argument validation failure |

[needs review — `TRANSACTION_ALREADY_OPEN` and `NO_TRANSACTION` may or may not be actively raised in the current `db.py` implementation; verify against `db.py` spec]

## Non-goals

- Translating MariaDB SQLSTATE codes into more specific MCP codes (kept as `DB_ERROR` with `sql_state` field).
- Internationalisation of `message` strings.
- Carrying a stack trace through the envelope.

## Files likely to change

- `src/mariadb_mcp/errors.py`
- `tests/test_errors.py`
- Any operation module that raises a new `ErrorCode`
- `README.md` "Safety model" error-codes list (lines 192)

## Tests required

- Each new `ErrorCode` needs a `test_classify_*` or `test_enforce_*` (or operation-level) test that asserts the code is raised.
- `test_all_error_codes_have_string_value` already gives mechanical protection against accidentally adding a non-string-valued code.

## Open questions

- Should `err()` validate that `code` is an `ErrorCode` instance? Currently it would accept any object with a `.value`. [needs review]
- Should the error envelope carry a stable `request_id`/`tool_name` for cross-referencing in logs? Currently not. [needs review]

## Notes

- This module is dependency-light (stdlib only). Keep it that way — it's imported by every other module.
- The README "Safety model" section enumerates error codes for the LLM caller. Keep that list in sync with the `ErrorCode` enum.
