"""Diagnostics and investigation operations."""
from __future__ import annotations

from mariadb_mcp.db import Pool, execute, fetch_all, fetch_one
from mariadb_mcp.errors import ErrorCode, MCPError


def _safe_ident(name: str) -> str:
    if not isinstance(name, str) or not name:
        raise MCPError(ErrorCode.INVALID_ARG, "identifier must be a non-empty string")
    if "`" in name or "\x00" in name:
        raise MCPError(ErrorCode.INVALID_ARG, f"identifier contains forbidden character: {name!r}")
    return f"`{name}`"


def show_processlist(pool: Pool) -> list[dict]:
    """All current connections + their queries."""
    return fetch_all(pool, "SHOW FULL PROCESSLIST")


def kill_query(pool: Pool, process_id: int, *, confirm: int) -> dict:
    """Kill a query. `confirm` must equal `process_id` (prevents accidental kills)."""
    if confirm != process_id:
        raise MCPError(
            ErrorCode.INVALID_ARG,
            f"confirm ({confirm}) must equal process_id ({process_id})",
        )
    execute(pool, f"KILL QUERY {int(process_id)}")
    return {"killed_process_id": int(process_id)}


def show_status(pool: Pool, *, pattern: str | None = None) -> list[dict]:
    """SHOW GLOBAL STATUS, optionally filtered by LIKE pattern."""
    if pattern:
        return fetch_all(pool, "SHOW GLOBAL STATUS LIKE %s", (pattern,))
    return fetch_all(pool, "SHOW GLOBAL STATUS")


def show_variables(pool: Pool, *, pattern: str | None = None) -> list[dict]:
    """SHOW GLOBAL VARIABLES, optionally filtered by LIKE pattern."""
    if pattern:
        return fetch_all(pool, "SHOW GLOBAL VARIABLES LIKE %s", (pattern,))
    return fetch_all(pool, "SHOW GLOBAL VARIABLES")


def show_engine_innodb_status(pool: Pool) -> dict:
    """Full SHOW ENGINE INNODB STATUS dump."""
    try:
        row = fetch_one(pool, "SHOW ENGINE INNODB STATUS")
        status = row.get("Status") if row else None
        return {"status": status or ""}
    except MCPError:
        # Requires PROCESS privilege; return empty status rather than raising.
        return {"status": ""}


def show_open_tables(pool: Pool, *, database: str | None = None) -> list[dict]:
    """SHOW OPEN TABLES, optionally restricted to one database."""
    if database:
        return fetch_all(pool, f"SHOW OPEN TABLES FROM {_safe_ident(database)}")
    return fetch_all(pool, "SHOW OPEN TABLES")


def list_locks(pool: Pool) -> list[dict]:
    """Current InnoDB row locks. Tries performance_schema.data_locks first."""
    try:
        return fetch_all(
            pool,
            "SELECT engine, lock_type, lock_mode, lock_status, "
            "       object_schema, object_name, index_name "
            "FROM performance_schema.data_locks",
        )
    except Exception:
        pass
    try:
        return fetch_all(pool, "SELECT * FROM information_schema.INNODB_LOCKS")
    except Exception:
        return []


def list_long_running_queries(pool: Pool, *, min_seconds: int = 10) -> list[dict]:
    """Processlist filtered by TIME >= min_seconds, excluding sleeping connections."""
    return fetch_all(
        pool,
        "SELECT ID AS id, USER AS user, HOST AS host, DB AS db, "
        "       COMMAND AS command, TIME AS time_sec, STATE AS state, INFO AS query "
        "FROM information_schema.PROCESSLIST "
        "WHERE COMMAND != 'Sleep' AND TIME >= %s "
        "ORDER BY TIME DESC",
        (int(min_seconds),),
    )


def get_slow_queries(pool: Pool, *, limit: int = 20) -> dict:
    """Recent slow_log rows; returns {notice: ...} if slow log not enabled/accessible."""
    try:
        rows = fetch_all(
            pool,
            "SELECT start_time, user_host, query_time, lock_time, rows_sent, rows_examined, "
            "       db, sql_text "
            "FROM mysql.slow_log ORDER BY start_time DESC LIMIT %s",
            (int(limit),),
        )
        return {"rows": rows}
    except Exception as e:
        return {
            "notice": f"slow_log table not accessible ({e}). "
            "Enable with: SET GLOBAL slow_query_log=ON; "
            "SET GLOBAL log_output='TABLE'; SET GLOBAL long_query_time=1;"
        }


def replication_status(pool: Pool) -> dict | None:
    """SHOW REPLICA STATUS, falling back to SHOW SLAVE STATUS for older builds."""
    for sql in ("SHOW REPLICA STATUS", "SHOW SLAVE STATUS"):
        try:
            row = fetch_one(pool, sql)
            if row is None:
                return None
            return row
        except Exception:
            continue
    return None


def server_info(pool: Pool) -> dict:
    """Version, hostname, OS, charset, sql_mode, time_zone, current_user, uptime."""
    row = fetch_one(
        pool,
        "SELECT VERSION() AS version, @@hostname AS hostname, "
        "       @@version_compile_os AS os, @@character_set_server AS charset, "
        "       @@sql_mode AS sql_mode, @@time_zone AS time_zone, "
        "       CURRENT_USER() AS `current_user`",
    )
    result: dict = dict(row) if row else {}
    # Fetch uptime separately via SHOW GLOBAL STATUS (avoids subquery + privilege issues)
    try:
        uptime_rows = fetch_all(pool, "SHOW GLOBAL STATUS LIKE 'Uptime'")
        uptime_val = next(
            (r["Value"] for r in uptime_rows if r.get("Variable_name") == "Uptime"),
            None,
        )
        result["uptime_sec"] = int(uptime_val) if uptime_val is not None else None
    except Exception:
        result["uptime_sec"] = None
    return result
