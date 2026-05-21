import pytest

from mariadb_mcp.db import Pool, execute
from mariadb_mcp.operations import data as ops


@pytest.fixture
def pool(mcp_config):
    p = Pool(mcp_config)
    yield p
    p.close()


@pytest.fixture
def seeded(pool, mcp_config):
    db = mcp_config.db_name
    execute(pool, f"CREATE TABLE `{db}`.items (id INT PRIMARY KEY, category VARCHAR(20), price DECIMAL(8,2))")
    for i in range(1, 11):
        cat = "a" if i % 2 == 0 else "b"
        execute(pool, f"INSERT INTO `{db}`.items VALUES (%s, %s, %s)", (i, cat, i * 1.5))
    # add a duplicate row for find_duplicates
    execute(pool, f"INSERT INTO `{db}`.items VALUES (11, 'a', 3.00)")
    return db


def test_sample_rows_default_limit(pool, seeded, mcp_config):
    out = ops.sample_rows(pool, seeded, "items", limit=5)
    assert len(out["rows"]) == 5
    assert out["truncated"] is False


def test_sample_rows_with_where(pool, seeded):
    out = ops.sample_rows(pool, seeded, "items", limit=100, where="category = 'a'")
    assert all(r["category"] == "a" for r in out["rows"])


def test_count_rows_exact(pool, seeded):
    out = ops.count_rows(pool, seeded, "items")
    assert out["count"] == 11
    assert out["exact"] is True


def test_count_rows_with_where(pool, seeded):
    out = ops.count_rows(pool, seeded, "items", where="category = 'b'")
    assert out["count"] == 5


def test_count_rows_estimate(pool, seeded):
    out = ops.count_rows(pool, seeded, "items", estimate=True)
    assert "count" in out
    assert out["exact"] is False


def test_column_stats(pool, seeded):
    s = ops.column_stats(pool, seeded, "items", "price")
    assert s["min"] is not None
    assert s["max"] is not None
    assert s["null_count"] == 0
    assert s["distinct_count"] >= 10


def test_top_values(pool, seeded):
    out = ops.top_values(pool, seeded, "items", "category", k=2)
    assert len(out) <= 2
    cats = {r["value"] for r in out}
    assert cats.issubset({"a", "b"})


def test_find_duplicates(pool, seeded):
    out = ops.find_duplicates(pool, seeded, "items", ["category", "price"])
    # Row id=2 (category=a, price=3.00) duplicates row id=11
    matching = [r for r in out if r["category"] == "a" and float(r["price"]) == 3.00]
    assert matching, f"expected duplicate group, got {out!r}"
    assert matching[0]["dup_count"] >= 2


def test_safe_ident_rejects_backtick(pool, seeded):
    from mariadb_mcp.errors import ErrorCode, MCPError
    with pytest.raises(MCPError) as exc:
        ops.sample_rows(pool, seeded, "items`; DROP TABLE x; --")
    assert exc.value.code is ErrorCode.INVALID_ARG
