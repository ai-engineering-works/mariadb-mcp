import pytest

from mariadb_mcp.config import Mode
from mariadb_mcp.db import Pool, execute
from mariadb_mcp.errors import ErrorCode, MCPError
from mariadb_mcp.operations import query as ops


@pytest.fixture
def pool(mcp_config):
    p = Pool(mcp_config)
    yield p
    p.close()


@pytest.fixture
def seeded(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.t (id INT PRIMARY KEY, val VARCHAR(20))")
    for i in range(1, 6):
        execute(pool, f"INSERT INTO `{db}`.t VALUES (%s, %s)", (i, f"v{i}"))
    return db


def test_execute_sql_select_read_only(pool, seeded, mcp_config):
    out = ops.execute_sql(pool, mcp_config, f"SELECT * FROM `{seeded}`.t ORDER BY id")
    assert len(out["rows"]) == 5
    assert out["columns"] == ["id", "val"]


def test_execute_sql_with_params(pool, seeded, mcp_config):
    out = ops.execute_sql(pool, mcp_config, f"SELECT * FROM `{seeded}`.t WHERE id = %s", params=[3])
    assert out["rows"] == [{"id": 3, "val": "v3"}]


def test_execute_sql_blocks_write_in_read_only(pool, seeded, mcp_config):
    import dataclasses
    ro_cfg = dataclasses.replace(mcp_config, mode=Mode.READ_ONLY)
    with pytest.raises(MCPError) as exc:
        ops.execute_sql(pool, ro_cfg, f"INSERT INTO `{seeded}`.t VALUES (99, 'x')")
    assert exc.value.code is ErrorCode.MODE_FORBIDDEN


def test_execute_sql_blocks_multi_statement(pool, seeded, mcp_config):
    with pytest.raises(MCPError) as exc:
        ops.execute_sql(pool, mcp_config, f"SELECT 1; SELECT 2")
    assert exc.value.code is ErrorCode.MULTI_STATEMENT


def test_execute_sql_unbounded_delete_rejected(pool, seeded, mcp_config):
    with pytest.raises(MCPError) as exc:
        ops.execute_sql(pool, mcp_config, f"DELETE FROM `{seeded}`.t")
    assert exc.value.code is ErrorCode.UNBOUNDED_WRITE


def test_execute_sql_truncates(pool, seeded, mcp_config):
    import dataclasses
    small_cfg = dataclasses.replace(mcp_config, max_rows=2)
    out = ops.execute_sql(pool, small_cfg, f"SELECT * FROM `{seeded}`.t ORDER BY id")
    assert len(out["rows"]) == 2
    assert out["truncated"] is True


def test_explain_query(pool, seeded, mcp_config):
    out = ops.explain_query(pool, mcp_config, f"SELECT * FROM `{seeded}`.t WHERE id = 1")
    assert "plan" in out


def test_explain_analyze_query(pool, seeded, mcp_config):
    out = ops.explain_analyze_query(pool, mcp_config, f"SELECT * FROM `{seeded}`.t WHERE id = 1")
    assert "plan" in out


def test_profile_query(pool, seeded, mcp_config):
    out = ops.profile_query(pool, mcp_config, f"SELECT * FROM `{seeded}`.t WHERE id = 1")
    assert "steps" in out
