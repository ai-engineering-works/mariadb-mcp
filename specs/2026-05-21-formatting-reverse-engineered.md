# JSON-safe converters & row truncation (reverse-engineered)

**Ticket:** none
**Status:** draft-reverse-engineered
**Scope:** backend-only
**Created:** 2026-05-21
**Reverse-engineered from:**
  - `src/mariadb_mcp/formatting.py`
  - `tests/test_formatting.py`
  - Usage sites in `operations/query.py`, `operations/data.py`

## Intent

Database driver types (`Decimal`, `datetime`, `bytes`, etc.) aren't JSON-serialisable. The `json_safe` helper recursively converts any DB row into a structure that can survive `json.dumps`. Separately, `truncate_rows` caps results by row count and serialised byte size, returning enough metadata for callers to surface "results were truncated" warnings to the LLM.

## Acceptance criteria

### `json_safe(value)`

- [x] `None`, `bool`, `int`, `float`, `str` pass through unchanged
- [x] `Decimal` is converted to its `str()` representation (preserves precision)
- [x] `datetime`, `date`, `time` are converted via `.isoformat()`
- [x] `timedelta` is converted to `float` seconds via `.total_seconds()`
- [x] `bytes` and `bytearray` are wrapped as `{"__bytes__": True, "b64": <base64 string>}`
- [x] `dict` is recursively converted; keys are coerced to `str`
- [x] `list`, `tuple`, `set` are converted to a list, recursively
- [x] Any other type falls back to `str(value)` (safety net for driver-specific types)

### `truncate_rows(rows, *, max_rows, max_bytes) -> TruncationResult`

- [x] If `len(rows) <= max_rows` AND the serialised JSON fits within `max_bytes`, returns the full input with `truncated=False`, `truncation_reason=None`
- [x] If `len(rows) > max_rows`, returns the first `max_rows` rows with `truncated=True`, `truncation_reason="rows"`
- [x] If the row count fits but cumulative serialised byte size would exceed `max_bytes`, returns the prefix that fits with `truncated=True`, `truncation_reason="bytes"`
- [x] Byte budget accounts for surrounding `[]` (2 bytes) and comma separators (+1 per row after the first)
- [x] `original_count` always reflects the input length, not the kept length
- [x] When `max_bytes` would trim everything, at least one row is always kept (the `and kept` guard means the first row is unconditionally added even if it exceeds the budget)

[needs review — the "at least one row" behaviour is observable from the code but not directly tested; consider adding a test for the pathological case]

## Contract surface

```python
@dataclass
class TruncationResult:
    rows: list[dict]
    truncated: bool
    truncation_reason: str | None  # "rows" | "bytes" | None
    original_count: int

def json_safe(value: Any) -> Any: ...
def truncate_rows(rows: list[dict], *, max_rows: int, max_bytes: int) -> TruncationResult: ...
```

### Byte serialisation conventions

- `json.dumps` is invoked with `ensure_ascii=False` and `separators=(",", ":")` (compact)
- Row JSON is built by serialising each row through `json_safe` first
- Cumulative-size accounting uses `len(encoded_string)` — i.e. UTF-8 character length, not byte length. [needs review — for non-ASCII data this slightly under-estimates true byte size]

## Non-goals

- Streaming row truncation (current implementation buffers the full row list).
- Reverse conversion (`json_safe_decode`) — the `{"__bytes__": True}` envelope is one-way for now.
- Pretty-printing or schema-aware formatting.

## Files likely to change

- `src/mariadb_mcp/formatting.py`
- `tests/test_formatting.py`
- Any operation that constructs result rows for the LLM

## Tests required

- Any new DB type → add a `json_safe` round-trip test
- Any change to truncation accounting → add a test pinning the exact kept-row count for a known input

## Open questions

- Should `set` retain ordering (currently relies on Python iteration order)? [needs review]
- Should bytes use a different envelope (e.g. plain base64 string) for simpler LLM consumption? Current `{"__bytes__": True, "b64": …}` is explicit but verbose. [needs review]
- Is using `len(str)` instead of `len(str.encode())` for byte budgeting acceptable? It under-counts multi-byte chars. [needs review — could lead to occasional payload bloat above `MCP_MAX_BYTES`]

## Notes

- `max_rows` and `max_bytes` come from `Config.max_rows` / `Config.max_bytes` (default 500 rows / 1 MiB).
- This module is pure (no I/O, no DB) — keep it that way to enable cheap unit testing.
