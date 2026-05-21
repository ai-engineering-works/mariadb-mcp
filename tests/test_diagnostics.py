import pytest

from mariadb_mcp.db import Pool
from mariadb_mcp.errors import ErrorCode, MCPError
from mariadb_mcp.operations import diagnostics as ops


@pytest.fixture
def pool(mcp_config):
    p = Pool(mcp_config)
    yield p
    p.close()


def test_show_processlist(pool):
    out = ops.show_processlist(pool)
    assert isinstance(out, list)
    # there is always at least the current connection
    assert any(r.get("Command") is not None for r in out)


def test_show_status_filtered(pool):
    out = ops.show_status(pool, pattern="Threads_%")
    names = [r["Variable_name"] for r in out]
    assert any(n.startswith("Threads_") for n in names)


def test_show_variables_filtered(pool):
    out = ops.show_variables(pool, pattern="version")
    assert any("version" in r["Variable_name"].lower() for r in out)


def test_show_engine_innodb_status(pool):
    out = ops.show_engine_innodb_status(pool)
    assert "status" in out
    assert isinstance(out["status"], str)


def test_show_open_tables(pool):
    out = ops.show_open_tables(pool)
    assert isinstance(out, list)


def test_list_locks_returns_list(pool):
    out = ops.list_locks(pool)
    assert isinstance(out, list)


def test_list_long_running_queries_above_threshold(pool):
    out = ops.list_long_running_queries(pool, min_seconds=999999)
    assert out == []  # nothing this long


def test_server_info(pool):
    out = ops.server_info(pool)
    assert "version" in out
    assert "uptime_sec" in out
    assert "current_user" in out


def test_replication_status_returns_dict_or_none(pool):
    out = ops.replication_status(pool)
    assert out is None or isinstance(out, dict)


def test_get_slow_queries_handles_missing_log(pool):
    # On a fresh server slow log usually isn't enabled; should return either
    # an empty list or a structured "not enabled" notice — never raise.
    out = ops.get_slow_queries(pool, limit=5)
    assert "rows" in out or "notice" in out


def test_kill_query_requires_confirm(pool):
    with pytest.raises(MCPError) as exc:
        ops.kill_query(pool, process_id=1, confirm=2)
    assert exc.value.code is ErrorCode.CONFIRM_MISMATCH
