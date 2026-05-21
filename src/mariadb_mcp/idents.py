"""SQL identifier safety and confirm-gate helpers shared by operations modules."""
from __future__ import annotations

from mariadb_mcp.errors import ErrorCode, MCPError


def safe_ident(name: str) -> str:
    """Backtick-quote a SQL identifier; reject backticks or null bytes within."""
    if not isinstance(name, str) or not name:
        raise MCPError(ErrorCode.INVALID_ARG, "identifier must be a non-empty string")
    if "`" in name or "\x00" in name:
        raise MCPError(
            ErrorCode.INVALID_ARG,
            f"identifier contains forbidden character (backtick or null byte): {name!r}",
        )
    return f"`{name}`"


def require_confirm(name: str, confirm: str | None, kind: str) -> None:
    """Enforce that ``confirm`` exactly equals ``name``; raise the right MCPError otherwise."""
    if confirm is None:
        raise MCPError(
            ErrorCode.CONFIRM_REQUIRED,
            f"{kind} requires confirm argument equal to {name!r}.",
        )
    if confirm != name:
        raise MCPError(
            ErrorCode.CONFIRM_MISMATCH,
            f"confirm={confirm!r} does not match {kind.lower()} name {name!r}.",
        )
