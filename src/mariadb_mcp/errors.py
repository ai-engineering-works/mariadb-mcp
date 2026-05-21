"""Uniform error codes and response envelope helpers."""
from __future__ import annotations

from enum import Enum
from typing import Any


class ErrorCode(str, Enum):
    SAFETY_BLOCKED = "SAFETY_BLOCKED"
    MODE_FORBIDDEN = "MODE_FORBIDDEN"
    CONFIRM_REQUIRED = "CONFIRM_REQUIRED"
    CONFIRM_MISMATCH = "CONFIRM_MISMATCH"
    MULTI_STATEMENT = "MULTI_STATEMENT"
    UNBOUNDED_WRITE = "UNBOUNDED_WRITE"
    DB_ERROR = "DB_ERROR"
    POOL_TIMEOUT = "POOL_TIMEOUT"
    TRUNCATED_RESULT = "TRUNCATED_RESULT"
    TRANSACTION_ALREADY_OPEN = "TRANSACTION_ALREADY_OPEN"
    NO_TRANSACTION = "NO_TRANSACTION"
    INVALID_ARG = "INVALID_ARG"


class MCPError(Exception):
    def __init__(self, code: ErrorCode, message: str, *, sql_state: str | None = None, hint: str | None = None):
        super().__init__(message)
        self.code = code
        self.sql_state = sql_state
        self.hint = hint


def ok(data: Any) -> dict:
    return {"ok": True, "data": data}


def err(code: ErrorCode, message: str, *, sql_state: str | None = None, hint: str | None = None) -> dict:
    return {
        "ok": False,
        "error": {
            "code": code.value,
            "message": message,
            "sql_state": sql_state,
            "hint": hint,
        },
    }
