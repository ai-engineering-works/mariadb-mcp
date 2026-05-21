"""SQL classifier and mode/confirmation gate."""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

import sqlparse

from mariadb_mcp.config import Mode
from mariadb_mcp.errors import ErrorCode, MCPError

READ_KEYWORDS = {"SELECT", "SHOW", "DESCRIBE", "DESC", "EXPLAIN", "USE", "WITH"}
WRITE_KEYWORDS = {"INSERT", "UPDATE", "DELETE", "REPLACE"}
DDL_KEYWORDS = {
    "CREATE", "ALTER", "DROP", "TRUNCATE", "RENAME", "GRANT", "REVOKE",
}


class StmtClass(str, Enum):
    READ = "read"
    WRITE = "write"
    DDL = "ddl"


@dataclass(frozen=True)
class StmtInfo:
    first_keyword: str
    cls: StmtClass
    unbounded_write: bool   # UPDATE/DELETE without WHERE
    is_drop_database: bool
    is_drop_table: bool
    is_truncate: bool
    target_name: str | None  # bare table/db name from DROP/TRUNCATE if extractable
    normalized_sql: str      # comments stripped


_WS = re.compile(r"\s+")


def _strip_comments_and_normalize(sql: str) -> str:
    # sqlparse.format gives us comment-stripped, whitespace-normalized output
    cleaned = sqlparse.format(sql, strip_comments=True).strip()
    return _WS.sub(" ", cleaned)


def _extract_target_name(stmt: str) -> str | None:
    # Handles "DROP TABLE [IF EXISTS] [db.]name", "TRUNCATE [TABLE] [db.]name",
    # "DROP DATABASE [IF EXISTS] name". Returns the bare object name (last segment).
    # Uses re.IGNORECASE so keyword matching is case-insensitive while preserving
    # the original case of the object name captured in group 1.
    m = re.match(
        r"^(?:DROP\s+(?:TABLE|DATABASE)|TRUNCATE(?:\s+TABLE)?)\s+(?:IF\s+EXISTS\s+)?([`\"\w.\-]+)",
        stmt,
        re.IGNORECASE,
    )
    if not m:
        return None
    raw = m.group(1).replace("`", "").replace('"', "")
    return raw.split(".")[-1]


def classify(sql: str) -> StmtInfo:
    if sql is None or not sql.strip():
        raise MCPError(ErrorCode.INVALID_ARG, "sql is empty")

    normalized = _strip_comments_and_normalize(sql)
    if not normalized:
        raise MCPError(ErrorCode.INVALID_ARG, "sql is empty after stripping comments")

    # Multi-statement: split, count non-empty
    parsed = sqlparse.parse(normalized)
    non_empty = [p for p in parsed if str(p).strip().rstrip(";").strip()]
    if len(non_empty) > 1:
        raise MCPError(
            ErrorCode.MULTI_STATEMENT,
            "Multi-statement SQL not allowed; submit one statement at a time.",
        )

    # First keyword
    stripped = normalized.rstrip(";").strip()
    upper = stripped.upper()
    first_word_match = re.match(r"^(\w+)", upper)
    if not first_word_match:
        raise MCPError(ErrorCode.SAFETY_BLOCKED, "Could not identify SQL statement type.")
    first_keyword = first_word_match.group(1)

    if first_keyword in READ_KEYWORDS:
        cls = StmtClass.READ
    elif first_keyword in WRITE_KEYWORDS:
        cls = StmtClass.WRITE
    elif first_keyword in DDL_KEYWORDS:
        cls = StmtClass.DDL
    else:
        raise MCPError(
            ErrorCode.SAFETY_BLOCKED,
            f"Unsupported SQL statement type: {first_keyword}",
        )

    unbounded = False
    # Limitation: this check uses a regex over the uppercased SQL and will
    # produce a false negative if a string literal contains the word WHERE
    # (e.g. UPDATE t SET note='WHERE thing'). Full string-literal-aware
    # detection would require a proper parser. The DB user's GRANTs remain
    # the absolute backstop.
    if first_keyword in {"UPDATE", "DELETE"}:
        # naive but effective: WHERE keyword must appear as a token
        if not re.search(r"\bWHERE\b", upper):
            unbounded = True

    is_drop_table = first_keyword == "DROP" and re.match(r"^DROP\s+TABLE\b", upper) is not None
    is_drop_db = first_keyword == "DROP" and re.match(r"^DROP\s+DATABASE\b", upper) is not None
    is_truncate = first_keyword == "TRUNCATE"

    if is_drop_table:
        # MariaDB allows DROP TABLE t1, t2 — reject multi-table drops because
        # confirm=<name> would only match the first, silently dropping the rest.
        if re.search(r"^DROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?[`\"\w.\-]+\s*,", upper):
            raise MCPError(
                ErrorCode.SAFETY_BLOCKED,
                "Multi-table DROP TABLE not supported; issue one DROP TABLE per table.",
            )

    target_raw = _extract_target_name(stripped) if (is_drop_table or is_drop_db or is_truncate) else None
    target = target_raw

    return StmtInfo(
        first_keyword=first_keyword,
        cls=cls,
        unbounded_write=unbounded,
        is_drop_database=is_drop_db,
        is_drop_table=is_drop_table,
        is_truncate=is_truncate,
        target_name=target,
        normalized_sql=stripped,
    )


def enforce(
    info: StmtInfo,
    *,
    mode: Mode,
    confirm: str | None = None,
    allow_unbounded: bool = False,
) -> None:
    """Raise MCPError if the statement is not permitted under the given mode."""
    if info.cls is StmtClass.READ:
        return
    if info.cls is StmtClass.WRITE:
        if not mode.allows_write:
            raise MCPError(
                ErrorCode.MODE_FORBIDDEN,
                f"Write operations require MCP_MODE=read_write or admin (current: {mode.value}).",
                hint="Set MCP_MODE=read_write and restart the server.",
            )
        if info.unbounded_write and not allow_unbounded:
            raise MCPError(
                ErrorCode.UNBOUNDED_WRITE,
                f"{info.first_keyword} without WHERE rejected. "
                "Add a WHERE clause or pass allow_unbounded=true.",
            )
        return

    # DDL
    if not mode.allows_ddl:
        raise MCPError(
            ErrorCode.MODE_FORBIDDEN,
            f"DDL operations require MCP_MODE=admin (current: {mode.value}).",
            hint="Set MCP_MODE=admin and restart the server.",
        )
    # Policy: only DROP DATABASE, DROP TABLE, and TRUNCATE require an explicit
    # confirm. DROP VIEW, DROP INDEX, DROP TRIGGER, RENAME, ALTER, GRANT, etc.
    # do not — they are admin-only but recoverable, and forcing confirm on
    # every DDL would make routine schema work onerous. Adjust if your data
    # classification differs.
    if info.is_drop_database or info.is_drop_table or info.is_truncate:
        if confirm is None:
            raise MCPError(
                ErrorCode.CONFIRM_REQUIRED,
                f"{info.first_keyword} requires confirm argument matching the target name "
                f"({info.target_name!r}).",
            )
        if info.target_name is None or confirm != info.target_name:
            raise MCPError(
                ErrorCode.CONFIRM_MISMATCH,
                f"confirm={confirm!r} does not match target {info.target_name!r}.",
            )
