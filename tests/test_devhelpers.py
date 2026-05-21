import pytest

from mariadb_mcp.db import Pool, execute, fetch_all
from mariadb_mcp.errors import ErrorCode, MCPError
from mariadb_mcp.operations import devhelpers as ops


@pytest.fixture
def pool(mcp_config):
    p = Pool(mcp_config)
    yield p
    p.close()


def test_validate_sql_valid(pool):
    out = ops.validate_sql(pool, "SELECT 1")
    assert out["valid"] is True
    assert out["error"] is None


def test_validate_sql_invalid(pool):
    out = ops.validate_sql(pool, "SELECT * FROM table_that_does_not_exist_xyz_123")
    assert out["valid"] is False
    assert out["error"] is not None


def test_compare_table_schemas_identical(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.a (id INT)")
    execute(pool, f"CREATE TABLE `{db}`.b (id INT)")
    out = ops.compare_table_schemas(pool, db, "a", db, "b")
    assert out["identical"] is True


def test_compare_table_schemas_different(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.x (id INT)")
    execute(pool, f"CREATE TABLE `{db}`.y (id INT, extra VARCHAR(10))")
    out = ops.compare_table_schemas(pool, db, "x", db, "y")
    assert out["identical"] is False
    assert out["diff"]


def test_generate_test_data(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.users (id INT PRIMARY KEY AUTO_INCREMENT, name VARCHAR(50), age INT)")
    out = ops.generate_test_data(pool, db, "users", count=10)
    assert out["inserted"] == 10
    rows = fetch_all(pool, f"SELECT * FROM `{db}`.users")
    assert len(rows) == 10


def test_generate_test_data_with_overrides(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.t (id INT PRIMARY KEY AUTO_INCREMENT, label VARCHAR(50))")
    out = ops.generate_test_data(pool, db, "t", count=3, overrides={"label": "fixed"})
    assert out["inserted"] == 3
    rows = fetch_all(pool, f"SELECT label FROM `{db}`.t")
    assert all(r["label"] == "fixed" for r in rows)


def test_reset_table(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.tt (id INT)")
    execute(pool, f"INSERT INTO `{db}`.tt VALUES (1), (2), (3)")
    out = ops.reset_table(pool, db, "tt", confirm="tt")
    assert out["reseeded"] == 0
    assert fetch_all(pool, f"SELECT * FROM `{db}`.tt") == []


def test_reset_table_with_seed_count(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.tt (id INT PRIMARY KEY AUTO_INCREMENT, label VARCHAR(20))")
    execute(pool, f"INSERT INTO `{db}`.tt (label) VALUES ('old')")
    out = ops.reset_table(pool, db, "tt", confirm="tt", seed_count=5)
    assert out["reseeded"] == 5
    assert len(fetch_all(pool, f"SELECT * FROM `{db}`.tt")) == 5


def test_reset_table_confirm_required(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.tt (id INT)")
    with pytest.raises(MCPError) as exc:
        ops.reset_table(pool, db, "tt", confirm=None)
    assert exc.value.code is ErrorCode.CONFIRM_REQUIRED
