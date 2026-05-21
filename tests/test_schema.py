import pytest

from mariadb_mcp.db import Pool, execute
from mariadb_mcp.operations import schema as ops


@pytest.fixture
def pool(mcp_config):
    p = Pool(mcp_config)
    yield p
    p.close()


@pytest.fixture
def seeded(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.users (id INT PRIMARY KEY, name VARCHAR(50), email VARCHAR(100) UNIQUE)")
    execute(pool, f"CREATE TABLE `{db}`.orders (id INT PRIMARY KEY, user_id INT, total DECIMAL(10,2), FOREIGN KEY (user_id) REFERENCES `{db}`.users(id))")
    execute(pool, f"CREATE INDEX idx_orders_total ON `{db}`.orders (total)")
    execute(pool, f"CREATE VIEW `{db}`.big_orders AS SELECT * FROM `{db}`.orders WHERE total > 100")
    return db


def test_list_databases(pool, mcp_config):
    out = ops.list_databases(pool)
    names = [r["name"] for r in out]
    assert mcp_config.db_name in names


def test_list_tables_includes_seeded(pool, seeded):
    out = ops.list_tables(pool, seeded)
    names = {r["name"] for r in out}
    assert "users" in names
    assert "orders" in names
    assert "big_orders" in names  # view shows up too


def test_describe_table(pool, seeded):
    cols = ops.describe_table(pool, seeded, "users")
    names = [c["name"] for c in cols]
    assert names == ["id", "name", "email"]
    id_col = next(c for c in cols if c["name"] == "id")
    assert id_col["key"] == "PRI"


def test_get_table_schema_returns_ddl(pool, seeded):
    out = ops.get_table_schema(pool, seeded, "users")
    assert "CREATE TABLE" in out["ddl"]
    assert "users" in out["ddl"]


def test_list_indexes(pool, seeded):
    idx = ops.list_indexes(pool, seeded, "orders")
    names = {i["name"] for i in idx}
    assert "PRIMARY" in names
    assert "idx_orders_total" in names


def test_list_foreign_keys(pool, seeded):
    fks = ops.list_foreign_keys(pool, seeded, "orders")
    assert any(f["column"] == "user_id" and f["referenced_table"] == "users" for f in fks)


def test_list_views(pool, seeded):
    views = ops.list_views(pool, seeded)
    assert any(v["name"] == "big_orders" for v in views)


def test_get_view_definition(pool, seeded):
    out = ops.get_view_definition(pool, seeded, "big_orders")
    assert "SELECT" in out["ddl"].upper()


def test_list_triggers_empty_by_default(pool, seeded):
    assert ops.list_triggers(pool, seeded) == []


def test_get_table_size(pool, seeded):
    out = ops.get_table_size(pool, seeded, "users")
    assert "data_bytes" in out
    assert "index_bytes" in out
    assert "total_bytes" in out
    assert out["table"] == "users"


def test_get_table_size_all(pool, seeded):
    out = ops.get_table_size(pool, seeded, None)
    assert isinstance(out, list)
    assert any(r["table"] == "users" for r in out)


def test_list_routines_empty(pool, seeded):
    assert ops.list_routines(pool, seeded) == []


def test_list_events_empty(pool, seeded):
    assert ops.list_events(pool, seeded) == []


def test_safe_ident_rejects_backtick(pool, seeded):
    from mariadb_mcp.errors import ErrorCode, MCPError
    with pytest.raises(MCPError) as exc:
        ops.get_table_schema(pool, seeded, "users`; DROP DATABASE x; --")
    assert exc.value.code is ErrorCode.INVALID_ARG


def test_safe_ident_rejects_empty(pool, seeded):
    from mariadb_mcp.errors import ErrorCode, MCPError
    with pytest.raises(MCPError) as exc:
        ops.list_indexes(pool, seeded, "")
    assert exc.value.code is ErrorCode.INVALID_ARG


def test_get_trigger_definition_with_real_trigger(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.audit_test (id INT)")
    execute(
        pool,
        f"CREATE TRIGGER `{db}`.before_insert_audit "
        f"BEFORE INSERT ON `{db}`.audit_test FOR EACH ROW "
        f"SET NEW.id = NEW.id + 1"
    )
    triggers = ops.list_triggers(pool, db)
    assert any(t["name"] == "before_insert_audit" for t in triggers)
    out = ops.get_trigger_definition(pool, db, "before_insert_audit")
    assert out["ddl"] is not None
    assert "BEFORE INSERT" in out["ddl"].upper()
