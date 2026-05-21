"""Data exploration operations (all read-only)."""
from __future__ import annotations

from mariadb_mcp.db import Pool, fetch_all, fetch_one
from mariadb_mcp.errors import ErrorCode, MCPError
from mariadb_mcp.formatting import truncate_rows


def _safe_ident(name: str) -> str:
    """Backtick-quote a SQL identifier; reject backticks or null bytes within."""
    if not isinstance(name, str) or not name:
        raise MCPError(ErrorCode.INVALID_ARG, "identifier must be a non-empty string")
    if "`" in name or "\x00" in name:
        raise MCPError(
            ErrorCode.INVALID_ARG,
            f"identifier contains forbidden character: {name!r}",
        )
    return f"`{name}`"


def sample_rows(
    pool: Pool,
    database: str,
    table: str,
    *,
    limit: int = 10,
    where: str | None = None,
    max_rows: int = 500,
    max_bytes: int = 1_048_576,
) -> dict:
    """SELECT rows with optional WHERE. Note: `where` is raw SQL, not parameterized."""
    if limit < 1:
        raise MCPError(ErrorCode.INVALID_ARG, "limit must be >= 1")
    if limit > max_rows:
        limit = max_rows
    sql = f"SELECT * FROM {_safe_ident(database)}.{_safe_ident(table)}"
    if where:
        sql += f" WHERE {where}"
    sql += f" LIMIT {int(limit)}"
    rows = fetch_all(pool, sql)
    result = truncate_rows(rows, max_rows=max_rows, max_bytes=max_bytes)
    return {
        "rows": result.rows,
        "truncated": result.truncated,
        "truncation_reason": result.truncation_reason,
        "original_count": result.original_count,
    }


def count_rows(
    pool: Pool,
    database: str,
    table: str,
    *,
    where: str | None = None,
    estimate: bool = False,
) -> dict:
    """Exact COUNT(*), or estimated (information_schema.TABLES) when estimate=True and no where.
    Note: `where` is raw SQL, not parameterized."""
    if estimate and not where:
        row = fetch_one(
            pool,
            "SELECT IFNULL(TABLE_ROWS, 0) AS estimated_rows "
            "FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s",
            (database, table),
        )
        return {"count": int(row["estimated_rows"]) if row else 0, "exact": False}

    sql = f"SELECT COUNT(*) AS c FROM {_safe_ident(database)}.{_safe_ident(table)}"
    if where:
        sql += f" WHERE {where}"
    row = fetch_one(pool, sql)
    return {"count": int(row["c"]), "exact": True}


def column_stats(pool: Pool, database: str, table: str, column: str) -> dict:
    """Min/max/avg/null/distinct stats for a column. `AVG(col+0)` coerces non-numeric to 0."""
    col = _safe_ident(column)
    sql = (
        f"SELECT MIN({col}) AS mn, MAX({col}) AS mx, AVG({col}+0) AS avg_val, "
        f"       COUNT(*) AS total, "
        f"       SUM(CASE WHEN {col} IS NULL THEN 1 ELSE 0 END) AS null_count, "
        f"       COUNT(DISTINCT {col}) AS distinct_count "
        f"FROM {_safe_ident(database)}.{_safe_ident(table)}"
    )
    row = fetch_one(pool, sql)
    return {
        "column": column,
        "min": row["mn"],
        "max": row["mx"],
        "avg": float(row["avg_val"]) if row["avg_val"] is not None else None,
        "total": int(row["total"]),
        "null_count": int(row["null_count"]),
        "distinct_count": int(row["distinct_count"]),
    }


def top_values(
    pool: Pool, database: str, table: str, column: str, *, k: int = 10
) -> list[dict]:
    """Top-K most frequent non-NULL values, ordered by count desc."""
    col = _safe_ident(column)
    sql = (
        f"SELECT {col} AS value, COUNT(*) AS count "
        f"FROM {_safe_ident(database)}.{_safe_ident(table)} "
        f"WHERE {col} IS NOT NULL "
        f"GROUP BY {col} ORDER BY count DESC LIMIT {int(k)}"
    )
    return fetch_all(pool, sql)


def find_duplicates(
    pool: Pool, database: str, table: str, columns: list[str], *, limit: int = 100
) -> list[dict]:
    """Duplicate groups by `columns`: rows where the combination appears more than once."""
    if not columns:
        raise MCPError(ErrorCode.INVALID_ARG, "columns must be non-empty")
    cols = ", ".join(_safe_ident(c) for c in columns)
    sql = (
        f"SELECT {cols}, COUNT(*) AS dup_count "
        f"FROM {_safe_ident(database)}.{_safe_ident(table)} "
        f"GROUP BY {cols} HAVING COUNT(*) > 1 "
        f"ORDER BY dup_count DESC LIMIT {int(limit)}"
    )
    return fetch_all(pool, sql)
