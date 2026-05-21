import threading
import time

import pytest

from mariadb_mcp.db import Pool, fetch_all, fetch_one, execute
from mariadb_mcp.errors import ErrorCode, MCPError


def test_pool_execute_select_1(mcp_config):
    pool = Pool(mcp_config)
    try:
        rows = fetch_all(pool, "SELECT 1 AS x")
        assert rows == [{"x": 1}]
    finally:
        pool.close()


def test_pool_fetch_one(mcp_config):
    pool = Pool(mcp_config)
    try:
        row = fetch_one(pool, "SELECT 1 AS x, 'hi' AS y")
        assert row == {"x": 1, "y": "hi"}
    finally:
        pool.close()


def test_pool_execute_with_params(mcp_config):
    pool = Pool(mcp_config)
    try:
        rows = fetch_all(pool, "SELECT %s AS a, %s AS b", (42, "x"))
        assert rows == [{"a": 42, "b": "x"}]
    finally:
        pool.close()


def test_pool_execute_returns_rowcount(mcp_config):
    pool = Pool(mcp_config)
    try:
        execute(pool, f"CREATE TABLE `{mcp_config.db_name}`.t (id INT)")
        result = execute(pool, f"INSERT INTO `{mcp_config.db_name}`.t VALUES (1), (2)")
        assert result.rowcount == 2
    finally:
        pool.close()


def test_pool_db_error_maps(mcp_config):
    pool = Pool(mcp_config)
    try:
        with pytest.raises(MCPError) as exc:
            fetch_all(pool, "SELECT * FROM nonexistent_table_xyz")
        assert exc.value.code is ErrorCode.DB_ERROR
        assert exc.value.sql_state is not None
    finally:
        pool.close()


def test_pool_bounded_by_max_size(mcp_config):
    """Pool size = 3; 5 concurrent queries should still all succeed (queued)."""
    pool = Pool(mcp_config)
    results = []
    errors = []

    def worker():
        try:
            row = fetch_one(pool, "SELECT SLEEP(0.1), 1 AS x")
            results.append(row["x"])
        except Exception as e:
            errors.append(e)

    try:
        threads = [threading.Thread(target=worker) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        assert not errors
        assert results == [1] * 5
    finally:
        pool.close()


def test_transaction_commit(mcp_config):
    pool = Pool(mcp_config)
    try:
        execute(pool, f"CREATE TABLE `{mcp_config.db_name}`.t (id INT)")
        with pool.transaction() as tx:
            tx.execute(f"INSERT INTO `{mcp_config.db_name}`.t VALUES (1)")
            tx.execute(f"INSERT INTO `{mcp_config.db_name}`.t VALUES (2)")
        rows = fetch_all(pool, f"SELECT * FROM `{mcp_config.db_name}`.t ORDER BY id")
        assert rows == [{"id": 1}, {"id": 2}]
    finally:
        pool.close()


def test_transaction_rollback_on_exception(mcp_config):
    pool = Pool(mcp_config)
    try:
        execute(pool, f"CREATE TABLE `{mcp_config.db_name}`.t (id INT)")
        with pytest.raises(RuntimeError):
            with pool.transaction() as tx:
                tx.execute(f"INSERT INTO `{mcp_config.db_name}`.t VALUES (1)")
                raise RuntimeError("boom")
        rows = fetch_all(pool, f"SELECT * FROM `{mcp_config.db_name}`.t")
        assert rows == []
    finally:
        pool.close()
