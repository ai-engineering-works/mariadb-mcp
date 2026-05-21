"""JSON-safe converters and output truncation."""
from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any


def json_safe(value: Any) -> Any:
    """Recursively convert DB types to JSON-serializable values."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, (bytes, bytearray)):
        return {"__bytes__": True, "b64": base64.b64encode(bytes(value)).decode()}
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(v) for v in value]
    return str(value)


@dataclass
class TruncationResult:
    rows: list[dict]
    truncated: bool
    truncation_reason: str | None  # "rows" | "bytes" | None
    original_count: int


def truncate_rows(rows: list[dict], *, max_rows: int, max_bytes: int) -> TruncationResult:
    """Cap rows by count first, then by serialized JSON byte size."""
    original = len(rows)

    # Row cap
    if original > max_rows:
        return TruncationResult(
            rows=rows[:max_rows],
            truncated=True,
            truncation_reason="rows",
            original_count=original,
        )

    # Byte cap — accumulate until we'd exceed
    kept: list[dict] = []
    running = 2  # for surrounding []
    for row in rows:
        encoded = json.dumps(json_safe(row), ensure_ascii=False, separators=(",", ":"))
        if running + len(encoded) + 1 > max_bytes and kept:
            return TruncationResult(
                rows=kept,
                truncated=True,
                truncation_reason="bytes",
                original_count=original,
            )
        kept.append(row)
        running += len(encoded) + 1  # +1 for comma

    return TruncationResult(
        rows=kept,
        truncated=False,
        truncation_reason=None,
        original_count=original,
    )
