"""PyMySQL-based connection pool + execute helpers."""
from __future__ import annotations

import contextlib
import logging
import queue
import threading
from dataclasses import dataclass
from typing import Any, Iterator, NoReturn, Sequence

import pymysql
import pymysql.cursors
from pymysql.connections import Connection

from mariadb_mcp.config import Config
from mariadb_mcp.errors import ErrorCode, MCPError

log = logging.getLogger(__name__)

DEFAULT_ACQUIRE_TIMEOUT = 30.0


@dataclass
class ExecuteResult:
    rowcount: int
    lastrowid: int | None


def _build_connect_kwargs(cfg: Config) -> dict:
    kwargs: dict[str, Any] = {
        "host": cfg.db_host,
        "port": cfg.db_port,
        "user": cfg.db_user,
        "password": cfg.db_password,
        "charset": cfg.db_charset,
        "cursorclass": pymysql.cursors.DictCursor,
        "autocommit": True,
        "connect_timeout": 10,
        "read_timeout": cfg.query_timeout_sec,
        "write_timeout": cfg.query_timeout_sec,
    }
    if cfg.db_name:
        kwargs["database"] = cfg.db_name
    if cfg.db_ssl:
        ssl_args: dict[str, Any] = {}
        if cfg.db_ssl_ca:
            ssl_args["ca"] = cfg.db_ssl_ca
        if cfg.db_ssl_cert:
            ssl_args["cert"] = cfg.db_ssl_cert
        if cfg.db_ssl_key:
            ssl_args["key"] = cfg.db_ssl_key
        ssl_args["check_hostname"] = cfg.db_ssl_verify_cert
        kwargs["ssl"] = ssl_args
    return kwargs


class Pool:
    """Bounded blocking connection pool. Thread-safe."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._connect_kwargs = _build_connect_kwargs(cfg)
        self._pool: queue.LifoQueue[Connection] = queue.LifoQueue(maxsize=cfg.max_pool_size)
        self._created = 0
        self._lock = threading.Lock()
        self._tx_lock = threading.Lock()
        self._tx_conn: Connection | None = None
        self._closed = False

    def _new_connection(self) -> Connection:
        return pymysql.connect(**self._connect_kwargs)

    def _acquire(self, timeout: float = DEFAULT_ACQUIRE_TIMEOUT) -> Connection:
        try:
            return self._pool.get_nowait()
        except queue.Empty:
            pass

        with self._lock:
            if self._created < self.cfg.max_pool_size:
                conn = self._new_connection()
                self._created += 1
                return conn

        try:
            return self._pool.get(timeout=timeout)
        except queue.Empty as e:
            raise MCPError(
                ErrorCode.POOL_TIMEOUT,
                f"Could not acquire a connection within {timeout}s "
                f"(pool size {self.cfg.max_pool_size}).",
            ) from e

    def _release(self, conn: Connection) -> None:
        if self._closed:
            try:
                conn.close()
            finally:
                with self._lock:
                    self._created -= 1
            return
        try:
            conn.ping()
            self._pool.put_nowait(conn)
        except Exception:
            # Connection is dead; close it and open a fresh one on next acquire.
            try:
                conn.close()
            except Exception:
                pass
            with self._lock:
                self._created -= 1

    @contextlib.contextmanager
    def connection(self) -> Iterator[Connection]:
        conn = self._acquire()
        try:
            yield conn
        finally:
            self._release(conn)

    @contextlib.contextmanager
    def transaction(self) -> Iterator["TxCursor"]:
        with self._tx_lock:
            if self._tx_conn is not None:
                raise MCPError(
                    ErrorCode.TRANSACTION_ALREADY_OPEN,
                    "Another transaction is already in progress; commit or rollback first.",
                )
            conn = self._acquire()
            conn.autocommit(False)
            self._tx_conn = conn
        cur = None
        try:
            cur = conn.cursor()
            yield TxCursor(cur)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            if cur is not None:
                try:
                    cur.close()
                except Exception:
                    pass
            with self._tx_lock:
                self._tx_conn = None
            try:
                conn.autocommit(True)
            finally:
                self._release(conn)

    def close(self) -> None:
        self._closed = True
        while True:
            try:
                conn = self._pool.get_nowait()
            except queue.Empty:
                break
            try:
                conn.close()
            except Exception:
                pass


class TxCursor:
    """Thin wrapper around a PyMySQL cursor used inside Pool.transaction()."""

    def __init__(self, cur):
        self._cur = cur

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> ExecuteResult:
        try:
            self._cur.execute(sql, params)
        except pymysql.MySQLError as e:
            _raise_db(e)
        return ExecuteResult(rowcount=self._cur.rowcount, lastrowid=self._cur.lastrowid)

    def fetch_all(self) -> list[dict]:
        return list(self._cur.fetchall())


def _raise_db(e: pymysql.MySQLError) -> NoReturn:
    args = e.args
    code = args[0] if args else None
    msg = args[1] if len(args) > 1 else str(e)
    sql_state = None
    if hasattr(e, "sqlstate"):
        sql_state = e.sqlstate  # type: ignore[attr-defined]
    raise MCPError(
        ErrorCode.DB_ERROR,
        f"{msg} (MySQL error {code})",
        sql_state=sql_state,
    ) from e


def fetch_all(pool: Pool, sql: str, params: Sequence[Any] | None = None) -> list[dict]:
    with pool.connection() as conn:
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return list(cur.fetchall())
        except pymysql.MySQLError as e:
            _raise_db(e)


def fetch_one(pool: Pool, sql: str, params: Sequence[Any] | None = None) -> dict | None:
    with pool.connection() as conn:
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                row = cur.fetchone()
                return row
        except pymysql.MySQLError as e:
            _raise_db(e)


def execute(pool: Pool, sql: str, params: Sequence[Any] | None = None) -> ExecuteResult:
    with pool.connection() as conn:
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return ExecuteResult(rowcount=cur.rowcount, lastrowid=cur.lastrowid)
        except pymysql.MySQLError as e:
            _raise_db(e)
