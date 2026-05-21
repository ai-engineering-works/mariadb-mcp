"""Query execution operations (gated by safety classifier)."""
from __future__ import annotations

from typing import Any, Sequence

from mariadb_mcp.config import Config
from mariadb_mcp.db import Pool, fetch_all
from mariadb_mcp.errors import ErrorCode, MCPError
from mariadb_mcp.formatting import truncate_rows
from mariadb_mcp.safety import StmtClass, classify, enforce


def execute_sql(
    pool: Pool,
    cfg: Config,
    sql: str,
    *,
    params: Sequence[Any] | None = None,
    confirm: str | None = None,
    allow_unbounded: bool = False,
) -> dict:
    """Execute arbitrary SQL through the safety gate. Returns rows for SELECT/SHOW,
    rowcount/lastrowid for INSERT/UPDATE/DELETE/DDL."""
    info = classify(sql)
    enforce(info, mode=cfg.mode, confirm=confirm, allow_unbounded=allow_unbounded)

    if info.cls is StmtClass.READ:
        with pool.connection() as conn, conn.cursor() as cur:
            cur.execute(info.normalized_sql, params)
            rows = list(cur.fetchall())
            cols = [d[0] for d in cur.description] if cur.description else []
        result = truncate_rows(rows, max_rows=cfg.max_rows, max_bytes=cfg.max_bytes)
        return {
            "type": "read",
            "columns": cols,
            "rows": result.rows,
            "truncated": result.truncated,
            "truncation_reason": result.truncation_reason,
            "original_count": result.original_count,
        }

    # WRITE or DDL
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(info.normalized_sql, params)
        return {
            "type": info.cls.value,
            "rowcount": cur.rowcount,
            "lastrowid": cur.lastrowid,
        }


def explain_query(pool: Pool, cfg: Config, sql: str) -> dict:
    """EXPLAIN FORMAT=JSON for a SELECT (does not execute)."""
    info = classify(sql)
    if info.cls is not StmtClass.READ:
        raise MCPError(ErrorCode.INVALID_ARG, "explain_query only supports read queries")
    rows = fetch_all(pool, f"EXPLAIN FORMAT=JSON {info.normalized_sql}")
    plan = rows[0] if rows else None
    return {"plan": plan}


def explain_analyze_query(pool: Pool, cfg: Config, sql: str) -> dict:
    """ANALYZE FORMAT=JSON — runs the query and returns plan with actuals.

    Warning: this EXECUTES the query (unlike explain_query which only plans it).
    For expensive queries, consider explain_query first.
    """
    info = classify(sql)
    if info.cls is not StmtClass.READ:
        raise MCPError(ErrorCode.INVALID_ARG, "explain_analyze_query only supports read queries")
    rows = fetch_all(pool, f"ANALYZE FORMAT=JSON {info.normalized_sql}")
    plan = rows[0] if rows else None
    return {"plan": plan}


def profile_query(pool: Pool, cfg: Config, sql: str) -> dict:
    """Run with SET profiling=1 and return SHOW PROFILE timings. Sticky connection."""
    info = classify(sql)
    if info.cls is not StmtClass.READ:
        raise MCPError(ErrorCode.INVALID_ARG, "profile_query only supports read queries")
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute("SET profiling = 1")
        cur.execute(info.normalized_sql)
        cur.fetchall()
        cur.execute("SHOW PROFILE")
        steps = list(cur.fetchall())
        cur.execute("SET profiling = 0")
    return {"steps": steps}
