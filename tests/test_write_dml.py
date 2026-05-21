import pytest

from mariadb_mcp.db import Pool, execute, fetch_all
from mariadb_mcp.errors import ErrorCode, MCPError
from mariadb_mcp.operations import write_dml as ops


@pytest.fixture
def pool(mcp_config):
    p = Pool(mcp_config)
    yield p
    p.close()


@pytest.fixture
def table(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.t (id INT PRIMARY KEY AUTO_INCREMENT, name VARCHAR(50), value INT)")
    return db


def test_insert_row(pool, table):
    out = ops.insert_row(pool, table, "t", {"name": "alice", "value": 42})
    assert out["rowcount"] == 1
    assert out["lastrowid"] is not None
    rows = fetch_all(pool, f"SELECT * FROM `{table}`.t")
    assert rows == [{"id": out["lastrowid"], "name": "alice", "value": 42}]


def test_update_rows_with_where(pool, table):
    ops.insert_row(pool, table, "t", {"name": "a", "value": 1})
    ops.insert_row(pool, table, "t", {"name": "b", "value": 2})
    out = ops.update_rows(pool, table, "t", values={"value": 99}, where={"name": "a"})
    assert out["rowcount"] == 1
    rows = fetch_all(pool, f"SELECT name, value FROM `{table}`.t ORDER BY name")
    assert {"name": "a", "value": 99} in rows


def test_update_rows_without_where_rejected(pool, table):
    with pytest.raises(MCPError) as exc:
        ops.update_rows(pool, table, "t", values={"value": 1}, where={})
    assert exc.value.code is ErrorCode.UNBOUNDED_WRITE


def test_update_rows_unbounded_allowed_with_flag(pool, table):
    ops.insert_row(pool, table, "t", {"name": "a", "value": 1})
    ops.insert_row(pool, table, "t", {"name": "b", "value": 2})
    out = ops.update_rows(pool, table, "t", values={"value": 0}, where={}, allow_unbounded=True)
    assert out["rowcount"] == 2


def test_delete_rows_with_where(pool, table):
    ops.insert_row(pool, table, "t", {"name": "a", "value": 1})
    ops.insert_row(pool, table, "t", {"name": "b", "value": 2})
    out = ops.delete_rows(pool, table, "t", where={"name": "a"})
    assert out["rowcount"] == 1
    assert len(fetch_all(pool, f"SELECT * FROM `{table}`.t")) == 1


def test_delete_rows_without_where_rejected(pool, table):
    with pytest.raises(MCPError) as exc:
        ops.delete_rows(pool, table, "t", where={})
    assert exc.value.code is ErrorCode.UNBOUNDED_WRITE


def test_transaction_commit(pool, table):
    out = ops.begin_transaction(pool)
    assert out["transaction_id"]
    ops.insert_row(pool, table, "t", {"name": "tx-a", "value": 1})
    ops.insert_row(pool, table, "t", {"name": "tx-b", "value": 2})
    out = ops.commit(pool)
    assert "committed_transaction_id" in out
    names = {r["name"] for r in fetch_all(pool, f"SELECT name FROM `{table}`.t")}
    assert names == {"tx-a", "tx-b"}


def test_transaction_rollback_undoes_inserts(pool, table):
    ops.begin_transaction(pool)
    ops.insert_row(pool, table, "t", {"name": "doomed", "value": 99})
    ops.rollback(pool)
    rows = fetch_all(pool, f"SELECT * FROM `{table}`.t")
    assert rows == []


def test_transaction_rollback_undoes_update_and_delete(pool, table):
    ops.insert_row(pool, table, "t", {"name": "keep", "value": 1})
    ops.begin_transaction(pool)
    ops.update_rows(pool, table, "t", values={"value": 999}, where={"name": "keep"})
    ops.delete_rows(pool, table, "t", where={"name": "keep"})
    ops.rollback(pool)
    rows = fetch_all(pool, f"SELECT name, value FROM `{table}`.t")
    assert rows == [{"name": "keep", "value": 1}]


def test_transaction_already_open(pool, table):
    ops.begin_transaction(pool)
    try:
        with pytest.raises(MCPError) as exc:
            ops.begin_transaction(pool)
        assert exc.value.code is ErrorCode.TRANSACTION_ALREADY_OPEN
    finally:
        ops.rollback(pool)


def test_commit_without_open_transaction(pool):
    with pytest.raises(MCPError) as exc:
        ops.commit(pool)
    assert exc.value.code is ErrorCode.NO_TRANSACTION


def test_rollback_without_open_transaction(pool):
    with pytest.raises(MCPError) as exc:
        ops.rollback(pool)
    assert exc.value.code is ErrorCode.NO_TRANSACTION


def test_safe_ident_rejects_backtick(pool, table):
    with pytest.raises(MCPError) as exc:
        ops.insert_row(pool, table, "t`; DROP TABLE x; --", {"name": "x"})
    assert exc.value.code is ErrorCode.INVALID_ARG
