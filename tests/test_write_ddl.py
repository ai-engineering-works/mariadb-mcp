import dataclasses

import pytest

from mariadb_mcp.db import Pool, fetch_all, fetch_one, execute
from mariadb_mcp.errors import ErrorCode, MCPError
from mariadb_mcp.operations import write_ddl as ops


@pytest.fixture
def pool(mcp_config):
    p = Pool(mcp_config)
    yield p
    p.close()


@pytest.fixture
def admin_pool(db_params, mcp_config):
    """Pool using admin credentials so CREATE/DROP DATABASE succeeds."""
    admin = db_params.get("_admin_params", db_params)
    cfg = dataclasses.replace(
        mcp_config,
        db_host=admin["host"],
        db_port=admin["port"],
        db_user=admin["user"],
        db_password=admin["password"],
    )
    p = Pool(cfg)
    yield p
    p.close()


def test_create_and_drop_database(admin_pool):
    name = "mcp_ddl_test_db"
    ops.create_database(admin_pool, name)
    dbs = [r["SCHEMA_NAME"] for r in fetch_all(admin_pool, "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA")]
    assert name in dbs
    ops.drop_database(admin_pool, name, confirm=name)
    dbs2 = [r["SCHEMA_NAME"] for r in fetch_all(admin_pool, "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA")]
    assert name not in dbs2


def test_drop_database_confirm_required(pool, mcp_config):
    with pytest.raises(MCPError) as exc:
        ops.drop_database(pool, mcp_config.db_name, confirm=None)
    assert exc.value.code is ErrorCode.CONFIRM_REQUIRED


def test_drop_database_confirm_mismatch(pool, mcp_config):
    with pytest.raises(MCPError) as exc:
        ops.drop_database(pool, mcp_config.db_name, confirm="wrong")
    assert exc.value.code is ErrorCode.CONFIRM_MISMATCH


def test_create_table_simple(pool, mcp_config):
    db = mcp_config.db_name
    ops.create_table(
        pool, db, "things",
        columns=[
            {"name": "id", "type": "INT", "nullable": False, "auto_increment": True},
            {"name": "label", "type": "VARCHAR(50)", "nullable": True},
        ],
        primary_key=["id"],
    )
    row = fetch_one(pool, f"SHOW CREATE TABLE `{db}`.things")
    assert row is not None


def test_alter_table_add_and_drop(pool, mcp_config):
    db = mcp_config.db_name
    ops.create_table(pool, db, "tbl", columns=[{"name": "id", "type": "INT"}])
    ops.alter_table(pool, db, "tbl", add=[{"name": "extra", "type": "VARCHAR(10)"}])
    cols = fetch_all(
        pool,
        "SELECT COLUMN_NAME AS name FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'tbl'",
        (db,),
    )
    assert {"name": "id"} in cols and {"name": "extra"} in cols
    ops.alter_table(pool, db, "tbl", drop=["extra"])
    cols2 = fetch_all(
        pool,
        "SELECT COLUMN_NAME AS name FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'tbl'",
        (db,),
    )
    assert {"name": "extra"} not in cols2


def test_drop_table_with_confirm(pool, mcp_config):
    db = mcp_config.db_name
    ops.create_table(pool, db, "doomed", columns=[{"name": "id", "type": "INT"}])
    ops.drop_table(pool, db, "doomed", confirm="doomed")


def test_drop_table_confirm_mismatch(pool, mcp_config):
    db = mcp_config.db_name
    ops.create_table(pool, db, "doomed2", columns=[{"name": "id", "type": "INT"}])
    with pytest.raises(MCPError) as exc:
        ops.drop_table(pool, db, "doomed2", confirm="wrong")
    assert exc.value.code is ErrorCode.CONFIRM_MISMATCH


def test_truncate_table(pool, mcp_config):
    db = mcp_config.db_name
    ops.create_table(pool, db, "tt", columns=[{"name": "id", "type": "INT"}])
    execute(pool, f"INSERT INTO `{db}`.tt VALUES (1), (2)")
    ops.truncate_table(pool, db, "tt", confirm="tt")
    assert fetch_all(pool, f"SELECT * FROM `{db}`.tt") == []


def test_create_and_drop_index(pool, mcp_config):
    db = mcp_config.db_name
    ops.create_table(pool, db, "idx_test", columns=[
        {"name": "id", "type": "INT"},
        {"name": "name", "type": "VARCHAR(20)"},
    ])
    ops.create_index(pool, db, "idx_test", name="idx_name", columns=["name"], unique=False)
    idx = fetch_all(pool, f"SHOW INDEX FROM `{db}`.idx_test")
    assert any(i["Key_name"] == "idx_name" for i in idx)
    ops.drop_index(pool, db, "idx_test", name="idx_name")
    idx2 = fetch_all(pool, f"SHOW INDEX FROM `{db}`.idx_test")
    assert not any(i["Key_name"] == "idx_name" for i in idx2)


def test_rename_table(pool, mcp_config):
    db = mcp_config.db_name
    ops.create_table(pool, db, "old_name", columns=[{"name": "id", "type": "INT"}])
    ops.rename_table(pool, db, "old_name", "new_name")
    tables = fetch_all(
        pool,
        "SELECT TABLE_NAME AS name FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s",
        (db,),
    )
    names = {t["name"] for t in tables}
    assert "new_name" in names and "old_name" not in names


def test_alter_table_requires_action(pool, mcp_config):
    db = mcp_config.db_name
    ops.create_table(pool, db, "x", columns=[{"name": "id", "type": "INT"}])
    with pytest.raises(MCPError) as exc:
        ops.alter_table(pool, db, "x")
    assert exc.value.code is ErrorCode.INVALID_ARG


def test_safe_ident_rejects_backtick_in_table_name(pool, mcp_config):
    with pytest.raises(MCPError) as exc:
        ops.create_table(pool, mcp_config.db_name, "bad`name", columns=[{"name": "id", "type": "INT"}])
    assert exc.value.code is ErrorCode.INVALID_ARG


def test_create_table_rejects_type_with_semicolon(pool, mcp_config):
    with pytest.raises(MCPError) as exc:
        ops.create_table(
            pool, mcp_config.db_name, "evil",
            columns=[{"name": "id", "type": "INT; DROP TABLE x; --"}],
        )
    assert exc.value.code is ErrorCode.INVALID_ARG


def test_create_table_rejects_type_with_comment(pool, mcp_config):
    with pytest.raises(MCPError) as exc:
        ops.create_table(
            pool, mcp_config.db_name, "evil2",
            columns=[{"name": "id", "type": "INT /* sneaky */"}],
        )
    assert exc.value.code is ErrorCode.INVALID_ARG


def test_create_table_index_missing_keys_rejected(pool, mcp_config):
    with pytest.raises(MCPError) as exc:
        ops.create_table(
            pool, mcp_config.db_name, "ix_bad",
            columns=[{"name": "id", "type": "INT"}],
            indexes=[{"unique": True}],  # missing name & columns
        )
    assert exc.value.code is ErrorCode.INVALID_ARG


def test_create_table_index_empty_columns_rejected(pool, mcp_config):
    with pytest.raises(MCPError) as exc:
        ops.create_table(
            pool, mcp_config.db_name, "ix_empty",
            columns=[{"name": "id", "type": "INT"}],
            indexes=[{"name": "i", "columns": []}],
        )
    assert exc.value.code is ErrorCode.INVALID_ARG
