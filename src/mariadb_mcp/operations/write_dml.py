"""DML write operations (insert/update/delete) and transaction control.

Transactions are scoped to the MCP server process (one tx per process at a time).
begin_transaction pins a sticky connection; commit/rollback returns it to the pool.

When a transaction is active, insert_row/update_rows/delete_rows execute on the
pinned connection and become part of that transaction. Without an active
transaction they execute on a fresh auto-committed connection.
"""
from __future__ import annotations

import contextlib
import threading
import uuid
from typing import Any

from mariadb_mcp.db import Pool
from mariadb_mcp.errors import ErrorCode, MCPError
from mariadb_mcp.idents import safe_ident as _safe_ident


@contextlib.contextmanager
def _dml_cursor(pool: Pool):
    """Yield a cursor for DML execution.

    If a transaction is active, the cursor is on the pinned connection and the
    transaction state lock is held for the duration of the call — this serialises
    DML through the pinned connection and prevents commit/rollback from racing
    with an in-flight statement. Otherwise, a fresh auto-committed pool
    connection is used.
    """
    with _tx_state_lock:
        tx_conn = _tx_conn
        if tx_conn is not None:
            cur = tx_conn.cursor()
            try:
                yield cur
            finally:
                cur.close()
            return
    with pool.connection() as conn, conn.cursor() as cur:
        yield cur


def insert_row(pool: Pool, database: str, table: str, values: dict[str, Any]) -> dict:
    """INSERT a single row; returns {rowcount, lastrowid}.

    Enrols in the active transaction if begin_transaction has been called.
    """
    if not values:
        raise MCPError(ErrorCode.INVALID_ARG, "values must be non-empty")
    cols = ", ".join(_safe_ident(c) for c in values.keys())
    placeholders = ", ".join(["%s"] * len(values))
    sql = (
        f"INSERT INTO {_safe_ident(database)}.{_safe_ident(table)} "
        f"({cols}) VALUES ({placeholders})"
    )
    with _dml_cursor(pool) as cur:
        cur.execute(sql, list(values.values()))
        return {"rowcount": cur.rowcount, "lastrowid": cur.lastrowid}


def _build_where(where: dict[str, Any]) -> tuple[str, list]:
    clauses = []
    params: list[Any] = []
    for k, v in where.items():
        if v is None:
            clauses.append(f"{_safe_ident(k)} IS NULL")
        else:
            clauses.append(f"{_safe_ident(k)} = %s")
            params.append(v)
    return " AND ".join(clauses), params


def update_rows(
    pool: Pool,
    database: str,
    table: str,
    *,
    values: dict[str, Any],
    where: dict[str, Any],
    allow_unbounded: bool = False,
) -> dict:
    """UPDATE rows. Requires non-empty `where` unless allow_unbounded=True.

    Enrols in the active transaction if begin_transaction has been called.
    """
    if not values:
        raise MCPError(ErrorCode.INVALID_ARG, "values must be non-empty")
    if not where and not allow_unbounded:
        raise MCPError(
            ErrorCode.UNBOUNDED_WRITE,
            "UPDATE without where rejected. Provide where dict or pass allow_unbounded=True.",
        )

    set_clause = ", ".join(f"{_safe_ident(k)} = %s" for k in values.keys())
    params: list[Any] = list(values.values())
    sql = f"UPDATE {_safe_ident(database)}.{_safe_ident(table)} SET {set_clause}"
    if where:
        where_sql, where_params = _build_where(where)
        sql += f" WHERE {where_sql}"
        params.extend(where_params)

    with _dml_cursor(pool) as cur:
        cur.execute(sql, params)
        return {"rowcount": cur.rowcount}


def delete_rows(
    pool: Pool,
    database: str,
    table: str,
    *,
    where: dict[str, Any],
    allow_unbounded: bool = False,
) -> dict:
    """DELETE rows. Requires non-empty `where` unless allow_unbounded=True.

    Enrols in the active transaction if begin_transaction has been called.
    """
    if not where and not allow_unbounded:
        raise MCPError(
            ErrorCode.UNBOUNDED_WRITE,
            "DELETE without where rejected. Provide where dict or pass allow_unbounded=True.",
        )

    sql = f"DELETE FROM {_safe_ident(database)}.{_safe_ident(table)}"
    params: list[Any] = []
    if where:
        where_sql, where_params = _build_where(where)
        sql += f" WHERE {where_sql}"
        params.extend(where_params)

    with _dml_cursor(pool) as cur:
        cur.execute(sql, params)
        return {"rowcount": cur.rowcount}


# --- Transaction control (process-scoped: one tx at a time) ---

_tx_state_lock = threading.Lock()
_tx_id: str | None = None
_tx_conn = None


def begin_transaction(pool: Pool) -> dict:
    """Pin a connection process-wide and start a transaction. Returns {transaction_id}.

    Statements run through insert_row/update_rows/delete_rows while a transaction
    is active execute on the pinned connection and become part of that
    transaction. commit() or rollback() releases the connection.

    Statements run through query.execute_sql() do NOT yet enrol in the
    transaction; they always run on a fresh auto-committed connection.
    """
    global _tx_id, _tx_conn
    with _tx_state_lock:
        if _tx_id is not None:
            raise MCPError(
                ErrorCode.TRANSACTION_ALREADY_OPEN,
                "Another transaction is already open; commit or rollback first.",
            )
        conn = pool._acquire()  # noqa: SLF001
        conn.autocommit(False)
        _tx_conn = conn
        _tx_id = uuid.uuid4().hex[:12]
        return {"transaction_id": _tx_id}


def commit(pool: Pool) -> dict:
    """Commit and release the pinned transaction connection."""
    global _tx_id, _tx_conn
    with _tx_state_lock:
        if _tx_id is None:
            raise MCPError(ErrorCode.NO_TRANSACTION, "No transaction in progress.")
        txid = _tx_id
        conn = _tx_conn
        try:
            conn.commit()
        finally:
            try:
                conn.autocommit(True)
            finally:
                pool._release(conn)  # noqa: SLF001
                _tx_conn = None
                _tx_id = None
    return {"committed_transaction_id": txid}


def rollback(pool: Pool) -> dict:
    """Rollback and release the pinned transaction connection."""
    global _tx_id, _tx_conn
    with _tx_state_lock:
        if _tx_id is None:
            raise MCPError(ErrorCode.NO_TRANSACTION, "No transaction in progress.")
        txid = _tx_id
        conn = _tx_conn
        try:
            conn.rollback()
        finally:
            try:
                conn.autocommit(True)
            finally:
                pool._release(conn)  # noqa: SLF001
                _tx_conn = None
                _tx_id = None
    return {"rolled_back_transaction_id": txid}
